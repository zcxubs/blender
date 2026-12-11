#!/usr/bin/env python3
"""Kirim pesan / gambar / video ke Telegram dari workflow (hanya stdlib).

Env: BOT_TOKEN, CHAT_ID  (TELEGRAM_API_BASE hanya untuk tes)

    notify.py message "teks"
    notify.py file path/ke/hasil.png "caption"      # foto/video/dokumen dipilih otomatis

Kode keluar: 0 sukses, 2 env/pemakaian salah, 3 file terlalu besar untuk Telegram, 4 API gagal.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

MAX_FILE = 49 * 1024 * 1024    # batas kirim file oleh bot Telegram ~50 MB
MAX_PHOTO = 9 * 1024 * 1024    # batas foto 10 MB


def _cfg():
    token = os.environ.get("BOT_TOKEN", "").strip()
    chat = os.environ.get("CHAT_ID", "").strip()
    if not token or not chat:
        raise SystemExit(2)
    base = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
    return "%s/bot%s" % (base, token), chat


def _open(req, timeout, quiet=False):
    """urlopen + tampilkan alasan penolakan Telegram (tanpa token) supaya log Actions jelas."""
    try:
        return urllib.request.urlopen(req, timeout=timeout).read()
    except urllib.error.HTTPError as exc:
        if not quiet:
            try:
                desc = json.loads(exc.read().decode("utf-8", "replace")).get("description", "")
            except Exception:
                desc = ""
            print("Telegram menolak: HTTP %d %s" % (exc.code, desc), file=sys.stderr)
        raise


def message(text):
    api, chat = _cfg()
    for i in range(0, max(len(text), 1), 3900):
        data = json.dumps({"chat_id": chat, "text": text[i:i + 3900]}).encode()
        req = urllib.request.Request(api + "/sendMessage", data=data, headers={"Content-Type": "application/json"})
        _open(req, 30)


def _upload(method, field, path, caption, extra=None):
    api, chat = _cfg()
    path = Path(path)
    boundary = "----nt" + uuid.uuid4().hex

    def part(name, value):
        return ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, name, value)).encode()

    body = part("chat_id", chat)
    if caption:
        body += part("caption", caption[:1000])
    for k, v in (extra or {}).items():
        body += part(k, v)
    body += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n'
             'Content-Type: application/octet-stream\r\n\r\n' % (boundary, field, path.name)).encode()
    body += path.read_bytes() + b"\r\n" + ("--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(
        "%s/%s" % (api, method), data=body,
        headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
    )
    _open(req, 300, quiet=(method == "sendPhoto"))


def send_file(path, caption=""):
    """Foto/video/dokumen sesuai ekstensi dan ukuran. Return 0, 3 (terlalu besar), atau 4 (API gagal)."""
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_FILE:
        return 3
    ext = path.suffix.lower()
    try:
        if ext in (".png", ".jpg", ".jpeg") and size <= MAX_PHOTO:
            try:
                _upload("sendPhoto", "photo", path, caption)
                return 0
            except urllib.error.HTTPError as exc:
                if exc.code != 400:   # 400 = dimensi foto melebihi batas Telegram -> kirim sebagai dokumen
                    raise
        if ext == ".mp4":
            _upload("sendVideo", "video", path, caption, {"supports_streaming": "true"})
        else:
            _upload("sendDocument", "document", path, caption)
        return 0
    except (urllib.error.URLError, OSError):
        return 4


def send_document(path, caption=""):
    """Selalu kirim sebagai dokumen (tanpa kompresi). Return 0, 3, atau 4."""
    path = Path(path)
    if path.stat().st_size > MAX_FILE:
        return 3
    try:
        _upload("sendDocument", "document", path, caption)
        return 0
    except (urllib.error.URLError, OSError):
        return 4


def main(argv):
    if len(argv) >= 2 and argv[0] == "message":
        message(argv[1])
        return 0
    if len(argv) >= 2 and argv[0] == "file":
        return send_file(argv[1], argv[2] if len(argv) > 2 else "")
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
