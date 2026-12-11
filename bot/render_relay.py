#!/usr/bin/env python3
"""Bot Telegram yang jalan di GitHub Actions untuk Render Bridge (tanpa Termux).

Alur:
    Telegram --tombol--> bot ini --tulis--> release "bridge-req"
    add-on di Blender Mobox membaca release itu (koneksi keluar dari HP), menyimpan scene,
    upload ke Release render-<waktu>, lalu memicu render.yml. Progres dibaca bot dari release "bridge-res".

agent Termux (phone/agent.py) TIDAK diubah; modul ini hanya memakai ulang kelas Telegram/GitHub dan menu-nya.

Env:
    RELAY_BOT_TOKEN      token bot khusus relay (disarankan). Kosong -> pakai RENDER_BOT_TOKEN (matikan agent Termux dulu)
    RENDER_BOT_TOKEN     cadangan kalau RELAY_BOT_TOKEN kosong
    TELEGRAM_CHAT_ID     ID Telegram kamu; cuma user ini yang dilayani
    GITHUB_TOKEN         token workflow (Contents write + Actions read)
    GITHUB_REPOSITORY    owner/repo (otomatis di Actions)
    GITHUB_REF_NAME      branch (otomatis di Actions; default main)
    IDLE_TIMEOUT_MIN     berhenti sendiri kalau nggak ada perintah N menit (default 30)
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "phone"))
import agent  # noqa: E402  (dipakai ulang: Telegram, GitHub, main_keyboard, describe)

REQ_TAG = "bridge-req"
RES_TAG = "bridge-res"
ONLINE_SECS = 120      # add-on dianggap terhubung kalau laporan terakhirnya lebih baru dari ini
STALL_SECS = 180       # pekerjaan dianggap macet kalau laporan berhenti selama ini
PICKUP_SECS = 90       # batas tunggu add-on mengambil permintaan
JOB_MAX_SECS = 45 * 60
POLL = float(os.environ.get("RELAY_POLL") or 4)


def log(*args):
    print(*args, flush=True)


def load_cfg():
    own = os.environ.get("RELAY_BOT_TOKEN", "").strip()
    token = own or os.environ.get("RENDER_BOT_TOKEN", "").strip()
    owner = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    problems = []
    if not token:
        problems.append("secret RELAY_BOT_TOKEN (atau RENDER_BOT_TOKEN) belum ada")
    if not re.fullmatch(r"-?\d+", owner):
        problems.append("secret TELEGRAM_CHAT_ID belum diisi dengan ID angka")
    if not gh_token or not repo:
        problems.append("GITHUB_TOKEN/GITHUB_REPOSITORY kosong")
    if problems:
        raise SystemExit("Relay nggak bisa mulai: " + "; ".join(problems))
    try:
        idle = min(max(float(os.environ.get("IDLE_TIMEOUT_MIN") or 30), 1.0), 330.0)
    except ValueError:
        idle = 30.0
    return {"BOT_TOKEN": token, "OWNER_ID": int(owner), "GH_TOKEN": gh_token, "REPO": repo,
            "BRANCH": os.environ.get("GITHUB_REF_NAME") or "main", "IDLE": idle, "SHARED_TOKEN": not own}


class Relay:
    def __init__(self, cfg, tg=None, gh=None):
        self.cfg = cfg
        self.tg = tg or agent.Telegram(cfg["BOT_TOKEN"])
        self.gh = gh or agent.GitHub(cfg["GH_TOKEN"], cfg["REPO"])
        self.settings = {"blender": "2.80", "engine": "keep"}
        self.busy = False
        self.stopping = False
        self.last_activity = time.time()
        self.etags = {}

    # ---- baca/tulis "kotak surat" di GitHub Release
    def fetch_release(self, tag):
        """Baca release lewat tag, hemat kuota API dengan ETag (304 nggak dihitung)."""
        url = "%s/repos/%s/releases/tags/%s" % (agent.GH_BASE, self.cfg["REPO"], tag)
        headers = dict(self.gh.h)
        cached = self.etags.get(tag)
        if cached and cached[0]:
            headers["If-None-Match"] = cached[0]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
                rel = json.loads(resp.read())
                self.etags[tag] = (resp.headers.get("ETag"), rel)
                return rel
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and cached:
                return cached[1]
            if exc.code == 404:
                return None
            raise

    def read_res(self):
        rel = self.fetch_release(RES_TAG)
        if not rel:
            return {}
        try:
            doc = json.loads(rel.get("body") or "")
            return doc if isinstance(doc, dict) else {}
        except ValueError:
            return {}

    def write_req(self, payload):
        rel = self.fetch_release(REQ_TAG)
        if rel is None:
            rel = self.gh.api("POST", "/releases", {"tag_name": REQ_TAG, "target_commitish": self.cfg["BRANCH"],
                                                    "name": REQ_TAG, "body": "{}", "prerelease": True})
        self.gh.api("PATCH", "/releases/%d" % rel["id"], {"body": json.dumps(payload, separators=(",", ":"))})
        self.etags.pop(REQ_TAG, None)

    def blender_summary(self):
        """Ringkasan scene dari add-on, atau None kalau add-on nggak melapor (Blender belum terbuka/mode cloud mati)."""
        try:
            doc = self.read_res()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log("baca status gagal:", exc)
            return None
        if not doc or time.time() - float(doc.get("ts") or 0) > ONLINE_SECS:
            return None
        return doc.get("summary") or {"file": "?"}

    # ---- tampilan
    def menu_text(self):
        st = self.blender_summary()
        if st is None:
            line = "Blender: belum terhubung (buka Blender di Mobox dan aktifkan add-on Render Bridge Cloud)"
        else:
            line = agent.describe(st)
        return ("Siap render (lewat bot GitHub).\n%s\n\nDraft = 50%% resolusi, 32 samples. Final = ikut setting file .blend.\n"
                "Render di GitHub memakai Blender %s." % (line, self.settings["blender"]))

    def keyboard(self):
        return agent.main_keyboard(self.settings)

    def status_text(self):
        run = self.gh.latest_run()
        if not run:
            return "Belum ada render."
        st = run["status"] + ((" / " + run["conclusion"]) if run.get("conclusion") else "")
        return "Render terakhir: %s\n%s" % (st, run.get("html_url", ""))

    # ---- pekerjaan render (jalan di thread sendiri supaya tombol lain tetap dilayani)
    def start_job(self, chat, mid, mode, preset, frames=""):
        if self.busy:
            self.tg.send(chat, "Masih ada render yang sedang diproses, tunggu sebentar.")
            return
        if self.blender_summary() is None:
            self.tg.edit(chat, mid, "Blender Mobox belum terhubung.\nBuka Blender di Mobox, lalu di Edit > Preferences > Add-ons > "
                                    "Render Bridge Cloud (GitHub): centang Aktifkan, isi token, dan tekan Tes koneksi.", self.keyboard())
            return
        self.busy = True
        threading.Thread(target=self._job, args=(chat, mid, mode, preset, frames), daemon=True).start()

    def _job(self, chat, mid, mode, preset, frames):
        rid = uuid.uuid4().hex
        t0 = time.time()
        shown = None

        def show(text, final=False):
            nonlocal shown
            if text != shown:
                shown = text
                self.tg.edit(chat, mid, text, self.keyboard() if final else None)

        try:
            show("Mengirim permintaan ke Blender Mobox...")
            self.write_req({"id": rid, "action": "render", "mode": mode, "preset": preset, "frames": frames,
                            "blender": self.settings["blender"], "engine": self.settings["engine"], "ts": time.time()})
            while time.time() - t0 < JOB_MAX_SECS:
                time.sleep(POLL)
                doc = self.read_res()
                if doc.get("req_id") != rid:
                    if time.time() - t0 > PICKUP_SECS:
                        show("Blender nggak merespons. Add-on Render Bridge Cloud aktif dan sudah Tes koneksi OK? Coba lagi setelah Tes koneksi OK.", True)
                        return
                    continue
                state = doc.get("state")
                note = "".join("\n! " + w for w in (doc.get("warnings") or [])[:8])
                if state == "error":
                    show("Gagal: %s" % (doc.get("error") or "?"), True)
                    return
                if state == "done":
                    show("3/3 Render dimulai di GitHub (%s, %s).\nHasil dikirim ke chat ini saat selesai.%s" % (mode, preset, note), True)
                    return
                if time.time() - float(doc.get("ts") or 0) > STALL_SECS:
                    show("Add-on berhenti melapor (Blender ditutup atau HP tidur?). Proses dihentikan.", True)
                    return
                if state == "saving":
                    show("1/3 Menyimpan file dari Blender (resource dibungkus)...")
                elif state in ("uploading", "dispatching"):
                    show("2/3 Upload ke GitHub (%.1f MB, %d%%)...%s" % ((doc.get("size") or 0) / 1048576.0, doc.get("progress") or 0, note))
            show("Waktu habis menunggu proses (%d menit)." % (JOB_MAX_SECS // 60), True)
        except urllib.error.HTTPError as exc:
            hint = " (cek izin GITHUB_TOKEN di workflow: contents write)" if exc.code in (401, 403, 404) else ""
            show("Gagal bicara ke GitHub: HTTP %d%s" % (exc.code, hint), True)
        except Exception as exc:
            show("Gagal: %s" % exc, True)
        finally:
            self.busy = False

    def convert(self, chat, url="", document=None):
        """Ubah model jadi .blend di GitHub (convert.yml). Hasil dikirim lewat bot yang sama dengan bot ini."""
        if not url and not document:
            self.tg.send(chat, agent.CONVERT_HELP)
            return
        notify = "render" if self.cfg["SHARED_TOKEN"] else "relay"   # token sama dengan agent Termux -> secret RENDER_BOT_TOKEN
        try:
            text = agent.start_conversion(self.tg, self.gh, self.cfg["BRANCH"], self.settings["blender"], notify, url, document)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            text = "Gagal memulai konversi: %s" % exc
        self.tg.send(chat, text)

    # ---- update Telegram
    def handle(self, upd):
        owner = self.cfg["OWNER_ID"]
        if "callback_query" in upd:
            q = upd["callback_query"]
            if q["from"]["id"] != owner:
                return
            self.last_activity = time.time()
            msg = q["message"]
            chat, mid, data = msg["chat"]["id"], msg["message_id"], q.get("data", "")
            self.tg.call("answerCallbackQuery", callback_query_id=q["id"])
            if data.startswith("go:"):
                _, mode, preset = data.split(":")
                self.start_job(chat, mid, mode, preset)
            elif data == "set:blender":
                self.settings["blender"] = "4.0.2" if self.settings["blender"] == "2.80" else "2.80"
                self.tg.edit(chat, mid, self.menu_text(), self.keyboard())
            elif data == "set:engine":
                order = ["keep", "cycles", "eevee"]
                self.settings["engine"] = order[(order.index(self.settings["engine"]) + 1) % 3]
                self.tg.edit(chat, mid, self.menu_text(), self.keyboard())
            elif data == "status":
                self.tg.edit(chat, mid, self.status_text(), self.keyboard())
            elif data == "menu":
                self.tg.edit(chat, mid, self.menu_text(), self.keyboard())
            return

        msg = upd.get("message")
        if not msg or msg.get("from", {}).get("id") != owner:
            return
        self.last_activity = time.time()
        chat = msg["chat"]["id"]
        if msg.get("document"):     # berkas model kiriman user -> konversi ke .blend
            self.convert(chat, document=msg["document"])
            return
        text = (msg.get("text") or "").strip()
        cmd, arg = (text.split(None, 1) + [""])[:2] if text else ("", "")
        cmd = cmd.split("@")[0].lower()
        parts = arg.split()
        preset = "final" if "final" in parts else "draft"
        if cmd == "/convert":
            self.convert(chat, url=arg.strip())
        elif agent.only_links(text):    # cukup kirim link saja (boleh beberapa: digabung jadi satu .blend)
            self.convert(chat, url=text)
        elif cmd in ("/start", "/menu", "/render"):
            self.tg.send(chat, self.menu_text(), self.keyboard())
        elif cmd == "/anim":     # /anim 1-24 final
            frames = next((p for p in parts if re.fullmatch(r"\d+(-\d+)?", p)), "")
            self.start_job(chat, self.tg.send(chat, "Memulai...")["message_id"], "animation", preset, frames)
        elif cmd == "/still":    # /still 12 final
            frames = next((p for p in parts if p.isdigit()), "")
            self.start_job(chat, self.tg.send(chat, "Memulai...")["message_id"], "still", preset, frames)
        elif cmd == "/stop":
            self.tg.send(chat, "Bot GitHub dimatikan. Nyalakan lagi lewat Actions > Render Bot > Run workflow.")
            self.stopping = True
        elif cmd == "/id":
            self.tg.send(chat, "ID kamu: %d" % msg["from"]["id"])
        else:
            self.tg.send(chat, "Ketik /menu untuk tombol render.\n/still 12 final, /anim 1-24 draft juga bisa. /stop untuk mematikan bot.\n"
                         "Kirim file model atau /convert <link> untuk diubah jadi .blend.")

    def loop(self):
        owner = self.cfg["OWNER_ID"]
        note = ""
        if self.cfg["SHARED_TOKEN"]:
            note = ("\n\nCatatan: bot ini memakai token yang sama dengan agent Termux. Kalau tombol nggak nanggapin, "
                    "matikan agent Termux dulu (pkill -f agent.py) atau buat bot baru dan simpan tokennya di secret RELAY_BOT_TOKEN.")
        self.tg.send(owner, "Bot GitHub aktif (mode cloud). Ketik /menu.\nBerhenti sendiri kalau nggak ada perintah %d menit.%s"
                     % (self.cfg["IDLE"], note))
        offset = 0
        while not self.stopping:
            if not self.busy and time.time() - self.last_activity > self.cfg["IDLE"] * 60:
                self.tg.send(owner, "Bot GitHub berhenti karena idle %d menit. Nyalakan lagi lewat Actions > Render Bot." % self.cfg["IDLE"])
                return
            try:
                updates = self.tg.call("getUpdates", offset=offset, timeout=25, allowed_updates=["message", "callback_query"])["result"]
            except (urllib.error.URLError, OSError, ValueError) as exc:
                log("getUpdates gagal:", exc)
                time.sleep(5)
                continue
            for upd in updates:
                offset = upd["update_id"] + 1
                try:
                    self.handle(upd)
                except Exception as exc:    # satu update rusak jangan mematikan bot
                    log("error:", exc)


def main():
    Relay(load_cfg()).loop()


if __name__ == "__main__":
    main()
