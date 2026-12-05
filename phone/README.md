# Render dari HP: Blender di Mobox -> tombol Telegram -> render headless di GitHub

```
Blender (Mobox/Wine) --add-on--> folder bersama <--agent.py (Termux)--> Telegram (tombol)
                                                        |
                                    upload .blend ke GitHub Release + workflow_dispatch
                                                        v
                              GitHub Actions: blender -b (tanpa GUI) -> hasil dikirim ke Telegram
```

Setting render (Cycles/Eevee, samples, resolusi, frame) dibaca dari file .blend. Tombol "Draft" menimpa jadi
50% resolusi + 32 samples, "Final" memakai persis setting di file. Cycles dipaksa CPU di runner.

## Setup satu kali

### 1. Bot baru
BotFather -> `/newbot` -> simpan token (jangan pakai token bot GUI). Kirim pesan ke bot, lalu `/id` setelah agent jalan
untuk tahu ID kamu (atau pakai `TELEGRAM_CHAT_ID` yang sama dengan bot GUI).

### 2. Secret di GitHub (repo -> Settings -> Secrets -> Actions)
- `RENDER_BOT_TOKEN` = token bot baru
- `TELEGRAM_CHAT_ID` = ID Telegram kamu (sudah ada)

### 3. Token GitHub untuk HP
GitHub -> Settings -> Developer settings -> Fine-grained tokens -> repo `zcxubs/blender` saja,
permission **Contents: Read and write** dan **Actions: Read and write**. Token ini hanya disimpan di HP.

### 4. Termux (satu perintah)
```
pkg update -y && pkg install -y python curl
mkdir -p ~/app ~/bridge && cd ~/app
read -s -p "Token GitHub: " T; echo
curl -fsSL -H "Authorization: Bearer $T" -o agent.py https://raw.githubusercontent.com/zcxubs/blender/main/phone/agent.py
GH_TOKEN=$T python3 agent.py
```
Pertama kali, agent menanyakan satu per satu: token bot Telegram, lalu kamu kirim pesan apa saja ke bot dan ID Telegram
terdeteksi otomatis. Semua disimpan di `~/.render_agent.json`; selanjutnya cukup `cd ~/app && python3 agent.py`.
Atur baterai Termux dan Termux:X11 ke **Tidak dibatasi**, dan jalankan `termux-wake-lock` supaya Android nggak mematikannya.

### 5. Tes folder bersama (penting)
Di Blender (Mobox), ganti salah satu editor jadi Python Console (menu tipe editor), lalu ketik:
```
open(r"Z:\home\bridge\tes.txt","w").write("halo")
```
Lalu di Termux: `cat ~/bridge/tes.txt`. Kalau muncul "halo", lanjut. Kalau error, cek isi `os.listdir("Z:\\")` di console; Z: seharusnya berisi `home` dan `usr`.

### 6. Pasang add-on
Salin `phone/render_bridge_addon.py` ke HP, di Blender: Edit -> Preferences -> Add-ons -> Install -> pilih file ->
centang "Render Bridge (Termux)". Ulang kalau Blender ditutup (atau Save Preferences supaya aktif otomatis).

## Pemakaian
1. Edit di Blender seperti biasa (nggak perlu save).
2. Di Telegram: `/menu` -> tekan **Still (draft)** / **Still (final)** / **Animasi ...**.
   Perintah lain: `/still 12 final`, `/anim 1-24 draft`.
3. Agent minta add-on menyimpan salinan (resource dibungkus), upload ke GitHub, memicu workflow.
4. Hasil (gambar, atau MP4 untuk animasi) masuk ke chat. Tombol "Blender 2.80/4.0.2" dan "Engine" mengatur render di GitHub.

## Batasan
- Yang tidak bisa dibungkus: video/image sequence, cache simulasi, file link (library), add-on pihak ketiga.
  Agent memberi peringatan sebelum render.
- Telegram membatasi kiriman bot ~50 MB; video lebih besar dikirim sebagai frame pertama, lengkapnya di Artifacts run Actions (3 hari).
- Eevee di runner pakai OpenGL software (lambat); Cycles lebih disarankan.
- Menyimpan salinan ikut membungkus resource di scene yang sedang terbuka (file jadi lebih besar saat kamu save sendiri).
- Blender 2.80 Linux di runner belum terverifikasi dari sini; kalau gagal, pilih Blender 4.0.2 lewat tombol.
- Menit Actions: 2 vCPU, repo private ~2.000 menit/bulan, maksimal 6 jam per job.
