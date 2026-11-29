#!/usr/bin/env bash
# Nyalakan RustDesk di layar virtual (DISPLAY, default :99) supaya Blender bisa diremote dari aplikasi RustDesk.
# Hasilnya ditulis ke $RUSTDESK_INFO (default /tmp/rustdesk_info.json):
#   {"ok": true, "id": "123456789", "password": "xxxx"}  atau  {"ok": false, "error": "..."}
# Script ini TIDAK pernah bikin workflow gagal; kalau RustDesk bermasalah, Blender + bot Telegram tetap jalan.
set -uo pipefail

OUT="${RUSTDESK_INFO:-/tmp/rustdesk_info.json}"
LOG="${RUSTDESK_LOG:-/tmp/rustdesk.log}"
export DISPLAY="${DISPLAY:-:99}"

fail() {
  python3 - "$OUT" "$1" <<'PY'
import json, sys
json.dump({"ok": False, "error": sys.argv[2]}, open(sys.argv[1], "w"))
PY
  echo "[rustdesk] GAGAL: $1"
  exit 0
}

command -v rustdesk >/dev/null 2>&1 || fail "RustDesk belum terpasang (langkah install gagal?)"

# Password acak. Di-mask dulu supaya nggak pernah muncul di log Actions.
PW="$(head -c 256 /dev/urandom | tr -dc 'A-HJ-NP-Za-km-z2-9' | head -c 14)"
echo "::add-mask::$PW"

# Service bawaan paket jalan sebagai root tanpa sesi login, jadi nggak bisa melihat Xvfb.
# Matikan, lalu jalankan server sebagai user biasa langsung di DISPLAY kita.
sudo systemctl stop rustdesk >/dev/null 2>&1 || true
sudo systemctl disable rustdesk >/dev/null 2>&1 || true
sudo pkill -x rustdesk >/dev/null 2>&1 || true
sleep 1

nohup rustdesk --server >"$LOG" 2>&1 &

# Tunggu server siap, lalu ambil ID lewat IPC (butuh sudo, kalau nggak malah membuka GUI).
ID=""
for _ in $(seq 1 "${RUSTDESK_WAIT:-40}"); do
  sleep 1
  ID="$(sudo -n rustdesk --get-id 2>/dev/null | grep -Eo '[0-9]{6,12}' | tail -n 1 || true)"
  [ -n "$ID" ] && break
done
if [ -z "$ID" ]; then
  # Cadangan: baca langsung dari file konfigurasi user.
  ID="$(grep -Eo "^id = '?[0-9]+" "$HOME/.config/rustdesk/RustDesk.toml" 2>/dev/null | grep -Eo '[0-9]+' | head -n 1 || true)"
fi
[ -n "$ID" ] || fail "ID RustDesk nggak ketemu. Kirim /remote log ke bot buat lihat lognya."
echo "::add-mask::$ID"

sudo -n rustdesk --password "$PW" >>"$LOG" 2>&1 || fail "Gagal set password RustDesk. Kirim /remote log ke bot."

python3 - "$OUT" "$ID" "$PW" <<'PY'
import json, sys
json.dump({"ok": True, "id": sys.argv[2], "password": sys.argv[3]}, open(sys.argv[1], "w"))
PY
echo "[rustdesk] siap (ID dan password dikirim ke Telegram, bukan ditulis di log)"
