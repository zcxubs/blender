# Blender 4.0 di GitHub Actions + Kontrol via Telegram

Blender 4.0.2 jalan lengkap dengan GUI di layar virtual (Xvfb) di dalam GitHub Actions.
Dari Telegram kamu bisa minta screenshot layar Blender, ganti tab, dan jalanin render
pakai kode perintah khusus.

```
Telegram  <->  bot/telegram_bot.py  <->  (file antrian)  <->  blender_scripts/remote_control.py (di dalam Blender)
                      |
                      +-- screenshot layar Xvfb (ImageMagick)
```

## Setup (sekali saja)

1. Buat bot di Telegram lewat **@BotFather** (`/newbot`), simpan tokennya.
2. Di repo: **Settings -> Secrets and variables -> Actions -> New repository secret**
   - `TELEGRAM_BOT_TOKEN` = token dari BotFather
   - `TELEGRAM_CHAT_ID` = ID Telegram kamu (lihat langkah 3 kalau belum tahu)
3. Belum tahu ID kamu? Isi `TELEGRAM_CHAT_ID` dengan angka sembarang dulu, atau biarkan kosong,
   lalu jalankan workflow. Kalau kosong, bot masuk *setup mode*: kirim pesan apa saja ke bot,
   dia balas ID kamu lalu berhenti. Simpan ID itu ke secret `TELEGRAM_CHAT_ID`.

## Cara menyalakan

**Actions -> Blender 4.0 + Telegram Bot -> Run workflow** (bisa juga dari app GitHub di HP).

- `idle_minutes`: bot mati sendiri kalau nggak ada perintah selama N menit (hemat kuota menit Actions).
- `blend_file`: path file `.blend` di repo yang langsung dibuka (kosong = scene default).

Begitu Blender siap, bot kirim pesan "Blender siap" ke Telegram kamu.

## Kode perintah

| Kode | Fungsi |
|---|---|
| `/ss` | Screenshot layar Blender |
| `/ssf` | Screenshot kualitas penuh (file) |
| `/ws` | Daftar workspace (tab atas) |
| `/ws rendering` | Pindah ke workspace Rendering (juga: layout, modeling, shading, compositing, dst.) |
| `/tab` | Daftar tab Properties |
| `/tab render` | Buka tab Render di panel Properties (juga: output, view_layer, scene, world, object, ...) |
| `/render` | Mulai render frame sekarang; hasil dikirim otomatis saat selesai |
| `/result` | Kirim hasil render terakhir (file penuh) |
| `/engine cycles` | Ganti engine: `cycles`, `eevee`, `workbench` (Cycles dipaksa CPU) |
| `/samples 32` | Atur samples |
| `/res 960 540 100` | Atur resolusi (lebar, tinggi, persen opsional) |
| `/frame 10` | Pindah ke frame 10 |
| `/open scenes/a.blend` | Buka file `.blend` dari repo |
| `/info` | Info scene |
| `/log 40` | 40 baris terakhir log Blender |
| `/ping` | Cek bot dan Blender |
| `/stop` | Matikan Blender dan bot |

Perintah yang mengubah tampilan otomatis membalas dengan screenshot.

## Keamanan

- Hanya user dengan ID di `TELEGRAM_CHAT_ID` yang dilayani; pesan dari orang lain diabaikan.
- Perintah berupa **whitelist** di `remote_control.py`; tidak ada eksekusi kode Python bebas dari Telegram.
- Token Telegram tidak diteruskan ke proses Blender.
- `/open` cuma menerima file `.blend` di dalam repo.

## Batasan yang perlu diketahui

- **Nggak ada GPU**: render pakai CPU, dan viewport pakai software OpenGL (llvmpipe). UI bakal agak lambat dan render berat bakal lama.
- **Kuota**: repo private di akun Free dapat sekitar 2.000 menit/bulan. Bot yang nyala terus makan menit terus, makanya ada auto-stop idle. Satu job maksimal 6 jam.
- **Nyalain bot**: belum bisa dari Telegram, harus lewat tombol *Run workflow* (job-nya mati, jadi nggak ada yang dengerin Telegram). Nanti bisa ditambah webhook kecil kalau mau.
- **Hasil render hilang** saat job selesai kecuali kamu simpan/kirim; `/render` otomatis kirim hasil ke Telegram.

## Kalau gagal start

Bot kirim 40 baris terakhir log Blender ke Telegram. Log lengkap juga ada di artifact `logs` pada run Actions tersebut.
