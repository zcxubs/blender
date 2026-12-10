bl_info = {
    "name": "Render Bridge (Termux)",
    "author": "zcxubs",
    "version": (1, 1, 0),
    "blender": (2, 80, 0),
    "description": "Simpan salinan .blend (resource dibungkus) atas permintaan agent Termux (folder bersama) atau bot GitHub (Mode cloud)",
    "category": "Import-Export",
}

import json
import os
import re
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import bpy
from bpy.props import BoolProperty, StringProperty

# Folder bersama dengan Termux. Di Mobox, drive Z: = folder files Termux (isinya home dan usr).
DEFAULT_DIR = r"Z:\home\bridge"
POLL = 1.0

_last_req = None
_last_status = 0.0


def bridge_dir():
    d = os.environ.get("BRIDGE_DIR") or DEFAULT_DIR
    os.makedirs(d, exist_ok=True)
    return d


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def scene_summary():
    sc = bpy.context.scene
    r = sc.render
    info = {
        "blender": bpy.app.version_string,
        "file": os.path.basename(bpy.data.filepath) or "untitled.blend",
        "scene": sc.name,
        "engine": r.engine,
        "width": int(r.resolution_x * r.resolution_percentage / 100),
        "height": int(r.resolution_y * r.resolution_percentage / 100),
        "frame_start": sc.frame_start,
        "frame_end": sc.frame_end,
        "frame_current": sc.frame_current,
        "camera": bool(sc.camera),
    }
    if r.engine == "CYCLES":
        info["samples"] = sc.cycles.samples
    elif r.engine == "BLENDER_EEVEE":
        info["samples"] = sc.eevee.taa_render_samples
    return info


def preflight():
    warnings = []
    for img in bpy.data.images:
        if img.name in ("Render Result", "Viewer Node") or img.source == "GENERATED":
            continue
        if img.source in ("MOVIE", "SEQUENCE"):
            warnings.append("Video/sequence nggak bisa dibungkus: %s" % img.filepath)
        elif not img.packed_file:
            warnings.append("Gambar belum terbungkus/hilang: %s" % (img.filepath or img.name))
    for lib in bpy.data.libraries:
        warnings.append("File link (library) nggak ikut: %s" % lib.filepath)
    return warnings[:20]


def pack_everything():
    try:
        bpy.ops.file.pack_all()
    except Exception:
        # Cadangan kalau operator butuh konteks UI.
        for img in bpy.data.images:
            if img.source == "FILE" and not img.packed_file:
                try:
                    img.pack()
                except Exception:
                    pass


def export_copy(out=None):
    """Simpan salinan scene (resource dibungkus). Tanpa argumen: ke folder bersama Termux (perilaku lama)."""
    out = out or os.path.join(bridge_dir(), "scene.blend")
    tmp = out + ".part"
    prev_autopack = bpy.data.use_autopack
    try:
        bpy.data.use_autopack = True
        pack_everything()
        warnings = preflight()
        bpy.ops.wm.save_as_mainfile(filepath=tmp, copy=True, compress=True)
    finally:
        bpy.data.use_autopack = prev_autopack
    os.replace(tmp, out)
    result = {"ok": True, "path": out, "size": os.path.getsize(out), "warnings": warnings}
    result.update(scene_summary())
    return result


def handle_request(req):
    action = req.get("action")
    if action == "export":
        return export_copy()
    if action == "ping":
        return dict(ok=True, **scene_summary())
    return {"ok": False, "error": "aksi tidak dikenal: %s" % action}


# ====================================================================================
# Mode cloud: add-on bertanya ke GitHub sendiri (tanpa Termux). Hanya koneksi KELUAR dari HP.
#
#   bot Telegram di GitHub Actions --tulis--> release "bridge-req" --dibaca add-on (tiap beberapa detik)
#   add-on --tulis status--> release "bridge-res" --dibaca bot
#   add-on: simpan scene -> upload ke Release render-<waktu> -> picu workflow render.yml
#
# Semua jaringan jalan di thread terpisah supaya Blender tidak macet. Menyimpan scene
# (bpy) tetap di thread utama lewat timer. Jalur folder bersama Termux di atas tidak diubah.
# ====================================================================================
GH_API = os.environ.get("GITHUB_API_BASE", "https://api.github.com").rstrip("/")
WORKFLOW = "render.yml"
REQ_TAG = "bridge-req"
RES_TAG = "bridge-res"
CLOUD_POLL = float(os.environ.get("RENDER_BRIDGE_CLOUD_POLL") or 5)     # detik antar cek permintaan
BEAT_IDLE = float(os.environ.get("RENDER_BRIDGE_BEAT_IDLE") or 30)      # detik antar laporan status saat diam
BEAT_BUSY = float(os.environ.get("RENDER_BRIDGE_BEAT_BUSY") or 5)       # ... saat ada pekerjaan
REQ_MAX_AGE = 15 * 60          # permintaan yang lebih tua dari ini diabaikan
EXPORT_WAIT = 300              # batas tunggu thread utama menyimpan scene

PRESETS = {
    "draft": {"percent": "50", "samples": "32"},
    "final": {"percent": "", "samples": ""},
}
MODES = ("still", "animation")
BLENDERS = ("2.80", "4.0.2")
ENGINES = ("keep", "cycles", "eevee")
FRAMES_RE = re.compile(r"[0-9]+(-[0-9]+)?|")


class GhError(Exception):
    def __init__(self, msg, code=None):
        Exception.__init__(self, msg)
        self.code = code


_SSL = None


def _ssl_context():
    """Pakai bundel sertifikat certifi kalau ada (toko sertifikat Wine sering kosong)."""
    global _SSL
    if _SSL is None:
        try:
            import certifi
            _SSL = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            _SSL = ssl.create_default_context()
    return _SSL


def _net_error(exc):
    text = str(getattr(exc, "reason", None) or exc)
    if "CERTIFICATE_VERIFY_FAILED" in text or "certificate" in text.lower():
        return ("Sertifikat HTTPS GitHub ditolak (%s). Di Mobox/Wine toko sertifikat root bisa kosong; "
                "verifikasi sengaja tidak dimatikan." % text)
    return text


def safe_name(name):
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.splitext(os.path.basename(name or ""))[0]).strip("._") or "scene"
    return base[:60] + ".blend"


class _ProgressFile(object):
    """Pembungkus file untuk upload: melapor jumlah byte yang sudah terkirim."""

    def __init__(self, fh, total, cb):
        self.fh, self.total, self.cb, self.sent = fh, total, cb, 0

    def read(self, n=-1):
        data = self.fh.read(n)
        self.sent += len(data)
        self.cb(self.sent, self.total)
        return data


class GhClient(object):
    def __init__(self, token, repo, branch="main"):
        self.token, self.repo, self.branch = token, repo, branch or "main"

    def _open(self, method, url, body=None, raw=None, headers=None, timeout=30):
        h = {"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
             "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "render-bridge-addon"}
        if headers:
            h.update(headers)
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h["Content-Type"] = "application/json"
        elif raw is not None:
            data = raw
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return 304, exc.headers, b""
            detail = ""
            try:
                detail = json.loads(exc.read().decode("utf-8", "replace")).get("message", "")
            except Exception:
                pass
            raise GhError("HTTP %d %s" % (exc.code, detail), exc.code)
        except (urllib.error.URLError, OSError) as exc:
            raise GhError(_net_error(exc))

    def api(self, method, path, body=None, timeout=30):
        _, _, payload = self._open(method, "%s/repos/%s%s" % (GH_API, self.repo, path), body=body, timeout=timeout)
        return json.loads(payload) if payload else {}

    def get_release(self, tag, etag=None):
        """(status, release, etag). 404 -> (404, None, None); 304 -> (304, None, etag) kalau nggak berubah."""
        url = "%s/repos/%s/releases/tags/%s" % (GH_API, self.repo, urllib.parse.quote(tag))
        try:
            st, hd, payload = self._open("GET", url, headers={"If-None-Match": etag} if etag else None)
        except GhError as exc:
            if exc.code == 404:
                return 404, None, None
            raise
        if st == 304:
            return 304, None, etag
        return 200, json.loads(payload), hd.get("ETag")

    def new_release(self, tag, body="{}"):
        return self.api("POST", "/releases", {"tag_name": tag, "target_commitish": self.branch, "name": tag,
                                              "body": body, "prerelease": True})

    def ensure_release(self, tag):
        _, rel, _ = self.get_release(tag)
        return rel or self.new_release(tag)

    def set_body(self, release_id, text):
        self.api("PATCH", "/releases/%d" % release_id, {"body": text})

    def upload_asset(self, release, path, name, cb):
        base = release["upload_url"].split("{")[0]
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            self._open("POST", "%s?name=%s" % (base, urllib.parse.quote(name)), raw=_ProgressFile(fh, size, cb),
                       headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
                       timeout=1800)

    def dispatch(self, inputs):
        self.api("POST", "/actions/workflows/%s/dispatches" % WORKFLOW, {"ref": self.branch, "inputs": inputs})

    def prune(self, keep_tag):
        """Hapus release render-* lama (beserta tag-nya) supaya repo nggak penuh."""
        try:
            for rel in self.api("GET", "/releases?per_page=30"):
                tag = rel.get("tag_name", "")
                if tag.startswith("render-") and tag != keep_tag:
                    self.api("DELETE", "/releases/%d" % rel["id"])
                    try:
                        self.api("DELETE", "/git/refs/tags/%s" % tag)
                    except GhError:
                        pass
        except GhError:
            pass


def _parse_json(text):
    try:
        data = json.loads(text or "")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def check_request(req):
    """Validasi ketat nilai dari permintaan (anggap input luar). Mengembalikan dict bersih atau melempar ValueError."""
    mode, preset = req.get("mode"), req.get("preset")
    frames = str(req.get("frames") or "")
    blender = str(req.get("blender") or "2.80")
    engine = str(req.get("engine") or "keep")
    if mode not in MODES:
        raise ValueError("mode tidak valid")
    if preset not in PRESETS:
        raise ValueError("preset tidak valid")
    if not FRAMES_RE.fullmatch(frames):
        raise ValueError("frames tidak valid")
    if blender not in BLENDERS:
        raise ValueError("versi Blender tidak valid")
    if engine not in ENGINES:
        raise ValueError("engine tidak valid")
    return {"mode": mode, "preset": preset, "frames": frames, "blender": blender, "engine": engine}


class Cloud(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.cfg = None
        self.stop_evt = None
        self.thread = None
        self.status = "mati"
        self.last_error = ""
        self.summary = {}
        self.export_req = None
        self.job = {}
        self.active = False
        self.res_id = None
        self.handled_id = None
        self.last_cfg_check = 0.0

    # ---- dipanggil dari thread utama
    def configure(self, cfg):
        if cfg == self.cfg and (cfg is None or (self.thread and self.thread.is_alive())):
            return
        if self.stop_evt:
            self.stop_evt.set()
        self.cfg = cfg
        self.thread = None
        self.res_id = None
        if cfg is None:
            if self.status != "belum lengkap":
                self.status = "mati"
            return
        self.status = "menyambung..."
        self.last_error = ""
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(cfg, self.stop_evt), daemon=True)
        self.thread.start()

    def take_export(self):
        with self.lock:
            req, self.export_req = self.export_req, None
        return req

    # ---- status / dokumen laporan
    def _set_status(self, status, error=""):
        self.status, self.last_error = status, error

    def _doc(self):
        with self.lock:
            job = dict(self.job)
            summary = dict(self.summary)
        doc = {"v": 1, "ts": time.time(), "summary": summary, "state": job.pop("state", "idle")}
        doc.update(job)
        return doc

    def _publish(self, gh):
        if self.res_id is None:
            return
        with self.write_lock:
            gh.set_body(self.res_id, json.dumps(self._doc(), separators=(",", ":")))

    def _job_set(self, **kw):
        with self.lock:
            self.job.update(kw)

    # ---- thread pemantau
    def _run(self, cfg, stop):
        gh = GhClient(cfg["token"], cfg["repo"], cfg.get("branch"))
        req_etag, last_beat = None, 0.0
        while not stop.is_set():
            delay = CLOUD_POLL
            try:
                if self.res_id is None:
                    rel = gh.ensure_release(RES_TAG)
                    self.res_id = rel["id"]
                    self.handled_id = _parse_json(rel.get("body")).get("req_id")
                    self._set_status("tersambung")
                now = time.time()
                if now - last_beat >= (BEAT_BUSY if self.active else BEAT_IDLE):
                    self._publish(gh)
                    last_beat = now
                st, rel, etag = gh.get_release(REQ_TAG, req_etag)
                if st == 200 and rel is not None:
                    req = _parse_json(rel.get("body"))
                    rid = req.get("id")
                    if not rid or rid == self.handled_id:
                        req_etag = etag
                    elif time.time() - float(req.get("ts") or 0) > REQ_MAX_AGE:
                        req_etag = etag            # permintaan basi, abaikan
                    elif not self.active:
                        req_etag = etag
                        self.handled_id = rid
                        self.active = True
                        self.job = {"req_id": rid, "state": "saving", "detail": "", "progress": 0}
                        threading.Thread(target=self._job_run, args=(gh, req), daemon=True).start()
                        last_beat = 0.0            # laporkan "saving" segera
                    # kalau masih sibuk, etag sengaja nggak disimpan supaya dibaca lagi nanti
                if self.status != "tersambung":
                    self._set_status("tersambung")
            except GhError as exc:
                hint = ""
                if exc.code in (401, 403, 404):
                    hint = " (cek token: Contents + Actions Read/Write, dan nama repo)"
                self._set_status("error", "%s%s" % (exc, hint))
                delay = 15
            except Exception as exc:   # jangan matikan thread karena satu kejutan
                self._set_status("error", "%s: %s" % (type(exc).__name__, exc))
                delay = 15
            stop.wait(delay)

    # ---- thread pekerjaan: simpan -> upload -> dispatch
    def _ask_export(self, rid):
        ev = threading.Event()
        req = {"id": rid, "event": ev, "path": None, "warnings": [], "error": None}
        with self.lock:
            self.export_req = req
        if not ev.wait(EXPORT_WAIT):
            with self.lock:
                if self.export_req is req:
                    self.export_req = None
            raise RuntimeError("Blender sibuk atau nggak merespons selama %d detik" % EXPORT_WAIT)
        if req["error"]:
            raise RuntimeError(req["error"])
        return req

    def _job_run(self, gh, req):
        rid, path = req["id"], None
        try:
            params = check_request(req)
            self._job_set(state="saving", detail="Menyimpan scene (resource dibungkus)")
            self._publish(gh)
            exp = self._ask_export(rid)
            path = exp["path"]
            size = os.path.getsize(path)
            with self.lock:
                fname = self.summary.get("file") or "scene"
            asset = safe_name(fname)
            tag = "render-%d" % int(time.time())
            self._job_set(state="uploading", size=size, progress=0, asset=asset, tag=tag, warnings=exp["warnings"][:8])
            self._publish(gh)

            last = [0.0]

            def progress(sent, total):
                if time.time() - last[0] >= 1.0 or sent >= total:
                    last[0] = time.time()
                    self._job_set(progress=int(sent * 100 / max(total, 1)))

            rel = gh.new_release(tag, "Scene sementara untuk render (dihapus otomatis).")
            gh.upload_asset(rel, path, asset, progress)
            gh.prune(tag)
            preset = PRESETS[params["preset"]]
            self._job_set(state="dispatching", progress=100)
            gh.dispatch({
                "tag": tag, "asset": asset, "mode": params["mode"], "frames": params["frames"],
                "samples": preset["samples"], "percent": preset["percent"],
                "engine": params["engine"], "blender": params["blender"],
                "label": "%s (%s)" % (asset, params["preset"]), "cleanup": "true",
            })
            self._job_set(state="done", detail="Render dimulai di GitHub")
        except Exception as exc:
            msg = _net_error(exc) if isinstance(exc, (urllib.error.URLError, OSError)) else str(exc)
            self._job_set(state="error", error="%s" % (msg or type(exc).__name__))
        finally:
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
            try:
                self._publish(gh)
            except Exception:
                pass
            self.active = False


cloud = Cloud()


def _agent_cfg_path():
    base = (os.environ.get("BRIDGE_DIR") or DEFAULT_DIR).rstrip("\\/")
    return os.path.join(os.path.dirname(base), ".render_agent.json")


def read_cloud_config(require_enabled=True):
    """Gabungkan setelan Preferences, env, dan (cadangan) ~/.render_agent.json milik agent Termux."""
    try:
        prefs = bpy.context.preferences.addons[__name__].preferences
    except Exception:
        return None
    if require_enabled and not prefs.cloud_enabled:
        if cloud.status == "belum lengkap":
            cloud.status = "mati"
        return None
    agent_cfg = {}
    try:
        with open(_agent_cfg_path()) as fh:
            agent_cfg = json.load(fh)
    except (OSError, ValueError):
        pass
    token = (prefs.gh_token or "").strip() or os.environ.get("GH_TOKEN", "").strip() or str(agent_cfg.get("GH_TOKEN") or "")
    repo = (prefs.gh_repo or "").strip() or os.environ.get("GH_REPO", "").strip() or str(agent_cfg.get("GH_REPO") or "")
    if not token or not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", repo):
        cloud._set_status("belum lengkap", "Token GitHub atau nama repo belum diisi")
        return None
    return {"token": token, "repo": repo, "branch": (prefs.gh_branch or "main").strip() or "main"}


def cloud_selftest(cfg):
    """Cek token, repo, izin Actions, dan izin tulis Release. Mengembalikan (ok, teks)."""
    if not cfg:
        return False, "Isi token GitHub dan nama repo dulu."
    gh = GhClient(cfg["token"], cfg["repo"], cfg["branch"])
    try:
        gh.api("GET", "", timeout=15)
        gh.api("GET", "/actions/workflows/%s" % WORKFLOW, timeout=15)
        gh.ensure_release(RES_TAG)
    except GhError as exc:
        return False, "Gagal: %s" % exc
    return True, "Koneksi OK: repo, workflow %s, dan izin tulis Release siap." % WORKFLOW


def cloud_tick():
    """Dipanggil dari timer (thread utama): perbarui setelan dan layani permintaan simpan dari thread jaringan."""
    now = time.time()
    if now - cloud.last_cfg_check >= 5.0:
        cloud.last_cfg_check = now
        cloud.summary = scene_summary()
        cloud.configure(read_cloud_config())
    req = cloud.take_export()
    if req:
        try:
            out = os.path.join(tempfile.gettempdir(), "render_bridge_%s.blend" % str(req["id"])[:12])
            res = export_copy(out)
            req["path"], req["warnings"] = out, res.get("warnings", [])
            cloud.summary = scene_summary()
        except Exception as exc:
            req["error"] = "%s: %s" % (type(exc).__name__, exc)
        finally:
            req["event"].set()


class RenderBridgePrefs(bpy.types.AddonPreferences):
    bl_idname = __name__

    cloud_enabled: BoolProperty(
        name="Mode cloud (tanpa Termux)", default=False,
        description="Add-on bertanya ke GitHub sendiri; dikontrol dari bot Telegram yang jalan di GitHub Actions")
    gh_repo: StringProperty(name="Repo GitHub", default="zcxubs/blender")
    gh_branch: StringProperty(name="Branch", default="main")
    gh_token: StringProperty(
        name="Token GitHub", subtype="PASSWORD",
        description="Kosong = pakai GH_TOKEN dari ~/.render_agent.json (Termux). Izin: Contents + Actions Read/Write")

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "cloud_enabled")
        col.prop(self, "gh_repo")
        col.prop(self, "gh_branch")
        col.prop(self, "gh_token")
        col.operator("render_bridge.test_cloud")
        col.label(text="Status: %s" % cloud.status)
        if cloud.last_error:
            col.label(text=cloud.last_error[:90])
        col.label(text="Jalur Termux (folder bersama) tetap jalan, nggak terpengaruh mode ini.")


class RENDERBRIDGE_OT_test_cloud(bpy.types.Operator):
    bl_idname = "render_bridge.test_cloud"
    bl_label = "Tes koneksi GitHub"

    def execute(self, context):
        ok, text = cloud_selftest(read_cloud_config(require_enabled=False))
        self.report({"INFO"} if ok else {"ERROR"}, text)
        return {"FINISHED"}


CLASSES = (RenderBridgePrefs, RENDERBRIDGE_OT_test_cloud)


def tick():
    global _last_req, _last_status
    try:
        d = bridge_dir()
        now = time.time()
        if now - _last_status >= 2.0:
            write_json(os.path.join(d, "status.json"), dict(ts=now, **scene_summary()))
            _last_status = now
        req_path = os.path.join(d, "request.json")
        if os.path.exists(req_path):
            with open(req_path) as fh:
                req = json.load(fh)
            if req.get("id") != _last_req:
                _last_req = req.get("id")
                try:
                    res = handle_request(req)
                except Exception as exc:
                    res = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
                res["id"] = req.get("id")
                write_json(os.path.join(d, "response.json"), res)
    except Exception:
        pass   # jangan sampai timer mati karena file setengah tertulis
    try:
        cloud_tick()
    except Exception:
        pass   # mode cloud nggak boleh mengganggu jalur Termux
    return POLL


def register():
    for cls in CLASSES:
        try:
            bpy.utils.register_class(cls)
        except Exception:
            pass
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    cloud.configure(None)
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass


if __name__ == "__main__":
    register()
