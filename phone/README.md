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

## Mode cloud: bot Telegram di GitHub, tanpa Termux (opsional)

Jalur Termux di atas **tetap ada dan nggak berubah** (file `render_bridge_addon.py` dan `agent.py` nggak disentuh).
Mode cloud adalah jalur kedua dengan **add-on terpisah: `render_bridge_cloud_addon.py`** ("Render Bridge Cloud (GitHub)").
Bot Telegram-nya jalan di GitHub Actions, dan add-on di Blender Mobox bertanya ke GitHub sendiri (hanya koneksi keluar dari HP),
lalu menyimpan scene, upload, dan memicu render.

```
Telegram <-> bot di GitHub Actions --tulis--> release "bridge-req" --dibaca add-on (tiap ~5 dtk)
Blender Mobox (add-on cloud): simpan scene -> upload ke Release -> picu render.yml; progres ditulis ke release "bridge-res"
```

### Setup
1. **Bot Telegram** (disarankan bot baru dari BotFather): simpan tokennya di secret repo `RELAY_BOT_TOKEN`.
   Kalau nggak mau bikin bot baru, bot ini memakai `RENDER_BOT_TOKEN` yang sama dengan agent Termux, tapi
   **agent Termux harus dimatikan dulu** (`pkill -f agent.py`) karena dua bot dengan token yang sama saling rebutan pesan.
2. **Pasang add-on cloud**: salin `phone/render_bridge_cloud_addon.py` ke HP, lalu di Blender Edit -> Preferences -> Add-ons -> Install
   dan centang **Render Bridge Cloud (GitHub)**. Boleh terpasang bersamaan dengan "Render Bridge (Termux)" (keduanya terpisah).
   Buka panelnya, lalu:
   - centang **Aktifkan (tanpa Termux)**
   - **Repo GitHub**: `zcxubs/blender`
   - **Token GitHub**: tempel token (izin Contents + Actions Read/Write). Kalau dikosongkan, add-on membaca `GH_TOKEN` dari
     `~/.render_agent.json` milik Termux (lewat drive `Z:\home`), jadi nggak perlu mengetik ulang.
   - tekan **Tes koneksi GitHub**. Harus muncul "Koneksi OK". Kalau error sertifikat HTTPS, itu batasan Wine/Mobox (lihat Batasan).
3. **Nyalakan bot**: GitHub -> Actions -> **Render Bot (Telegram di GitHub)** -> Run workflow. Telegram membalas "Bot GitHub aktif".

### Pemakaian
`/menu` sama seperti agent Termux (Still/Animasi draft/final, versi Blender, engine, Status, `/still 12 final`, `/anim 1-24 draft`).
Kalau Blender Mobox belum terbuka atau add-on cloud belum aktif, menu bilang "belum terhubung". `/stop` mematikan bot.

**Penting beda dengan jalur Termux:** di mode cloud upload dikerjakan **oleh Blender sendiri**, jadi Blender harus tetap terbuka
sampai pesan **3/3** muncul (1/3 menyimpan, 2/3 upload). Setelah 3/3, semuanya bebas ditutup.

### Batasan mode cloud
- Bot harus dinyalakan lewat *Run workflow* tiap sesi, mati sendiri kalau idle (default 30 menit) atau maksimal 6 jam, dan selama
  nyala makan menit Actions.
- Token GitHub disimpan di preferensi Blender di HP (atau dibaca dari file Termux). Pakai token yang hanya untuk repo ini.
- Blender 2.80 di Wine/Mobox belum tentu bisa HTTPS: toko sertifikat Wine kadang kosong. Add-on memakai bundel `certifi` kalau ada
  dan **tidak mematikan verifikasi sertifikat**. Kalau Tes koneksi gagal karena sertifikat, pakai jalur Termux.
- Jangan jalankan agent Termux dan bot GitHub bersamaan dengan token bot yang sama.

## Konversi model jadi .blend (glb, fbx, obj, zip, GTA .dff)

Kirim file model atau link ke bot (agent Termux atau bot cloud). GitHub Actions
(`convert.yml`) mengubahnya jadi satu `.blend` yang disimpan dengan Blender 2.80,
lalu dikirim balik lewat Telegram. Membuka `.blend` jauh lebih cepat daripada import
glb/fbx di Blender HP.

- **Kirim file**: lampirkan sebagai dokumen. Batas Telegram untuk bot: **20 MB**.
  Lebih besar: kirim sebagai link (`/convert <url>` atau tempel link saja).
- **Format**: glb, gltf, fbx, obj, dae, 3ds, ply, stl, x3d/wrl, abc, usd*, atau `.zip` berisi
  model + tekstur. Tidak didukung: `.rar`, `.7z`, zip berpassword.
- **GTA**: kirim `.zip` berisi `.dff` + `.txd`, atau `.dff` + gambar tekstur `.png`/`.jpg`/`.tga` tanpa `.txd` (diimpor lewat add-on DragonFF; nama gambar harus sama dengan nama tekstur di model, huruf besar/kecil bebas).
- **Link**: Dropbox dan Google Drive publik didukung; MediaFire cuma coba-coba;
  Sketchfab harus diunduh manual dulu. Link ke alamat internal ditolak.
- **Hasil**: dikirim ke Telegram; kalau lebih dari ~49 MB dibuat Release `convert-out-<run>`
  (3 terbaru disimpan).
- **Manual**: Actions -> "Konversi Model ke Blend" -> Run workflow (isi `url`, atau `tag`+`asset`).
  Pilihan versi Blender: `2.80` (default, sama dengan Mobox) atau `4.0.2`
  (file 4.0.2 tidak bisa dibuka di 2.80).
- Bot cloud (`render-bot.yml`) sekarang butuh izin `actions: write` (sudah diatur di workflow).
