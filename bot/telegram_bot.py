#!/usr/bin/env python3
"""Bot Telegram untuk mengontrol Blender 4.0 yang jalan di GitHub Actions.

Hanya pakai stdlib Python. Konfigurasi lewat environment variable:
  TELEGRAM_BOT_TOKEN   token dari @BotFather (wajib)
  TELEGRAM_CHAT_ID     ID Telegram kamu; cuma user ini yang boleh kasih perintah.
                       Kalau kosong, bot masuk "setup mode": balas ID pengirim lalu berhenti.
  IDLE_TIMEOUT_MIN     auto-stop kalau nggak ada perintah N menit (default 30)
  ALLOW_PY             0 = matikan /py, /run dan /ai (default 1)
  GEMINI_API_KEY       key Gemini (gratis, aistudio.google.com/apikey) untuk /ai
  GEMINI_MODELS        daftar model dipisah koma (default gemini-3.5-flash,gemini-2.5-flash)
  GEMINI_PRO_MODELS    model untuk /aipro (default gemini-2.5-pro,gemini-3.5-flash)
  DISPLAY              display Xvfb (default :99)
"""

import base64
import hashlib
import html as html_lib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlparse

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
OWNER = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
API_BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
DISPLAY = os.environ.get("DISPLAY", ":99")
try:
    IDLE_MIN = float(os.environ.get("IDLE_TIMEOUT_MIN") or 30)
except ValueError:
    IDLE_MIN = 30.0

IPC = Path(os.environ.get("BL_IPC_DIR", "/tmp/bl_ipc"))
CMD_DIR = IPC / "cmd"
RES_DIR = IPC / "res"
READY_FILE = IPC / "ready.json"
RENDER_PNG = IPC / "last_render.png"
RENDER_DONE = IPC / "render_done.json"
SHOT_DIR = Path(os.environ.get("SHOT_DIR", "/tmp/bl_shots"))
BLENDER_LOG = Path(os.environ.get("BLENDER_LOG", "/tmp/blender.log"))
REPO_ROOT = Path(os.environ.get("GITHUB_WORKSPACE") or os.getcwd()).resolve()
API = f"{API_BASE}/bot{TOKEN}"
ALLOW_PY = os.environ.get("ALLOW_PY", "1") != "0"
SNIPPET_DIR = REPO_ROOT / "snippets"
SNIPPET_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")

SETTLE_INTERVAL = float(os.environ.get("SHOT_SETTLE_INTERVAL") or 1.0)  # jeda antar jepretan saat nunggu layar stabil
SETTLE_MAX = float(os.environ.get("SHOT_SETTLE_MAX") or 25)             # batas tunggu (detik)
REMOTE_INFO = Path(os.environ.get("RUSTDESK_INFO", "/tmp/rustdesk_info.json"))
REMOTE_LOG = Path(os.environ.get("RUSTDESK_LOG", "/tmp/rustdesk.log"))
UPLOAD_DIR = Path(os.environ.get("BL_UPLOAD_DIR", "/tmp/bl_uploads"))
TG_FILE_LIMIT = 20 * 1024 * 1024  # batas download Bot API Telegram
ZIP_MAX_FILES = 2000
ZIP_MAX_BYTES = 500 * 1024 * 1024
URL_MAX_BYTES = 500 * 1024 * 1024
URL_ALLOW_PRIVATE = os.environ.get("URL_ALLOW_PRIVATE") == "1"  # KHUSUS TES: izinkan http dan alamat lokal
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
# Urutan pilihan kalau di dalam zip ada beberapa file model.
MODEL_EXTS = [".fbx", ".obj", ".glb", ".gltf", ".usd", ".usdz", ".usda", ".usdc", ".dae", ".abc", ".stl", ".ply", ".blend"]

GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_BASE = os.environ.get("GEMINI_API_BASE", "https://generativelanguage.googleapis.com").rstrip("/")
PRO_MODELS = [
    m.strip()
    for m in (os.environ.get("GEMINI_PRO_MODELS") or "gemini-2.5-pro,gemini-3.5-flash").split(",")
    if m.strip()
]
GEMINI_MODELS = [
    m.strip()
    for m in (os.environ.get("GEMINI_MODELS") or "gemini-3.5-flash,gemini-2.5-flash").split(",")
    if m.strip()
]
# Kode dari AI yang mengandung ini ditolak (pakai /py sendiri kalau memang butuh).
DANGEROUS_RE = re.compile(
    r"\b(os|sys|subprocess|socket|shutil|urllib|requests|ctypes|importlib|pathlib|http|ftplib)\b"
    r"|__import__|\bopen\s*\(|\beval\s*\(|\bexec\s*\(|\bcompile\s*\(|quit_blender|\bwipe\b|read_factory_settings"
)
AI_SYSTEM_PROMPT = """You write short Python (bpy) scripts for Blender 4.0.x, which is running WITH a GUI on a headless Linux server (software OpenGL, no GPU).
The script is run with exec() on Blender's main thread. These names already exist: bpy, win (the main Window), screen (= win.screen), open_workspace(name), open_properties_tab(name). Only import bpy, math, mathutils or random if needed.
Rules:
- The user writes Indonesian. "tab X", "buka tab X", "pindah ke X" normally means the WORKSPACE tabs along the TOP of the window (Layout, Modeling, Sculpting, UV Editing, Texture Paint, Shading, Animation, Rendering, Compositing, Geometry Nodes, Scripting), NOT only the Properties editor on the right. Whenever the name matches a workspace (render -> Rendering, shading -> Shading, ...) call open_workspace("Rendering") etc. (fuzzy, case-insensitive). If a Properties tab with that name also exists (render, output, view_layer, scene, world, object, modifiers, material, ...), ALSO call open_properties_tab("render") so both are shown. Prefer these two helpers over hand-written code for navigation.
- There is NO GPU: Material Preview / Rendered viewport shading (e.g. the Shading workspace) is extremely slow and freezes Blender. Do not switch to the Shading workspace or change viewport shading unless the user explicitly asks. For HDRI / world environment requests, just call open_properties_tab("world") in the current workspace (World tab -> Surface -> Color -> Environment Texture).
- Reply with ONLY code blocks and nothing else: one ```python block (short Indonesian comments inside) and optionally one ```ui block. Omit the python block if no Python is needed.
- You are given a screenshot of the Blender screen (1600x900) and the state. LOOK at the screenshot first: splash screens, Quick Setup dialogs, popups or menus may be covering the UI, and Python CANNOT close those.
- The ui block lists physical keyboard/mouse actions on the screen, one per line, max 10: `key <combo>` (xdotool names, e.g. key Escape, key Return, key ctrl+z), `click <x> <y>` (pixel position in the 1600x900 screenshot), `wait <seconds>` (max 5). Use it to close the splash/popups (key Escape, or click the dialog's button) or to press things Python cannot reach. Pick click coordinates from the screenshot, never guess. Python runs first, then the ui actions.
- Use the Blender 4.0 API only. The Eevee engine id is 'BLENDER_EEVEE'.
- Switch workspace (top tabs): win.workspace = bpy.data.workspaces["Rendering"] (use the names from the state).
- Switch Properties editor tab: find the area with a.type == "PROPERTIES" in win.screen.areas and set area.spaces.active.context to one of 'TOOL','RENDER','OUTPUT','VIEW_LAYER','SCENE','WORLD','COLLECTION','OBJECT','MODIFIERS','PARTICLES','PHYSICS','CONSTRAINTS','DATA','MATERIAL','TEXTURE'.
- Change what an editor area shows: area.type = 'VIEW_3D' / 'NODE_EDITOR' / 'IMAGE_EDITOR' / 'OUTLINER' etc.
- Operators that need UI context: with bpy.context.temp_override(window=win, screen=win.screen): ...
- Start a render: inside that override call bpy.ops.render.render('INVOKE_DEFAULT').
- Use print() to report what you did or found.
- Never use os, sys, subprocess, sockets, network, open(), eval, exec, and never delete or overwrite files. Never quit Blender.
- Keep the code minimal. If the request is impossible or unclear, write code that only prints a short explanation in Indonesian."""

stop = threading.Event()
state = {
    "last": time.time(),
    "rendering": False,
    "pending": None,      # kode dari AI yang nunggu /ok
    "pending_t": 0.0,
    "last_req": "",       # permintaan /ai terakhir (konteks buat follow-up)
    "last_code": "",
    "last_result": "",
}

HELP = """Kode perintah Blender bot:

/ss  - screenshot layar Blender
/ssf - screenshot kualitas penuh (dikirim sebagai file)
/ws [nama] - ganti workspace (tab atas). Tanpa nama = daftar. Contoh: /ws rendering
/tab [nama] - ganti tab Properties. Contoh: /tab render, /tab output, /tab world
/py <kode> - jalankan kode Python (bpy) langsung di Blender
/run [nama] - jalankan snippet dari folder snippets/ (tanpa nama = daftar)
/ai <permintaan> - AI liat layar lalu bikinin kode/aksi (contoh: /ai buka tab render), lalu /ok buat jalanin, /batal buat buang
/aipro <permintaan> - sama, tapi pakai model yang lebih pintar (lebih lambat, batas gratis lebih ketat)
/render - mulai render frame sekarang (hasil dikirim otomatis)
/result - kirim hasil render terakhir (file penuh)
/engine <cycles|eevee|workbench>
/samples <n> - jumlah samples
/res <lebar> <tinggi> [persen]
/frame <n> - pindah ke frame n
/remote - kirim ulang ID + password RustDesk buat remote desktop (/remote log = log-nya)
/key <tombol> - tekan tombol di layar Blender (Escape, Return, ctrl+z, ...)
/click <x> <y> - klik di posisi layar (1600x900), mis. buat nutup popup
/open <path.blend> - buka file .blend dari repo
/import <link> - download & import model dari link MediaFire / Google Drive / Dropbox / link langsung (file .zip juga bisa, maks 500 MB)
/import <path> - import model dari repo (obj, fbx, glb, gltf, stl, ply, dae, abc, usd, blend, atau .zip berisi model)
Kirim FILE model langsung ke chat (.obj .fbx .glb .gltf .stl .ply .dae .abc .usd/.usdz .blend, atau .zip berisi model, maks 20 MB): bot otomatis pilih importer sesuai ekstensinya
/info - info scene Blender
/log [n] - n baris terakhir log Blender
/ping - cek bot & Blender
/stop - matikan Blender & bot"""

BOT_COMMANDS = [
    ("ss", "Screenshot layar Blender"),
    ("ssf", "Screenshot kualitas penuh"),
    ("ws", "Ganti workspace (mis. rendering)"),
    ("tab", "Ganti tab Properties (mis. render)"),
    ("py", "Jalankan kode Python di Blender"),
    ("run", "Jalankan snippet dari repo"),
    ("ai", "Minta AI bikinin kode Blender"),
    ("aipro", "Sama, model lebih pintar"),
    ("ok", "Jalankan kode dari AI"),
    ("batal", "Buang kode dari AI"),
    ("render", "Mulai render"),
    ("result", "Kirim hasil render terakhir"),
    ("engine", "Ganti render engine"),
    ("samples", "Atur samples"),
    ("res", "Atur resolusi"),
    ("frame", "Pindah frame"),
    ("remote", "ID + password RustDesk"),
    ("key", "Tekan tombol (mis. Escape)"),
    ("click", "Klik posisi layar"),
    ("open", "Buka file .blend"),
    ("import", "Import model dari link atau repo"),
    ("info", "Info scene"),
    ("log", "Log Blender"),
    ("ping", "Cek bot"),
    ("stop", "Matikan semuanya"),
    ("help", "Daftar perintah"),
]


def log(msg):
    print(f"[bot] {msg}", flush=True)


# ------------------------------------------------------------- Telegram API

def tg(method, params=None, timeout=40):
    req = urllib.request.Request(
        f"{API}/{method}",
        data=json.dumps(params or {}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def send(chat, text):
    text = text or "(kosong)"
    for i in range(0, len(text), 3900):
        try:
            tg("sendMessage", {"chat_id": chat, "text": text[i:i + 3900]})
        except Exception as exc:
            log(f"gagal kirim pesan: {type(exc).__name__}")


def send_file(chat, path, kind="photo", caption=""):
    path = Path(path)
    boundary = "----bl" + uuid.uuid4().hex

    def field(name, value):
        return (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n"
        ).encode()

    body = field("chat_id", chat)
    if caption:
        body += field("caption", caption[:1000])
    form_name = "photo" if kind == "photo" else "document"
    body += (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{form_name}\"; "
        f"filename=\"{path.name}\"\r\nContent-Type: image/png\r\n\r\n"
    ).encode() + path.read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"{API}/send{'Photo' if kind == 'photo' else 'Document'}",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        urllib.request.urlopen(req, timeout=90).read()
    except Exception as exc:
        log(f"gagal kirim file: {type(exc).__name__}")
        send(chat, f"Gagal kirim gambar ({type(exc).__name__}).")


# ------------------------------------------------------------------ Blender

def blender(cmd, timeout=20, **args):
    """Kirim perintah ke script di dalam Blender, tunggu hasilnya."""
    cid = uuid.uuid4().hex[:12]
    CMD_DIR.mkdir(parents=True, exist_ok=True)
    RES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CMD_DIR / f"{cid}.tmp"
    tmp.write_text(json.dumps({"id": cid, "cmd": cmd, "args": args}))
    tmp.replace(CMD_DIR / f"{cid}.json")
    res_file = RES_DIR / f"{cid}.json"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if res_file.exists():
            try:
                data = json.loads(res_file.read_text())
                res_file.unlink()
                return data
            except json.JSONDecodeError:
                pass
        time.sleep(0.15)
    return {"ok": False, "error": "Blender nggak jawab (timeout). Coba /log"}


def take_screenshot(ext="png"):
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    out = SHOT_DIR / f"shot_{int(time.time() * 1000)}.{ext}"
    subprocess.run(
        ["import", "-display", DISPLAY, "-window", "root", str(out)],
        check=True, timeout=30, capture_output=True,
    )
    return out


def stable_screenshot(ext="png"):
    """Jepret setelah layar berhenti berubah. Blender tanpa GPU lambat redraw, jadi jepretan
    langsung sering masih menampilkan keadaan sebelumnya. Berhenti kalau dua jepretan berurutan identik."""
    deadline = time.time() + SETTLE_MAX
    prev = take_screenshot(ext)
    prev_hash = hashlib.md5(prev.read_bytes()).hexdigest()
    while time.time() < deadline:
        time.sleep(SETTLE_INTERVAL)
        cur = take_screenshot(ext)
        cur_hash = hashlib.md5(cur.read_bytes()).hexdigest()
        prev.unlink(missing_ok=True)
        prev = cur
        if cur_hash == prev_hash:
            break
        prev_hash = cur_hash
    return prev


def remote_active():
    """True kalau ada sesi RustDesk yang lagi tersambung (RustDesk membuka proses `--cm` saat ada koneksi masuk)."""
    try:
        return subprocess.run(["pgrep", "-f", "rustdesk.* --cm"], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def _remote_info():
    try:
        return json.loads(REMOTE_INFO.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def remote_text():
    info = _remote_info()
    if info is None:
        return "RustDesk belum siap (masih start, atau dimatikan lewat input rustdesk=false). Coba lagi sebentar."
    if not info.get("ok"):
        return "❌ RustDesk gagal: " + str(info.get("error", "?")) + "\nKirim /remote log buat lihat lognya."
    rid = re.sub(r"\D", "", str(info.get("id", "")))
    grouped = " ".join(rid[i:i + 3] for i in range(0, len(rid), 3))
    return (
        "🖥️ RustDesk siap\n"
        f"ID: {grouped}\n"
        f"Password: {info.get('password', '?')}\n\n"
        "Buka aplikasi RustDesk, masukin ID, lalu password. Selama sesi remote tersambung, bot nggak auto-stop. "
        "/stop buat matiin semuanya."
    )


def remote_log_text(n=40):
    """Ekor log RustDesk dengan ID dan password disensor."""
    text = tail(REMOTE_LOG, n)
    info = _remote_info() or {}
    for key in ("id", "password"):
        val = str(info.get(key) or "")
        if val:
            text = text.replace(val, "***")
    return text


def announce_remote():
    """Kirim ID + password begitu script RustDesk selesai menulis infonya."""
    end = time.time() + 150
    while time.time() < end and not stop.is_set():
        if REMOTE_INFO.exists():
            send(OWNER, remote_text())
            return
        time.sleep(2)


def xdo(*args):
    """Kirim input keyboard/mouse ke layar virtual (xdotool)."""
    env = dict(os.environ, DISPLAY=DISPLAY)
    return subprocess.run(["xdotool", *args], env=env, check=True, timeout=10, capture_output=True)


def dismiss_splash():
    """Tutup splash/Quick Setup Blender yang muncul saat start: mouse digeser keluar lalu Escape."""
    try:
        xdo("mousemove", "1500", "120")
        time.sleep(0.5)
        xdo("key", "Escape")
    except Exception as exc:
        log(f"dismiss_splash gagal: {type(exc).__name__}")


def shot(chat, full=False, delay=0.8):
    time.sleep(delay)  # kasih waktu Blender redraw
    try:
        blender("ping", timeout=30)  # balasan ping = Blender sudah lepas dari kerjaan berat
        path = stable_screenshot()
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or b"").decode(errors="replace").strip()[-600:]
        send(chat, f"Screenshot gagal (kode {exc.returncode}): {err or 'tanpa pesan'}\nCoba /log")
        return
    except Exception as exc:
        send(chat, f"Screenshot gagal: {type(exc).__name__}: {str(exc)[:300]}\nCoba /log")
        return
    send_file(chat, path, "document" if full else "photo", "Layar Blender")
    try:
        path.unlink()
    except OSError:
        pass


def tail(path, n):
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return "(log belum ada)"
    return "\n".join(lines[-n:]) or "(log kosong)"


def bl(chat, cmd, shot_delay=None, **args):
    """Jalankan perintah Blender, balas hasilnya, lalu (opsional) kirim screenshot."""
    res = blender(cmd, **args)
    if not res.get("ok"):
        send(chat, f"❌ {res.get('error', 'gagal')}")
        return res
    if res.get("message"):
        send(chat, f"✅ {res['message']}")
    if shot_delay is not None and not res.get("noshot"):
        shot(chat, delay=shot_delay)
    return res


def gemini_generate(prompt, image_b64=None, models=None):
    """Panggil Gemini (tier gratis). Coba model satu per satu kalau 404/429/503/respons kosong.

    image_b64: screenshot JPEG (base64) supaya AI bisa melihat layar Blender.
    """
    user_parts = [{"text": prompt}]
    if image_b64:
        user_parts.append({"inlineData": {"mimeType": "image/jpeg", "data": image_b64}})
    body = {
        "systemInstruction": {"parts": [{"text": AI_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": user_parts}],
        # Token "thinking" ikut terhitung di batas ini; kalau terlalu kecil jawabannya bisa kosong.
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192},
    }
    last_err = "tidak ada model yang bisa dipakai"
    for model in (models or GEMINI_MODELS):
        req = urllib.request.Request(
            f"{GEMINI_BASE}/v1beta/models/{model}:generateContent",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read()).get("error", {}).get("message", "")
            except Exception:
                detail = ""
            if exc.code in (404, 429, 503):
                last_err = f"{model}: HTTP {exc.code}" + (" (kena batas gratis, coba lagi sebentar)" if exc.code == 429 else "")
                continue
            raise RuntimeError(f"HTTP {exc.code} dari Gemini: {detail[:200] or 'cek GEMINI_API_KEY'}")
        except Exception as exc:
            last_err = f"{model}: {type(exc).__name__}"
            continue
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if text.strip():
            return text
        reason = cands[0].get("finishReason", "?") if cands else (data.get("promptFeedback") or {}).get("blockReason", "?")
        last_err = f"{model}: respons kosong ({reason})"
    raise RuntimeError(last_err)


UI_KEY_RE = re.compile(r"[A-Za-z0-9_+]{1,40}")


def parse_ui(text):
    """Baca blok aksi layar dari AI. Hanya key/click/wait yang valid yang lolos (maks 10)."""
    acts = []
    for line in text.splitlines():
        p = line.strip().split()
        if not p:
            continue
        op = p[0].lower()
        try:
            if op == "key" and len(p) == 2 and UI_KEY_RE.fullmatch(p[1]):
                acts.append(("key", p[1]))
            elif op == "click" and len(p) == 3 and 0 <= int(p[1]) < 1600 and 0 <= int(p[2]) < 900:
                acts.append(("click", int(p[1]), int(p[2])))
            elif op == "wait" and len(p) == 2 and 0 < float(p[1]) <= 5:
                acts.append(("wait", float(p[1])))
        except ValueError:
            continue
    return acts[:10]


def fmt_ui(acts):
    return "\n".join(" ".join(str(x) for x in a) for a in acts)


def run_ui(acts):
    for a in acts:
        if a[0] == "key":
            xdo("key", a[1])
        elif a[0] == "click":
            xdo("mousemove", str(a[1]), str(a[2]), "click", "1")
        else:
            time.sleep(a[1])
            continue
        time.sleep(0.6)


def extract_blocks(text):
    """Pisahkan jawaban AI jadi (kode python, daftar aksi layar)."""
    code, ui = "", ""
    for lang, body in re.findall(r"```([A-Za-z]*)[ \t]*\n(.*?)```", text, re.S):
        lang = lang.lower()
        if lang == "ui":
            ui += body + "\n"
        elif lang in ("python", "py", "") and not code:
            code = body.strip()
    return code, parse_ui(ui)


def ask_ai(request, models=None):
    ctx = blender("context", timeout=10)
    parts = ["STATE BLENDER SEKARANG:\n" + (ctx.get("message") if ctx.get("ok") else "(tidak tersedia)")]
    image = None
    try:
        shot_path = stable_screenshot("jpg")
        image = base64.b64encode(shot_path.read_bytes()).decode()
        shot_path.unlink()
        parts.append("(Terlampir screenshot layar Blender saat ini, 1600x900 piksel.)")
    except Exception as exc:
        log(f"screenshot buat AI gagal: {type(exc).__name__}")
    if state["last_req"]:
        parts.append(
            f"PERMINTAAN SEBELUMNYA: {state['last_req']}\n"
            f"KODE SEBELUMNYA:\n{state['last_code']}\n"
            f"HASIL/ERROR SEBELUMNYA: {state['last_result'] or '(belum dijalankan)'}"
        )
    parts.append(f"USER REQUEST: {request}")
    return extract_blocks(gemini_generate("\n\n".join(parts), image, models))


def clean_code(s):
    """Rapikan kode dari Telegram: buang ``` / `...`, dan balikin kutip pintar HP jadi kutip biasa."""
    s = s.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else ""
        s = s.rstrip()
        if s.endswith("```"):
            s = s[:-3]
    elif len(s) > 1 and s.startswith("`") and s.endswith("`"):
        s = s[1:-1]
    for bad, good in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'")):
        s = s.replace(bad, good)
    return s.strip()


def list_snippets():
    if not SNIPPET_DIR.is_dir():
        return []
    return sorted(p.stem for p in SNIPPET_DIR.glob("*.py") if SNIPPET_NAME_RE.match(p.stem))


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9._-]", "_", Path(name or "").name)[:80] or "upload"


def download_file(file_id, dest):
    """Unduh file kiriman user lewat Bot API (maks ~20 MB)."""
    info = tg("getFile", {"file_id": file_id})
    if not info.get("ok"):
        raise RuntimeError("Telegram menolak getFile")
    req = urllib.request.Request(f"{API_BASE}/file/bot{TOKEN}/{info['result']['file_path']}")
    total = 0
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > TG_FILE_LIMIT + 1024 * 1024:
                raise RuntimeError("File kegedean")
            out.write(chunk)


def _extract_zip(zpath, dest, budget):
    """Ekstrak satu zip dengan aman (anti zip-slip, symlink, zip bomb). budget = [sisa byte], dipakai bersama."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zpath) as z:
        infos = z.infolist()
        if len(infos) > ZIP_MAX_FILES:
            raise RuntimeError("Zip isinya kebanyakan file.")
        for info in infos:
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            if "__MACOSX" in parts or Path(info.filename).name.startswith("."):
                continue  # sampah bawaan macOS / file tersembunyi, nggak perlu diekstrak
            target = (root / info.filename).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                continue  # coba keluar folder (zip-slip), lewati
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue  # symlink
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    budget[0] -= len(chunk)
                    if budget[0] < 0:
                        raise RuntimeError("Isi zip kegedean.")
                    out.write(chunk)
    return root


def _models_in(root):
    models = [
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in MODEL_EXTS and "__MACOSX" not in p.parts and not p.name.startswith(".")
    ]
    models.sort(key=lambda p: (MODEL_EXTS.index(p.suffix.lower()), len(p.relative_to(root).parts), str(p)))
    return models


def unpack_zip(zpath, dest):
    """Ekstrak zip (termasuk zip di dalam zip, mis. download Sketchfab: source/model.zip).
    Return daftar file model, terbaik duluan. Total isi semua lapisan dibatasi ZIP_MAX_BYTES."""
    budget = [ZIP_MAX_BYTES]
    root = _extract_zip(zpath, dest, budget)
    models = _models_in(root)
    seen = set()
    for _ in range(2):  # maksimal 2 lapis zip bersarang
        if models:
            break
        nested = [p for p in sorted(root.rglob("*.zip")) if p not in seen and "__MACOSX" not in p.parts][:5]
        if not nested:
            break
        for p in nested:
            seen.add(p)
            try:
                _extract_zip(p, p.with_name(p.stem + "_isi"), budget)
            except zipfile.BadZipFile:
                continue
        models = _models_in(root)
    return models


def check_public_url(url):
    """Tolak link non-https dan link yang menunjuk ke alamat internal (layanan lokal, metadata cloud)."""
    u = urlparse(url)
    host = u.hostname
    if not host or u.scheme not in ("https", "http"):
        raise RuntimeError("Link nggak valid.")
    if URL_ALLOW_PRIVATE:
        return
    if u.scheme != "https":
        raise RuntimeError("Link harus https.")
    try:
        infos = socket.getaddrinfo(host, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise RuntimeError("Alamat link nggak ketemu.")
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise RuntimeError("Link ke alamat internal nggak diizinkan.")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Setiap pindah alamat (redirect) dicek lagi, jadi nggak bisa dibelokkan ke alamat internal."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _safe_open(url, timeout=60):
    check_public_url(url)
    opener = urllib.request.build_opener(_SafeRedirect)
    return opener.open(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"}), timeout=timeout)


def is_mediafire(url):
    host = urlparse(url).hostname or ""
    return host == "mediafire.com" or host.endswith(".mediafire.com")


class _DownloadButtonParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.attrs = None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if self.attrs is None and d.get("id") == "downloadButton":
            self.attrs = d


def mediafire_link_from_html(page):
    """Cari link download asli di halaman file MediaFire.

    Bentuk halaman: href langsung di #downloadButton (lama), atau base64 di atribut
    data-scrambled-url (baru). Cadangan terakhir: cari URL download*.mediafire.com di teks halaman.
    Hanya link di domain mediafire.com yang diterima.
    """
    parser = _DownloadButtonParser()
    parser.feed(page)
    cands = []
    if parser.attrs:
        scrambled = (parser.attrs.get("data-scrambled-url") or "").strip()
        if scrambled:
            try:
                cands.append(base64.b64decode(scrambled + "=" * (-len(scrambled) % 4)).decode("utf-8", "replace"))
            except Exception:
                pass
        cands.append(parser.attrs.get("href") or "")
    m = re.search(r"https?://download[0-9a-z-]*\.mediafire\.com/[^\s\"'<>]+", page)
    if m:
        cands.append(m.group(0))
    for c in cands:
        c = html_lib.unescape(c.strip())
        if c.startswith(("http://", "https://")) and is_mediafire(c):
            return "https://" + c.split("://", 1)[1]
    raise RuntimeError("Nggak nemu link download di halaman MediaFire (file dihapus, pakai password, atau MediaFire ganti tampilan).")


def mediafire_direct(url):
    """Ubah link halaman MediaFire (mediafire.com/file/...) jadi link download langsung."""
    if (urlparse(url).hostname or "").startswith("download"):
        return url  # sudah link download langsung
    if "/folder/" in url:
        raise RuntimeError("Link folder MediaFire nggak didukung, kirim link file-nya.")
    with _safe_open(url) as resp:
        page = resp.read(3_000_000).decode("utf-8", "replace")
    return mediafire_link_from_html(page)


def normalize_link(url):
    """Google Drive / Dropbox: ubah link bagikan jadi link download langsung."""
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:export=\w+&)?id=)([\w-]+)", url)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    u = urlparse(url)
    if u.hostname and (u.hostname == "dropbox.com" or u.hostname.endswith(".dropbox.com")):
        q = [(k, v) for k, v in parse_qsl(u.query) if k != "dl"] + [("dl", "1")]
        return u._replace(query=urlencode(q)).geturl()
    return url


def filename_from_headers(headers, url):
    cd = headers.get("Content-Disposition") or ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I)
    if m:
        return unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename="?([^";]+)"?', cd, re.I)
    if m:
        return m.group(1).strip()
    return unquote(Path(urlparse(url).path).name)


def download_url(url, dest_dir):
    """Unduh model dari link (MediaFire, Drive, Dropbox, atau link langsung). Return path file."""
    url = normalize_link(url)
    if is_mediafire(url):
        url = mediafire_direct(url)
    with _safe_open(url) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        name = safe_name(filename_from_headers(resp.headers, resp.geturl()))
        if ctype.startswith("text/html"):
            raise RuntimeError("Itu halaman web, bukan file langsung (mungkin perlu login atau link-nya salah).")
        ext = Path(name).suffix.lower()
        if ext != ".zip" and ext not in MODEL_EXTS:
            raise RuntimeError(f"Format '{ext or name}' nggak didukung. Bisa: " + " ".join(MODEL_EXTS) + " atau .zip")
        target = dest_dir / name
        total = 0
        with open(target, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > URL_MAX_BYTES:
                    raise RuntimeError("File lebih dari 500 MB.")
                out.write(chunk)
    return target


def import_downloaded(chat, target, dest_dir):
    """File sudah ada di disk: kalau zip diekstrak aman dulu, lalu import sesuai ekstensi."""
    if target.suffix.lower() == ".zip":
        try:
            models = unpack_zip(target, dest_dir / "isi")
        except (RuntimeError, zipfile.BadZipFile) as exc:
            send(chat, f"❌ Zip bermasalah: {exc}")
            return
        if not models:
            send(chat, "Di dalam zip nggak ada file model yang didukung (" + " ".join(MODEL_EXTS) + ").")
            return
        root = (dest_dir / "isi").resolve()
        send(chat, f"📦 Zip: {len(models)} file model, dipakai {models[0].relative_to(root)}")
        target = models[0]
    import_into_blender(chat, target)


def handle_link(chat, url):
    dest_dir = UPLOAD_DIR / f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    send(chat, "⬇️ Mengunduh dari link...")
    try:
        target = download_url(url, dest_dir)
    except (RuntimeError, urllib.error.URLError, OSError, ValueError) as exc:
        send(chat, f"❌ Gagal unduh: {exc}")
        return
    send(chat, f"✅ Terunduh: {target.name} ({target.stat().st_size / 1048576:.1f} MB)")
    import_downloaded(chat, target, dest_dir)


def import_into_blender(chat, path):
    return bl(chat, "import_model", shot_delay=2.5, timeout=180, path=str(path))


def handle_document(chat, doc):
    """User kirim file: pilih importer Blender berdasarkan ekstensi (.obj -> OBJ, .fbx -> FBX, ...)."""
    name = safe_name(doc.get("file_name"))
    ext = Path(name).suffix.lower()
    if ext != ".zip" and ext not in MODEL_EXTS:
        send(chat, f"Format '{ext or name}' belum didukung.\nBisa: " + " ".join(MODEL_EXTS) + " atau .zip berisi model.")
        return
    if (doc.get("file_size") or 0) > TG_FILE_LIMIT:
        send(chat, "File lebih dari 20 MB, nggak bisa diterima bot Telegram. Taruh file-nya di repo lalu pakai /import <path/di/repo>.")
        return
    dest_dir = UPLOAD_DIR / f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / name
    send(chat, f"⬇️ Mengunduh {name}...")
    try:
        download_file(doc["file_id"], target)
    except urllib.error.HTTPError as exc:
        send(chat, "❌ Gagal unduh (file terlalu besar atau Telegram menolak)." if exc.code == 400 else f"❌ Gagal unduh: HTTP {exc.code}")
        return
    except Exception as exc:
        send(chat, f"❌ Gagal unduh: {exc}")
        return
    import_downloaded(chat, target, dest_dir)


def resolve_model(arg):
    """Path relatif repo -> path absolut file model yang didukung, atau None."""
    p = (REPO_ROOT / arg).resolve()
    try:
        p.relative_to(REPO_ROOT)
    except ValueError:
        return None
    if p.suffix.lower() not in MODEL_EXTS + [".zip"] or not p.is_file():
        return None
    return p


def resolve_blend(arg):
    """Path relatif repo -> path absolut, harus .blend dan ada di dalam repo."""
    p = (REPO_ROOT / arg).resolve()
    try:
        p.relative_to(REPO_ROOT)
    except ValueError:
        return None
    if p.suffix.lower() != ".blend" or not p.is_file():
        return None
    return p


# ----------------------------------------------------------------- Handlers

def handle(chat, text):
    parts = text.strip().split()
    if not parts or not parts[0].startswith("/"):
        send(chat, "Kirim kode perintah, contoh /ss atau /help")
        return
    cmd = parts[0][1:].split("@")[0].lower()
    args = parts[1:]
    bits = text.strip().split(None, 1)  # sisanya apa adanya (newline dipertahankan) buat /py
    raw_rest = bits[1] if len(bits) > 1 else ""

    if cmd in ("start", "help"):
        send(chat, HELP)
    elif cmd == "ping":
        res = blender("ping", timeout=8)
        send(chat, "pong ✅ Blender OK" if res.get("ok") else "pong, tapi Blender nggak jawab ❌")
    elif cmd == "ss":
        shot(chat, delay=0.3)
    elif cmd == "ssf":
        shot(chat, full=True, delay=0.3)
    elif cmd == "remote":
        if args and args[0].lower() == "log":
            send(chat, remote_log_text())
        else:
            send(chat, remote_text())
    elif cmd == "key":
        combo = args[0] if args else ""
        if not re.fullmatch(r"[A-Za-z0-9_+]{1,40}", combo):
            send(chat, "Pakai: /key <tombol>\nContoh: /key Escape, /key Return, /key ctrl+z")
        else:
            try:
                xdo("key", combo)
            except subprocess.CalledProcessError as exc:
                send(chat, "❌ " + (exc.stderr or b"").decode(errors="replace").strip()[-300:])
                return
            except Exception as exc:
                send(chat, f"❌ {type(exc).__name__}")
                return
            shot(chat, delay=0.8)
    elif cmd == "click":
        try:
            x, y = int(args[0]), int(args[1])
            assert 0 <= x < 1600 and 0 <= y < 900
        except (IndexError, ValueError, AssertionError):
            send(chat, "Pakai: /click <x> <y> (layar 1600x900)\nContoh: /click 800 450")
            return
        try:
            xdo("mousemove", str(x), str(y), "click", "1")
        except Exception as exc:
            send(chat, f"❌ {type(exc).__name__}")
            return
        shot(chat, delay=0.8)
    elif cmd == "ws":
        bl(chat, "workspace", shot_delay=1.2, name=" ".join(args))
    elif cmd == "tab":
        bl(chat, "tab", shot_delay=0.8, name=" ".join(args))
    elif cmd == "render":
        state["rendering"] = True  # set sebelum mulai, supaya render cepat nggak balapan dengan watcher
        res = bl(chat, "render", shot_delay=3.0)
        if not res.get("ok"):
            state["rendering"] = False
    elif cmd == "result":
        if RENDER_PNG.exists():
            send_file(chat, RENDER_PNG, "document", "Hasil render terakhir")
        else:
            send(chat, "Belum ada hasil render. Jalankan /render dulu.")
    elif cmd == "engine":
        bl(chat, "engine", shot_delay=0.8, name=args[0] if args else "")
    elif cmd == "samples":
        bl(chat, "samples", shot_delay=0.8, n=args[0] if args else None)
    elif cmd == "res":
        if len(args) < 2:
            send(chat, "Pakai: /res <lebar> <tinggi> [persen]")
        else:
            bl(chat, "res", shot_delay=0.8, x=args[0], y=args[1], pct=args[2] if len(args) > 2 else None)
    elif cmd == "frame":
        bl(chat, "frame", shot_delay=0.8, n=args[0] if args else None)
    elif cmd == "open":
        path = resolve_blend(" ".join(args)) if args else None
        if path is None:
            send(chat, "Pakai: /open <path/relatif/file.blend> (harus ada di repo)")
        else:
            bl(chat, "open", shot_delay=2.5, timeout=60, path=str(path))
    elif cmd == "py":
        if not ALLOW_PY:
            send(chat, "/py dimatikan (ALLOW_PY=0).")
            return
        code = clean_code(raw_rest)
        if not code:
            send(chat, "Pakai: /py <kode python>\nContoh: /py print(bpy.app.version_string)")
        else:
            bl(chat, "exec", shot_delay=1.0, timeout=60, code=code)
    elif cmd in ("ai", "aipro"):
        if not ALLOW_PY:
            send(chat, "/ai dimatikan (ALLOW_PY=0).")
            return
        if not GEMINI_KEY:
            send(chat, "GEMINI_API_KEY belum diset. Bikin key gratis di aistudio.google.com/apikey, "
                       "simpan sebagai secret GEMINI_API_KEY di repo, lalu jalankan ulang workflow.")
            return
        request = raw_rest.strip()
        if not request:
            send(chat, "Pakai: /ai <apa yang mau dilakukan>\nContoh: /ai buka tab render")
            return
        send(chat, "🤖 Lagi mikir (sambil liat layar)..." + (" [mode pro]" if cmd == "aipro" else ""))
        try:
            code, ui = ask_ai(request, PRO_MODELS if cmd == "aipro" else None)
        except RuntimeError as exc:
            send(chat, f"❌ AI gagal: {exc}")
            return
        if not code and not ui:
            send(chat, "AI nggak ngasih kode atau aksi yang bisa dipakai. Coba kalimat lain, atau /aipro.")
            return
        bad = DANGEROUS_RE.search(code)
        if bad:
            send(chat, f"⛔ Kode dari AI ditolak karena mengandung '{bad.group(0).strip()}'. "
                       "Coba bahasa permintaan lain, atau kirim kode sendiri lewat /py.")
            return
        shown = ("Kode dari AI:\n\n" + code) if code else "AI nggak bikin kode Python."
        if ui:
            shown += "\n\nAksi layar (tombol/klik):\n" + fmt_ui(ui)
        state.update(
            pending={"code": code, "ui": ui}, pending_t=time.time(), last_req=request,
            last_code=code + ("\n# aksi layar:\n" + fmt_ui(ui) if ui else ""), last_result="",
        )
        send(chat, shown + "\n\nKetik /ok buat jalanin, /batal buat buang.")
    elif cmd == "ok":
        job = state.get("pending")
        if not job or time.time() - state["pending_t"] > 600:
            state["pending"] = None
            send(chat, "Nggak ada kode yang lagi nunggu. Pakai /ai dulu.")
            return
        state["pending"] = None
        results = []
        if job["code"]:
            res = bl(chat, "exec", shot_delay=None, timeout=120, code=job["code"])
            results.append(str(res.get("message") or res.get("error") or ""))
        if job["ui"]:
            try:
                run_ui(job["ui"])
                results.append("aksi layar dijalankan")
            except Exception as exc:
                send(chat, f"❌ Aksi layar gagal: {type(exc).__name__}")
                results.append("aksi layar gagal")
        state["last_result"] = " | ".join(results)[:500]
        shot(chat, delay=1.2)
    elif cmd == "batal":
        state["pending"] = None
        send(chat, "Kode dibuang.")
    elif cmd == "run":
        if not ALLOW_PY:
            send(chat, "/run dimatikan (ALLOW_PY=0).")
            return
        name = args[0] if args else ""
        names = list_snippets()
        if not name:
            send(chat, "Snippet: " + (", ".join(names) or "(belum ada)") + "\nPakai: /run <nama>")
        elif not SNIPPET_NAME_RE.match(name) or name not in names:
            send(chat, f"Snippet '{name}' nggak ada. Pilihan: " + (", ".join(names) or "(belum ada)"))
        else:
            code = (SNIPPET_DIR / f"{name}.py").read_text()
            bl(chat, "exec", shot_delay=1.2, timeout=120, code=code)
    elif cmd == "snippets":
        send(chat, "Snippet: " + (", ".join(list_snippets()) or "(belum ada)"))
    elif cmd == "import":
        if args and args[0].lower().startswith(("http://", "https://")):
            handle_link(chat, args[0])
            return
        path = resolve_model(" ".join(args)) if args else None
        if path is None:
            send(chat, "Pakai: /import <link MediaFire/Drive/Dropbox> atau /import <path/model/di/repo>\nFormat: " + " ".join(MODEL_EXTS) + " atau .zip (khusus link)")
        elif path.suffix.lower() == ".zip":
            dest_dir = UPLOAD_DIR / f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
            dest_dir.mkdir(parents=True, exist_ok=True)
            import_downloaded(chat, path, dest_dir)  # zip di repo dibaca langsung, isinya diekstrak ke folder sementara
        else:
            import_into_blender(chat, path)
    elif cmd == "info":
        bl(chat, "info")
    elif cmd == "log":
        n = int(args[0]) if args and args[0].isdigit() else 40
        send(chat, tail(BLENDER_LOG, min(n, 120)))
    elif cmd == "stop":
        send(chat, "👋 Mematikan Blender dan bot.")
        blender("quit", timeout=5)
        stop.set()
    else:
        send(chat, "Kode nggak dikenal. Ketik /help")


# -------------------------------------------------------------- Background

def watch_render():
    """Kirim hasil render otomatis begitu selesai."""
    while not stop.is_set():
        if RENDER_DONE.exists() and OWNER:
            try:
                info = json.loads(RENDER_DONE.read_text())
                RENDER_DONE.unlink()
            except (json.JSONDecodeError, OSError):
                time.sleep(0.5)
                continue
            state["rendering"] = False
            state["last"] = time.time()
            if info.get("ok") and RENDER_PNG.exists():
                send_file(OWNER, RENDER_PNG, "photo", f"✅ Render selesai (frame {info.get('frame', '?')}). /result untuk file penuh.")
            elif info.get("cancelled"):
                send(OWNER, "Render dibatalkan.")
            else:
                send(OWNER, "❌ Render gagal. Coba /log")
        time.sleep(2)


def wait_ready(timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        if READY_FILE.exists():
            return True
        time.sleep(1)
    return False


def drain_backlog():
    """Buang pesan lama supaya perintah sesi sebelumnya nggak kejalan lagi."""
    try:
        res = tg("getUpdates", {"offset": -1, "timeout": 0})
        items = res.get("result", [])
        return items[-1]["update_id"] + 1 if items else 0
    except Exception as exc:
        log(f"drain gagal: {type(exc).__name__}")
        return 0


def main():
    if not TOKEN:
        print("TELEGRAM_BOT_TOKEN belum diset", file=sys.stderr)
        return 2

    offset = drain_backlog()

    if OWNER:
        if not wait_ready():
            send(OWNER, "❌ Blender gagal start. Log terakhir:\n" + tail(BLENDER_LOG, 40))
            return 1
        time.sleep(float(os.environ.get("SPLASH_WAIT", "6")))  # tunggu splash muncul
        dismiss_splash()
        try:
            tg("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in BOT_COMMANDS]})
        except Exception as exc:
            log(f"setMyCommands gagal: {type(exc).__name__}")
        send(OWNER, f"✅ Blender siap. Auto-stop kalau idle {IDLE_MIN:g} menit.\nKetik /help untuk daftar kode.")
        threading.Thread(target=watch_render, daemon=True).start()
        threading.Thread(target=announce_remote, daemon=True).start()
    else:
        log("setup mode: TELEGRAM_CHAT_ID kosong")

    last_poll_err = 0
    while not stop.is_set():
        if OWNER and remote_active():
            state["last"] = time.time()  # lagi diremote lewat RustDesk = bukan idle
        idle = time.time() - state["last"]
        if OWNER and not state["rendering"] and idle > IDLE_MIN * 60:
            send(OWNER, f"💤 Idle {IDLE_MIN:g} menit, mematikan Blender dan bot. Jalankan workflow lagi untuk nyalakan.")
            blender("quit", timeout=5)
            break
        if not OWNER and idle > 15 * 60:
            break

        try:
            upd = tg("getUpdates", {"offset": offset, "timeout": 25, "allowed_updates": ["message"]}, timeout=40)
        except urllib.error.HTTPError as exc:
            if exc.code == 409:
                log("409: ada bot lain yang polling dengan token yang sama")
            else:
                log(f"getUpdates HTTP {exc.code}")
            time.sleep(5)
            continue
        except Exception as exc:
            if time.time() - last_poll_err > 60:
                log(f"getUpdates gagal: {type(exc).__name__}")
                last_poll_err = time.time()
            time.sleep(3)
            continue

        for u in upd.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            text = msg.get("text")
            doc = msg.get("document")
            if not text and not doc:
                continue
            chat = msg["chat"]["id"]
            uid = str(msg.get("from", {}).get("id", ""))

            if not OWNER:
                send(chat, f"Setup mode.\nID Telegram kamu: {uid}\nSimpan sebagai secret TELEGRAM_CHAT_ID di repo, lalu jalankan ulang workflow.")
                stop.set()
                break
            if uid != OWNER:
                log("pesan dari user lain diabaikan")
                continue

            state["last"] = time.time()
            try:
                if doc:
                    handle_document(chat, doc)
                else:
                    handle(chat, text)
            except Exception as exc:
                send(chat, f"Error: {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
