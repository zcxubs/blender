#!/usr/bin/env python3
"""Ambil dan siapkan model untuk dikonversi ke .blend (hanya stdlib; jalan di runner sebelum Blender).

    fetch_model.py download URL OUT_DIR [--err-file F]   unduh model (batas 500 MB, alamat internal ditolak)
    fetch_model.py prepare  IN_DIR WORK_DIR [--err-file F]   buka zip, pilih berkas utama, tulis WORK_DIR/plan.json

Kalau gagal: pesan "ERROR: ..." ke stderr (dan ke --err-file), kode keluar 1.
"""
import html
import ipaddress
import json
import os
import re
import shutil
import socket
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

MAX_DOWNLOAD = 500 * 1024 * 1024
MAX_UNZIPPED = 2 * 1024 * 1024 * 1024
MAX_ZIP_FILES = 5000
MAX_DFF = 100
UA = "Mozilla/5.0 (compatible; render-bridge-model-fetch)"

# Urutan pilihan kalau satu zip berisi beberapa format (DFF dipakai kalau tidak ada format lain).
PRIORITY = [".glb", ".gltf", ".fbx", ".obj", ".dae", ".3ds", ".ply", ".stl", ".x3d", ".wrl", ".abc",
            ".usd", ".usda", ".usdc", ".usdz"]


class Fail(Exception):
    pass


HDRI_EXTS = (".hdr", ".exr")    # link berisi HDRI (langit/lingkungan) dipasang ke World, bukan diimpor sebagai model
IMG_EXTS = (".png", ".jpg", ".jpeg", ".tga", ".bmp", ".dds")
MAX_IMG = 300


def by_ext_img(by_ext):
    return [p for e in IMG_EXTS for p in by_ext.get(e, [])]


def clean_name(name, limit=80):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")[:limit] or "model"


# ---------------------------------------------------------------- unduh
def check_url(url):
    """Hanya http/https ke alamat publik (cegah akses ke jaringan internal runner)."""
    if not re.fullmatch(r"https?://\S+", url or ""):
        raise Fail("URL tidak valid (harus diawali http:// atau https://)")
    host = urllib.parse.urlparse(url).hostname
    if not host:
        raise Fail("URL tidak punya nama host")
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        raise Fail("host tidak ditemukan: %s" % host)
    for addr in addrs:
        if not ipaddress.ip_address(addr.split("%")[0]).is_global:
            raise Fail("alamat internal ditolak: %s" % host)


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def opener():
    return urllib.request.build_opener(SafeRedirect)


def fetch_text(url, limit=2 * 1024 * 1024):
    check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with opener().open(req, timeout=60) as resp:
        return resp.read(limit).decode("utf-8", "replace")


def resolve_url(url):
    """Ubah link halaman (MediaFire, Drive, Dropbox) jadi link unduh langsung. Best-effort."""
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.endswith("sketchfab.com"):
        raise Fail("Sketchfab perlu login untuk download. Unduh dulu di HP lalu kirim filenya ke bot.")
    if host.endswith("mediafire.com") and "/file" in parsed.path:
        page = fetch_text(url)
        m = re.search(r'https?://download[0-9]*\.mediafire\.com/[^"\'\s<>]+', page)
        if not m:
            raise Fail("link MediaFire nggak bisa dibaca otomatis. Pakai link unduh langsung atau kirim filenya.")
        return html.unescape(m.group(0))
    if host in ("drive.google.com", "docs.google.com"):
        m = re.search(r"/d/([A-Za-z0-9_-]+)", parsed.path) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", parsed.query)
        if not m:
            raise Fail("link Google Drive nggak dikenali (pakai link berbagi file)")
        return "https://drive.usercontent.google.com/download?id=%s&export=download&confirm=t" % m.group(1)
    if host.endswith("dropbox.com"):
        q = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query) if k != "dl"] + [("dl", "1")]
        return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(q)))
    return url


def sniff_ext(head):
    if head.startswith(b"PK\x03\x04"):
        return ".zip"
    if head.startswith(b"glTF"):
        return ".glb"
    if head.startswith(b"Kaydara FBX Binary"):
        return ".fbx"
    if head.startswith(b"BLENDER"):
        return ".blend"
    if head.startswith((b"#?RADIANCE", b"#?RGBE")):
        return ".hdr"
    if head.startswith(b"\x76\x2f\x31\x01"):
        return ".exr"
    return ""


def header_filename(value):
    if not value:
        return ""
    m = re.search(r"filename\*\s*=\s*[^']*''([^;]+)", value)
    if m:
        return urllib.parse.unquote(m.group(1))
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', value)
    return m.group(1) if m else ""


def download(url, out_dir):
    url = resolve_url(url)
    check_url(url)
    os.makedirs(out_dir, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        resp = opener().open(req, timeout=60)
    except urllib.error.HTTPError as exc:
        raise Fail("server menjawab HTTP %d" % exc.code)
    except urllib.error.URLError as exc:
        raise Fail("gagal terhubung: %s" % exc.reason)
    with resp:
        length = int(resp.headers.get("Content-Length") or 0)
        if length > MAX_DOWNLOAD:
            raise Fail("file terlalu besar (%d MB, batas %d MB)" % (length >> 20, MAX_DOWNLOAD >> 20))
        raw = header_filename(resp.headers.get("Content-Disposition")) or \
            os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(resp.geturl()).path))
        name = clean_name(raw, 80)
        tmp = os.path.join(out_dir, ".download.part")
        total, head = 0, b""
        with open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                if not head:
                    head = chunk[:64]
                total += len(chunk)
                if total > MAX_DOWNLOAD:
                    raise Fail("file terlalu besar (lebih dari %d MB)" % (MAX_DOWNLOAD >> 20))
                fh.write(chunk)
    if total == 0:
        raise Fail("file kosong")
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if ("text/html" in ctype or head.lstrip().lower().startswith((b"<!doctype html", b"<html"))) and total < 2 * 1024 * 1024:
        raise Fail("link mengarah ke halaman web, bukan file model. Pakai link unduh langsung atau kirim filenya.")
    if not Path(name).suffix:
        name += sniff_ext(head)
    dest = os.path.join(out_dir, name)
    os.replace(tmp, dest)
    print("diunduh: %s (%.1f MB)" % (name, total / 1048576.0))
    return dest


# ---------------------------------------------------------------- siapkan
def safe_extract(zip_path, dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        members = zf.infolist()
        if len(members) > MAX_ZIP_FILES:
            raise Fail("zip berisi terlalu banyak file (%d)" % len(members))
        if sum(m.file_size for m in members) > MAX_UNZIPPED:
            raise Fail("isi zip terlalu besar setelah dibuka")
        for m in members:
            if m.is_dir():
                continue
            if m.flag_bits & 0x1:
                raise Fail("zip diberi password, nggak bisa dibuka")
            if stat.S_ISLNK(m.external_attr >> 16):
                continue
            target = (root / m.filename.replace("\\", "/")).resolve()   # zip buatan Windows memakai backslash
            if root not in target.parents:
                continue   # path berbahaya (../ atau absolut), dilewati
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def prepare(in_dir, work_dir):
    work = Path(work_dir)
    src = work / "src"
    if work.exists():
        shutil.rmtree(work)
    src.mkdir(parents=True)
    files = sorted(p for p in Path(in_dir).iterdir() if p.is_file() and not p.name.startswith("."))
    if not files:
        raise Fail("nggak ada file yang diterima")
    origin = files[0]
    for p in files:
        if p.suffix.lower() == ".zip" or zipfile.is_zipfile(p):
            try:
                safe_extract(p, src / clean_name(p.stem))
            except zipfile.BadZipFile:
                raise Fail("zip rusak atau tidak lengkap: %s" % p.name)
        else:
            shutil.copy2(p, src / clean_name(p.name))

    by_ext = {}
    for p in src.rglob("*"):
        if p.is_file():
            by_ext.setdefault(p.suffix.lower(), []).append(p)
    base = clean_name(origin.stem if origin.suffix else origin.name, 60)
    warnings = []

    for ext in PRIORITY:
        if by_ext.get(ext):
            main = max(by_ext[ext], key=lambda p: p.stat().st_size)
            others = [e for e in PRIORITY if e != ext and by_ext.get(e)]
            if len(by_ext[ext]) > 1:
                warnings.append("Ada %d file %s, dipakai yang terbesar: %s" % (len(by_ext[ext]), ext, main.name))
            if others or by_ext.get(".dff"):
                warnings.append("Format lain di dalam arsip diabaikan: %s" % ", ".join(others + ([".dff"] if by_ext.get(".dff") else [])))
            plan = {"kind": "single", "ext": ext, "main": os.path.relpath(main, work), "name": base,
                    "warnings": warnings}
            break
    else:
        dffs, txds = by_ext.get(".dff", []), by_ext.get(".txd", [])
        if dffs:
            dffs = sorted(dffs, key=lambda p: p.stat().st_size, reverse=True)
            if len(dffs) > MAX_DFF:
                warnings.append("Ada %d file .dff, hanya %d terbesar yang diimpor" % (len(dffs), MAX_DFF))
                dffs = dffs[:MAX_DFF]
            flat = work / "dff"
            flat.mkdir()
            kept = {"dff": [], "txd": []}
            for kind, group in (("dff", dffs), ("txd", txds)):
                for p in group:
                    target = flat / clean_name(p.name)
                    if target.exists():
                        warnings.append("Nama sama dilewati: %s" % p.name)
                        continue
                    shutil.copy2(p, target)
                    kept[kind].append(target.name)
            kept["img"] = []
            for p in sorted(by_ext_img(by_ext), key=lambda q: q.name.lower())[:MAX_IMG]:
                target = flat / clean_name(p.name)
                if not target.exists():
                    shutil.copy2(p, target)
                    kept["img"].append(target.name)
            if not kept["txd"] and not kept["img"]:
                warnings.append("Tidak ada .txd maupun gambar tekstur, model akan polos tanpa tekstur")
            plan = {"kind": "dff", "ext": ".dff", "dff_dir": "dff", "dff": kept["dff"], "txd": kept["txd"], "img": kept["img"],
                    "main": os.path.relpath(flat / kept["dff"][0], work), "name": base, "warnings": warnings}
        elif txds:
            raise Fail("hanya ada .txd (tekstur) tanpa .dff. Kirim juga file .dff-nya.")
        elif by_ext.get(".blend"):
            raise Fail("file ini sudah berformat .blend, nggak perlu dikonversi")
        else:
            found = sorted({e or "(tanpa ekstensi)" for e in by_ext})
            raise Fail("format nggak dikenali. Yang ditemukan: %s. Didukung: glb, gltf, fbx, obj, dae, 3ds, ply, stl, x3d, abc, usd, dff+txd "
                       "(kirim .zip kalau banyak file; .rar/.7z belum didukung)" % ", ".join(found))

    (work / "plan.json").write_text(json.dumps(plan, indent=1))
    print("rencana: %s (%s) -> %s.blend" % (plan["main"], plan["kind"], plan["name"]))
    for w in warnings:
        print("catatan:", w)
    return plan


MAX_MODELS = 6


def split_urls(text):
    return [u for u in re.split(r"[\s,]+", text or "") if u]


def multi(urls_text, in_dir, work_dir):
    """Satu atau beberapa link. Satu link: perilaku biasa. Banyak link: tiap model diunduh dan disiapkan sendiri
    (incoming/<n>, work/<n>), lalu work/plan.json berisi daftar item untuk digabung jadi satu .blend."""
    urls = split_urls(urls_text)
    if not urls:
        raise Fail("link kosong")
    unik = list(dict.fromkeys(urls))       # link kembar dibuang (urutan tetap)
    if len(unik) < len(urls):
        print("link kembar dibuang: %d -> %d link" % (len(urls), len(unik)))
        urls = unik
    if len(urls) > MAX_MODELS:
        raise Fail("maksimal %d link sekaligus (kamu kirim %d)" % (MAX_MODELS, len(urls)))
    if len(urls) == 1:
        got = download(urls[0], in_dir)
        if Path(got).suffix.lower() in HDRI_EXTS:
            raise Fail("link ini HDRI (%s), bukan model. Kirim bersama link model, misalnya: link model + link HDRI." % Path(got).name)
        return prepare(in_dir, work_dir)
    work = Path(work_dir)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    items, warnings, names, needs_dff, hdri = [], [], [], False, ""
    for i, url in enumerate(urls, 1):
        try:
            print("== link %d dari %d" % (i, len(urls)))
            sub_in = Path(in_dir) / str(i)
            got = download(url, str(sub_in))
            if Path(got).suffix.lower() in HDRI_EXTS:      # HDRI: dipasang ke World setelah model masuk
                if hdri:
                    warnings.append("Ada lebih dari satu HDRI, dipakai yang pertama: %s" % Path(hdri).name)
                    continue
                (work / "hdri").mkdir(exist_ok=True)
                target = work / "hdri" / clean_name(Path(got).name)
                shutil.copy2(got, target)
                hdri = os.path.relpath(target, work)
                print("HDRI: %s" % target.name)
                continue
            plan = prepare(str(sub_in), str(work / str(i)))
        except Fail as exc:
            raise Fail("link ke-%d: %s" % (i, exc))
        items.append({"plan": "%d/plan.json" % i, "label": plan["name"], "kind": plan["kind"]})
        names.append(plan["name"])
        needs_dff = needs_dff or plan["kind"] == "dff"
        warnings += ["[%s] %s" % (plan["name"], w) for w in plan.get("warnings", [])]
    if not items:
        raise Fail("semua link berisi HDRI, nggak ada modelnya. Tambahkan minimal satu link model.")
    name = clean_name("+".join(names), 60)
    main_txt = ", ".join(names) + ((" + HDRI " + Path(hdri).name) if hdri else "")
    plan = {"kind": "multi", "items": items, "name": name, "main": main_txt, "ext": "", "hdri": hdri,
            "needs_dff": needs_dff, "warnings": warnings}
    (work / "plan.json").write_text(json.dumps(plan, indent=1))
    print("rencana: gabung %d model -> %s.blend" % (len(items), name))
    return plan


def main(argv):
    err_file = None
    if "--err-file" in argv:
        i = argv.index("--err-file")
        err_file = argv[i + 1]
        del argv[i:i + 2]
    try:
        if len(argv) == 3 and argv[0] == "download":
            download(argv[1], argv[2])
        elif len(argv) == 3 and argv[0] == "prepare":
            prepare(argv[1], argv[2])
        elif len(argv) == 4 and argv[0] == "multi":
            multi(argv[1], argv[2], argv[3])
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except Fail as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        if err_file:
            Path(err_file).write_text(str(exc))
        return 1
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        if err_file:
            Path(err_file).write_text(str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
