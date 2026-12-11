#!/usr/bin/env python3
"""Agent Termux: tombol Telegram -> minta add-on Blender simpan .blend -> upload ke GitHub -> jalankan render.

Hanya stdlib (Termux: `pkg install python`). Konfigurasi lewat env atau ~/.render_agent.json:

    BOT_TOKEN   token bot (BotFather) - bot baru, bukan yang dipakai bot GUI
    OWNER_ID    ID Telegram kamu (hanya kamu yang dilayani)
    GH_TOKEN    fine-grained PAT repo ini: Contents (RW) + Actions (RW)
    GH_REPO     contoh zcxubs/blender
    BRIDGE_DIR  folder bersama dengan Blender (default ~/bridge)
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

TG_BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
GH_BASE = os.environ.get("GITHUB_API_BASE", "https://api.github.com").rstrip("/")
WORKFLOW = "render.yml"
EXPORT_TIMEOUT = 180

PRESETS = {
    "draft": {"percent": "50", "samples": "32"},
    "final": {"percent": "", "samples": ""},
}


# ---------------------------------------------------------------- konfigurasi
def setup_interactive(cfg, path):
    """Pertama kali jalan: tanya satu per satu, simpan ke ~/.render_agent.json."""
    print("\n== Setup pertama kali ==")
    if not cfg.get("GH_TOKEN"):
        cfg["GH_TOKEN"] = input("1) Tempel token GitHub (github_pat_...): ").strip()
    if not cfg.get("BOT_TOKEN"):
        cfg["BOT_TOKEN"] = input("2) Tempel token bot Telegram dari BotFather: ").strip()
    cfg.setdefault("GH_REPO", "zcxubs/blender")
    if not cfg.get("OWNER_ID"):
        print("3) Buka bot kamu di Telegram, lalu kirim pesan apa saja (misal: halo). Menunggu...")
        tg = Telegram(cfg["BOT_TOKEN"])
        while not cfg.get("OWNER_ID"):
            try:
                for upd in tg.call("getUpdates", timeout=20, allowed_updates=["message", "callback_query"])["result"]:
                    msg = upd.get("message")
                    if msg:
                        cfg["OWNER_ID"] = msg["from"]["id"]
                        tg.call("getUpdates", offset=upd["update_id"] + 1)
                        tg.send(cfg["OWNER_ID"], "ID kamu tersimpan. Agent siap.")
                        break
            except urllib.error.HTTPError as exc:
                raise SystemExit("Token bot ditolak Telegram (HTTP %d). Cek lagi tokennya." % exc.code)
    path.write_text(json.dumps(cfg))
    os.chmod(path, 0o600)
    print("Tersimpan di %s\n" % path)


def load_config():
    cfg = {}
    path = Path.home() / ".render_agent.json"
    if path.exists():
        try:
            cfg.update(json.loads(path.read_text()))
        except ValueError:
            print("File %s rusak, diabaikan dan dibuat ulang." % path)
    for key in ("BOT_TOKEN", "OWNER_ID", "GH_TOKEN", "GH_REPO", "BRIDGE_DIR", "BRANCH"):
        if os.environ.get(key):
            cfg[key] = os.environ[key]
    if not all(cfg.get(k) for k in ("BOT_TOKEN", "OWNER_ID", "GH_TOKEN", "GH_REPO")):
        setup_interactive(cfg, path)
    cfg.setdefault("BRIDGE_DIR", str(Path.home() / "bridge"))
    cfg.setdefault("BRANCH", "main")
    cfg["OWNER_ID"] = int(cfg["OWNER_ID"])
    return cfg


# ---------------------------------------------------------------- HTTP
def http(method, url, headers=None, data=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    return json.loads(body) if body else {}


class Telegram:
    def __init__(self, token):
        self.api = "%s/bot%s" % (TG_BASE, token)
        self.file_api = "%s/file/bot%s" % (TG_BASE, token)

    def call(self, method, **params):
        data = json.dumps(params).encode()
        return http("POST", "%s/%s" % (self.api, method), {"Content-Type": "application/json"}, data, timeout=70)

    def send(self, chat, text, keyboard=None):
        p = {"chat_id": chat, "text": text}
        if keyboard:
            p["reply_markup"] = {"inline_keyboard": keyboard}
        return self.call("sendMessage", **p)["result"]

    def download(self, file_id, dest):
        """Unduh berkas kiriman user (batas Telegram untuk bot: 20 MB)."""
        info = self.call("getFile", file_id=file_id)["result"]
        with urllib.request.urlopen("%s/%s" % (self.file_api, info["file_path"]), timeout=120) as resp, open(dest, "wb") as fh:
            shutil.copyfileobj(resp, fh)

    def edit(self, chat, mid, text, keyboard=None):
        p = {"chat_id": chat, "message_id": mid, "text": text}
        if keyboard:
            p["reply_markup"] = {"inline_keyboard": keyboard}
        try:
            self.call("editMessageText", **p)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", "replace")[:200]
            except Exception:
                body = ""
            if "not modified" not in body:     # selain "tidak berubah": tampilkan penyebabnya, jangan diam
                print("[agent] edit pesan gagal: HTTP %s %s" % (exc.code, body), flush=True)


class GitHub:
    def __init__(self, token, repo):
        self.repo = repo
        self.h = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                  "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "render-agent"}

    def api(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        h = dict(self.h)
        if data:
            h["Content-Type"] = "application/json"
        return http(method, "%s/repos/%s%s" % (GH_BASE, self.repo, path), h, data)

    def create_release(self, tag, branch):
        return self.api("POST", "/releases", {"tag_name": tag, "target_commitish": branch, "name": tag,
                                              "body": "Scene sementara untuk render (dihapus otomatis).",
                                              "prerelease": True})

    def upload_asset(self, release, path, name):
        base = release["upload_url"].split("{")[0]
        size = os.path.getsize(path)
        h = dict(self.h)
        h.update({"Content-Type": "application/octet-stream", "Content-Length": str(size)})
        with open(path, "rb") as fh:
            req = urllib.request.Request("%s?name=%s" % (base, urllib.parse.quote(name)), data=fh, headers=h, method="POST")
            with urllib.request.urlopen(req, timeout=1800) as resp:
                return json.loads(resp.read())

    def dispatch(self, branch, inputs):
        self.api("POST", "/actions/workflows/%s/dispatches" % WORKFLOW, {"ref": branch, "inputs": inputs})

    def dispatch_workflow(self, branch, workflow, inputs):
        self.api("POST", "/actions/workflows/%s/dispatches" % workflow, {"ref": branch, "inputs": inputs})

    def latest_run(self):
        runs = self.api("GET", "/actions/workflows/%s/runs?per_page=1" % WORKFLOW).get("workflow_runs", [])
        return runs[0] if runs else None

    def prune(self, keep_tag):
        """Hapus release render-* lama (beserta tag-nya) supaya repo nggak penuh."""
        try:
            for rel in self.api("GET", "/releases?per_page=30"):
                tag = rel.get("tag_name", "")
                if tag.startswith("render-") and tag != keep_tag:
                    self.api("DELETE", "/releases/%d" % rel["id"])
                    try:
                        self.api("DELETE", "/git/refs/tags/%s" % tag)
                    except urllib.error.HTTPError:
                        pass
        except urllib.error.HTTPError:
            pass


# ---------------------------------------------------------------- jembatan ke Blender
class Bridge:
    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def status(self):
        """Info scene terakhir dari add-on, atau None kalau Blender belum/ tidak merespons (>15 dtk)."""
        try:
            st = json.loads((self.dir / "status.json").read_text())
        except (OSError, ValueError):
            return None
        return st if time.time() - st.get("ts", 0) < 15 else None

    def export(self, timeout=EXPORT_TIMEOUT):
        rid = uuid.uuid4().hex
        resp = self.dir / "response.json"
        if resp.exists():
            resp.unlink()
        req = self.dir / "request.json"
        tmp = self.dir / "request.json.tmp"
        tmp.write_text(json.dumps({"id": rid, "action": "export"}))
        os.replace(tmp, req)
        end = time.time() + timeout
        while time.time() < end:
            try:
                data = json.loads(resp.read_text())
                if data.get("id") == rid:
                    return data
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        return {"ok": False, "error": "Blender nggak merespons. Add-on aktif? Folder bersama benar?"}


# ---------------------------------------------------------------- agent
def describe(st):
    if not st:
        return "Blender: belum terhubung (add-on belum aktif / folder bersama belum cocok)"
    s = "%s | %s" % (st.get("file", "?"), st.get("engine", "?"))
    if st.get("samples"):
        s += " %s samples" % st["samples"]
    s += " | %dx%d | frame %s-%s" % (st.get("width", 0), st.get("height", 0), st.get("frame_start"), st.get("frame_end"))
    if not st.get("camera", True):
        s += "\nPERINGATAN: scene belum punya kamera aktif"
    return "Blender: " + s


def main_keyboard(settings):
    v, e = settings["blender"], settings["engine"]
    return [
        [{"text": "Still (draft cepat)", "callback_data": "go:still:draft"},
         {"text": "Still (final)", "callback_data": "go:still:final"}],
        [{"text": "Animasi (draft)", "callback_data": "go:animation:draft"},
         {"text": "Animasi (final)", "callback_data": "go:animation:final"}],
        [{"text": "Blender %s" % v, "callback_data": "set:blender"},
         {"text": "Engine: %s" % e, "callback_data": "set:engine"}],
        [{"text": "Status", "callback_data": "status"}, {"text": "Refresh", "callback_data": "menu"}],
    ]


def menu_text(bridge, settings):
    return ("Siap render.\n%s\n\nDraft = 50%% resolusi, 32 samples. Final = ikut setting file .blend.\n"
            "Render di GitHub memakai Blender %s." % (describe(bridge.status()), settings["blender"]))


def safe_name(name):
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).stem).strip("._") or "scene"
    return base[:60] + ".blend"


# ---------------------------------------------------------------- konversi model -> .blend
CONVERT_WORKFLOW = "convert.yml"
TG_MAX_DOWNLOAD = 20 * 1024 * 1024    # batas unduh berkas oleh bot Telegram
CONVERT_EXTS = (".glb", ".gltf", ".fbx", ".obj", ".dae", ".3ds", ".ply", ".stl", ".x3d", ".wrl", ".abc",
                ".usd", ".usda", ".usdc", ".usdz", ".dff", ".txd", ".zip")
URL_RE = re.compile(r"https?://\S+")
MAX_LINKS = 6


def split_links(text):
    """Pisahkan beberapa link (spasi, baris baru, atau koma)."""
    return [u for u in re.split(r"[\s,]+", text or "") if u]


def only_links(text):
    parts = split_links(text)
    return bool(parts) and all(URL_RE.fullmatch(u) for u in parts)
CONVERT_HELP = ("Ubah model 3D jadi .blend (lebih cepat dibuka daripada glb/fbx):\n"
                "- kirim filenya ke chat ini (glb, gltf, fbx, obj, dae, 3ds, ply, stl, dff+txd, atau .zip; maks 20 MB), atau\n"
                "- kirim link unduhnya: /convert https://...\n"
                "- beberapa link sekaligus (spasi atau baris baru, maks 6) = semua model digabung jadi satu .blend\n"
                "Hasil .blend dikirim balik, disimpan dengan versi Blender di tombol menu.")


def start_conversion(tg, gh, branch, blender, notify, url="", document=None):
    """Picu convert.yml di GitHub. Mengembalikan teks balasan untuk user (melempar error jaringan/GitHub)."""
    inputs = {"url": "", "tag": "", "asset": "", "blender": blender, "notify": notify, "cleanup": "false"}
    if document:
        name = document.get("file_name") or "model"
        ext = Path(name).suffix.lower()
        if ext not in CONVERT_EXTS:
            return ("Format %s belum didukung. Yang bisa: %s.\nKalau .rar/.7z, jadikan .zip dulu."
                    % (ext or "(tanpa ekstensi)", ", ".join(e[1:] for e in CONVERT_EXTS)))
        if document.get("file_size", 0) > TG_MAX_DOWNLOAD:
            return ("File lebih dari 20 MB, bot Telegram nggak bisa mengambilnya.\n"
                    "Unggah ke tempat yang punya link unduh langsung, lalu kirim: /convert https://...")
        asset = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).stem).strip("._")[:60] or "model"
        asset += ext
        tag = "convert-in-%d" % int(time.time())
        with tempfile.TemporaryDirectory() as tmp:
            local = os.path.join(tmp, asset)
            tg.download(document["file_id"], local)
            rel = gh.api("POST", "/releases", {"tag_name": tag, "target_commitish": branch, "name": tag,
                                               "body": "Berkas masukan konversi (dihapus otomatis).", "prerelease": True})
            gh.upload_asset(rel, local, asset)
        inputs.update(tag=tag, asset=asset, cleanup="true")
        what = asset
    else:
        links = split_links(url)
        if not links or not only_links(url):
            return "Link nggak valid. Contoh: /convert https://situs.com/model.glb"
        if len(links) > MAX_LINKS:
            return "Maksimal %d link sekaligus." % MAX_LINKS
        inputs["url"] = " ".join(links)
        what = "link" if len(links) == 1 else "%d link (digabung jadi satu .blend)" % len(links)
    gh.dispatch_workflow(branch, CONVERT_WORKFLOW, inputs)
    return ("Konversi %s dimulai di GitHub (Blender %s). File .blend dikirim ke chat ini kalau sudah selesai, "
            "biasanya 2-5 menit." % (what, blender))


class Agent:
    def __init__(self, cfg, tg=None, gh=None, bridge=None):
        self.cfg = cfg
        self.tg = tg or Telegram(cfg["BOT_TOKEN"])
        self.gh = gh or GitHub(cfg["GH_TOKEN"], cfg["GH_REPO"])
        self.bridge = bridge or Bridge(cfg["BRIDGE_DIR"])
        self.settings = {"blender": "2.80", "engine": "keep"}
        self.busy = False

    # -- tindakan utama
    def run_render(self, chat, mid, mode, preset, frames=""):
        if self.busy:
            self.tg.send(chat, "Masih ada render yang sedang dikirim, tunggu sebentar.")
            return
        self.busy = True
        step = "menyiapkan"
        try:
            self.tg.edit(chat, mid, "1/3 Menyimpan file dari Blender (resource dibungkus)...")
            res = self.bridge.export()
            if not res.get("ok"):
                self.tg.edit(chat, mid, "Gagal menyimpan: %s" % res.get("error", "?"), main_keyboard(self.settings))
                return
            size_mb = res["size"] / 1048576.0
            asset = safe_name(res.get("file", "scene"))
            note = "\n".join("! " + w for w in res.get("warnings", [])[:8])
            self.tg.edit(chat, mid, "2/3 Upload ke GitHub (%.1f MB)...%s" % (size_mb, ("\n" + note) if note else ""))
            tag = "render-%d" % int(time.time())
            step = "buat release"
            rel = self.gh.create_release(tag, self.cfg["BRANCH"])
            # res["path"] adalah alamat versi Windows/Wine (Z:\home\bridge\scene.blend) yang nggak ada di Termux.
            # File yang sama di sisi Termux ada di folder bridge.
            local_path = self.bridge.dir / Path(str(res["path"]).replace("\\", "/")).name
            step = "upload scene"
            self.gh.upload_asset(rel, str(local_path), asset)
            self.gh.prune(tag)
            p = PRESETS[preset]
            step = "jalankan workflow %s (cabang %s)" % (WORKFLOW, self.cfg["BRANCH"])
            self.gh.dispatch(self.cfg["BRANCH"], {
                "tag": tag, "asset": asset, "mode": mode, "frames": frames,
                "samples": p["samples"], "percent": p["percent"],
                "engine": self.settings["engine"], "blender": self.settings["blender"],
                "label": "%s (%s)" % (asset, preset), "cleanup": "true",
            })
            self.tg.edit(chat, mid, "3/3 Render dimulai di GitHub (%s, %s).\nHasil dikirim ke chat ini saat selesai.%s"
                         % (mode, preset, ("\n" + note) if note else ""), main_keyboard(self.settings))
        except urllib.error.HTTPError as exc:
            hint = " (cek izin token GitHub: Contents + Actions)" if exc.code in (401, 403, 404) else ""
            try:
                detail = json.loads(exc.read().decode("utf-8", "replace")).get("message", "")[:150]
            except Exception:
                detail = ""
            self.tg.edit(chat, mid, "Gagal ke GitHub saat %s: HTTP %d%s%s" % (
                step, exc.code, hint, ("\nGitHub: " + detail) if detail else ""), main_keyboard(self.settings))
        except (urllib.error.URLError, OSError) as exc:
            self.tg.edit(chat, mid, "Gagal: %s" % exc, main_keyboard(self.settings))
        finally:
            self.busy = False

    def convert(self, chat, url="", document=None):
        if not url and not document:
            self.tg.send(chat, CONVERT_HELP)
            return
        try:
            text = start_conversion(self.tg, self.gh, self.cfg["BRANCH"], self.settings["blender"], "render", url, document)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            text = "Gagal memulai konversi: %s" % exc
        self.tg.send(chat, text)

    def status_text(self):
        run = self.gh.latest_run()
        if not run:
            return "Belum ada render."
        st = run["status"] + ((" / " + run["conclusion"]) if run.get("conclusion") else "")
        return "Render terakhir: %s\n%s" % (st, run.get("html_url", ""))

    # -- penanganan update Telegram
    def handle(self, upd):
        if "callback_query" in upd:
            q = upd["callback_query"]
            if q["from"]["id"] != self.cfg["OWNER_ID"]:
                return
            msg = q["message"]
            chat, mid, data = msg["chat"]["id"], msg["message_id"], q.get("data", "")
            self.tg.call("answerCallbackQuery", callback_query_id=q["id"])
            print("[agent] tombol: %s (Blender=%s, engine=%s)" % (data, self.settings["blender"], self.settings["engine"]), flush=True)
            if data.startswith("go:"):
                _, mode, preset = data.split(":")
                self.run_render(chat, mid, mode, preset)
            elif data == "set:blender":
                self.settings["blender"] = "4.0.2" if self.settings["blender"] == "2.80" else "2.80"
                self.tg.edit(chat, mid, menu_text(self.bridge, self.settings), main_keyboard(self.settings))
            elif data == "set:engine":
                order = ["keep", "cycles", "eevee"]
                self.settings["engine"] = order[(order.index(self.settings["engine"]) + 1) % 3]
                self.tg.edit(chat, mid, menu_text(self.bridge, self.settings), main_keyboard(self.settings))
            elif data == "status":
                self.tg.edit(chat, mid, self.status_text(), main_keyboard(self.settings))
            elif data == "menu":
                self.tg.edit(chat, mid, menu_text(self.bridge, self.settings), main_keyboard(self.settings))
            return

        msg = upd.get("message")
        if not msg or msg.get("from", {}).get("id") != self.cfg["OWNER_ID"]:
            return
        chat = msg["chat"]["id"]
        if msg.get("document"):     # berkas model kiriman user -> konversi ke .blend
            self.convert(chat, document=msg["document"])
            return
        text = (msg.get("text") or "").strip()
        cmd, arg = (text.split(None, 1) + [""])[:2] if text else ("", "")
        cmd = cmd.split("@")[0].lower()
        if cmd == "/convert":
            self.convert(chat, url=arg.strip())
        elif only_links(text):    # cukup kirim link saja (boleh beberapa: digabung jadi satu .blend)
            self.convert(chat, url=text)
        elif cmd in ("/start", "/menu", "/render"):
            self.tg.send(chat, menu_text(self.bridge, self.settings), main_keyboard(self.settings))
        elif cmd == "/anim":   # /anim 1-24 final
            parts = arg.split()
            frames = next((p for p in parts if re.match(r"^\d+(-\d+)?$", p)), "")
            preset = "final" if "final" in parts else "draft"
            mid = self.tg.send(chat, "Memulai...")["message_id"]
            self.run_render(chat, mid, "animation", preset, frames)
        elif cmd == "/still":   # /still 12 final
            parts = arg.split()
            frames = next((p for p in parts if p.isdigit()), "")
            preset = "final" if "final" in parts else "draft"
            mid = self.tg.send(chat, "Memulai...")["message_id"]
            self.run_render(chat, mid, "still", preset, frames)
        elif cmd == "/id":
            self.tg.send(chat, "ID kamu: %d" % msg["from"]["id"])
        else:
            self.tg.send(chat, "Ketik /menu untuk tombol render.\n/still 12 final, /anim 1-24 draft juga bisa.\n"
                               "Kirim file model atau /convert <link> untuk diubah jadi .blend.")

    def loop(self):
        offset = 0
        print("Agent jalan. Tekan Ctrl+C untuk berhenti.")
        self.tg.send(self.cfg["OWNER_ID"], "Agent HP aktif. Ketik /menu.")
        while True:
            try:
                updates = self.tg.call("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "callback_query"])["result"]
            except (urllib.error.URLError, OSError, ValueError) as exc:
                print("getUpdates gagal:", exc)
                time.sleep(5)
                continue
            for upd in updates:
                offset = upd["update_id"] + 1
                try:
                    self.handle(upd)
                except Exception as exc:   # satu update rusak jangan mematikan agent
                    print("error:", exc)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--help":
        print(__doc__)
        return
    Agent(load_config()).loop()


if __name__ == "__main__":
    main()
