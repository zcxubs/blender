#!/usr/bin/env python3
"""Kirim hasil konversi (.blend) ke Telegram, atau pesan gagal beserta alasannya.

    convert_post.py OUT_DIR [--log convert.log] [--fetch-err fetch.err]

Env: NOTIFY_MODE (render|relay|none), BOT_TOKEN, CHAT_ID, GH_TOKEN, GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_SERVER_URL,
     GITHUB_STEP_SUMMARY (opsional).
File > ~49 MB (batas bot Telegram), atau mode none, disimpan sebagai asset Release "convert-out-<run>" dan linknya dikirim.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notify  # noqa: E402

KEEP_RELEASES = 3


def LABEL():
    return os.environ.get("OUT_LABEL", "Konversi")


def mb(n):
    return "%.1f MB" % (n / 1048576.0)


def tail(path, n=12):
    try:
        lines = Path(path).read_text(errors="replace").strip().splitlines()
    except OSError:
        return ""
    return "\n".join(l[:200] for l in lines[-n:])


def gh(*args):
    return subprocess.run(["gh"] + list(args), capture_output=True, text=True, timeout=600)


def publish_release(blend, info):
    """Simpan .blend sebagai asset Release dan pangkas yang lama. Mengembalikan URL halaman release atau ''."""
    repo, run = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_RUN_ID", "0")
    prefix = os.environ.get("OUT_PREFIX", "convert-out-")   # tweak.yml pakai "tweak-out-" supaya nggak memangkas hasil konversi
    tag = "%s%s" % (prefix, run)
    import zipfile
    zpath = Path(blend).with_suffix(".zip")      # salinan dalam zip: gampang diunduh/dibuka di HP
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(blend, Path(blend).name)
    res = gh("release", "create", tag, str(zpath), str(blend), "--repo", repo, "--prerelease", "--title", tag,
             "--notes", "Hasil %s %s (dihapus otomatis, disimpan %d terbaru)." % (LABEL().lower(), info.get("name", ""), KEEP_RELEASES))
    if res.returncode != 0:
        print("gagal membuat release:", res.stderr.strip())
        return ""
    listing = gh("release", "list", "--repo", repo, "--limit", "50", "--json", "tagName,createdAt")
    try:
        old = sorted((r for r in json.loads(listing.stdout) if r["tagName"].startswith(prefix) and r["tagName"][len(prefix):].isdigit()),
                     key=lambda r: int(r["tagName"][len(prefix):] or 0), reverse=True)[KEEP_RELEASES:]
        for r in old:
            gh("release", "delete", r["tagName"], "--repo", repo, "--cleanup-tag", "--yes")
    except ValueError:
        pass
    return "%s/%s/releases/tag/%s" % (os.environ.get("GITHUB_SERVER_URL", "https://github.com"), repo, tag)


def build_caption(info):
    parts = ["%s selesai: %s (%s)" % (LABEL(), info["name"], mb(info.get("size", 0))),
             "Blender %s | %s | %d objek, %d poligon, %d material, %d gambar" % (
                 info.get("blender", "?"), info.get("importer", "?"), info.get("objects", 0), info.get("polys", 0),
                 info.get("materials", 0), info.get("images", 0))]
    if info.get("main"):
        parts.append("Sumber: %s" % info["main"].replace("src/", "", 1))
    for w in info.get("warnings", [])[:6]:
        parts.append("! " + w)
    parts.append("Buka di Blender: File > Open, atau File > Append untuk dimasukkan ke scene yang sedang dibuka.")
    return "\n".join(parts)


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(argv[0])
    opt = {argv[i]: argv[i + 1] for i in range(1, len(argv) - 1, 2)}
    mode = os.environ.get("NOTIFY_MODE", "render")
    run_url = "%s/%s/actions/runs/%s" % (os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
                                         os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_RUN_ID", ""))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")

    def say(text, final_blend=None):
        print(text)
        if summary:
            with open(summary, "a") as fh:
                fh.write(text.replace("\n", "\n\n") + "\n")
        if mode == "none":
            return
        try:
            if final_blend is not None:
                rc = notify.send_document(final_blend, text[:1000])
                if rc == 0:
                    return
                print("kirim dokumen gagal (kode %d), kirim sebagai link" % rc)
                link = publish_release(final_blend, info)
                text += "\n\nFile terlalu besar untuk Telegram (%s). Unduh di sini (perlu login GitHub):\n%s" % (
                    mb(final_blend.stat().st_size), link or run_url)
            notify.message(text)
        except Exception as exc:    # kegagalan kirim tidak boleh menutupi hasil
            print("notifikasi gagal:", exc)

    info = {}
    info_path = out / "info.json"
    if info_path.exists():
        info = json.loads(info_path.read_text())
    blend = out / info["name"] if info.get("name") else None

    if info.get("ok") and blend and blend.exists():
        caption = build_caption(info)
        if mode == "none":
            link = publish_release(blend, info)
            say(caption + "\n\nHasil: %s" % (link or run_url))
        else:
            say(caption, final_blend=blend)
        return 0

    reason = info.get("error") or ""
    if not reason and opt.get("--fetch-err") and Path(opt["--fetch-err"]).exists():
        reason = Path(opt["--fetch-err"]).read_text().strip()
    if not reason:
        reason = "proses konversi berhenti tanpa hasil"
        extra = tail(opt.get("--log", ""))
        if extra:
            reason += "\n" + extra
    msg = "%s GAGAL: %s" % (LABEL(), reason)
    for w in info.get("warnings", [])[:4]:
        msg += "\n! " + w
    msg += "\nLog lengkap: %s" % run_url
    say(msg)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
