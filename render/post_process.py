#!/usr/bin/env python3
"""Setelah render: rangkum hasil, bikin MP4 untuk animasi, kirim ke Telegram.

    post_process.py OUT_DIR [--label "teks"]

Env: BOT_TOKEN, CHAT_ID. Kode keluar 0 kalau ada hasil terkirim/tersimpan, 1 kalau render gagal.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notify  # noqa: E402

LIMIT = notify.MAX_FILE


def caption(info, label):
    parts = []
    if label:
        parts.append(label)
    parts.append("%s %dx%d (%s%%)" % (info.get("engine", "?"), info.get("width", 0), info.get("height", 0), info.get("percent", "?")))
    if info.get("samples"):
        parts.append("%s samples" % info["samples"])
    m, s = divmod(int(info.get("elapsed", 0)), 60)
    parts.append("render %dm%02ds" % (m, s))
    parts.append("Blender " + info.get("blender", "?"))
    return " | ".join(parts)


def make_video(out, fps):
    """Frame PNG -> MP4. Turunkan kualitas bertahap kalau melebihi batas Telegram."""
    target = out / "animation.mp4"
    for crf in (20, 26, 32):
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-pattern_type", "glob",
             "-i", str(out / "frame_*.png"), "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf), str(target)],
            check=True)
        if target.stat().st_size <= LIMIT:
            return target
    return target


def main(argv):
    out = Path(argv[0])
    label = argv[argv.index("--label") + 1] if "--label" in argv else ""
    info_path = out / "info.json"
    info = json.loads(info_path.read_text()) if info_path.exists() else {"ok": False, "error": "render tidak menghasilkan info"}
    if not info.get("ok"):
        notify.message("Render GAGAL: %s\nLog lengkap: tab Actions di GitHub." % info.get("error", "tidak diketahui"))
        return 1

    warn = info.get("warnings") or []
    if warn:
        notify.message("Peringatan (file mungkin hilang, hasil bisa polos/ungu):\n- " + "\n- ".join(warn[:10]))

    cap = caption(info, label)
    if info["mode"] == "animation":
        frames = sorted(out.glob("frame_*.png"))
        if not frames:
            notify.message("Render selesai tapi frame tidak ditemukan.")
            return 1
        video = make_video(out, info.get("fps", 24))
        code = notify.send_file(video, cap)
        if code == 3:
            notify.send_file(frames[0], cap + " | video >49MB, ini frame pertama; hasil lengkap ada di Artifacts run Actions")
            return 0
    else:
        shots = sorted(out.glob("still*.png"))
        if not shots:
            notify.message("Render selesai tapi gambar tidak ditemukan.")
            return 1
        code = notify.send_file(shots[0], cap)
        if code == 0:
            # Kirim juga versi file penuh (foto di Telegram dikompres).
            notify.send_document(shots[0], "File penuh (tanpa kompresi Telegram)")
    if code != 0:
        notify.message("Hasil sudah jadi tapi gagal dikirim ke Telegram (kode %d). Cek Artifacts di run Actions." % code)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
