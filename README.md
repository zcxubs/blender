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
| `/key Escape` | Tekan tombol di layar Blender (`Escape`, `Return`, `ctrl+z`, ...); berguna buat nutup popup |
| `/click 800 450` | Klik di posisi layar (layar 1600x900) |
| `/ws` | Daftar workspace (tab atas) |
| `/ws rendering` | Pindah ke workspace Rendering (juga: layout, modeling, shading, compositing, dst.) |
| `/tab` | Daftar tab Properties |
| `/tab render` | Buka tab Render di panel Properties (juga: output, view_layer, scene, world, object, ...) |
| `/py <kode>` | Jalankan kode Python (bpy) langsung di Blender, output dibalas ke chat |
| `/run open_render_tab` | Jalankan snippet dari folder `snippets/` (tanpa nama = daftar) |
| `/ai buka tab render` | Minta AI (Gemini) bikinin kodenya; bot tampilkan kode, lalu `/ok` jalanin atau `/batal` buang |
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

## Kirim kode Python dari Telegram

`/py` menjalankan kode apa adanya di Blender. Variabel yang sudah tersedia: `bpy`, `win` (window Blender), `screen`.
Kalau kodenya satu ekspresi, nilainya ikut dibalas. Bisa multi-baris, boleh dibungkus tanda ```.

```
/py print(bpy.app.version_string)
/py bpy.context.scene.render.engine
/py win.workspace = bpy.data.workspaces["Rendering"]
```

Buka tab Render (workspace Rendering + tab Render di Properties):

```
/py
win.workspace = bpy.data.workspaces["Rendering"]
[a for a in win.screen.areas if a.type == "PROPERTIES"][0].spaces.active.context = "RENDER"
```

Atau pakai snippet yang sudah disimpan di repo: `/run open_render_tab`. Tambah snippet baru dengan
menaruh file `.py` di folder `snippets/` (nama file = nama perintah `/run`). Lewat `/run` kodenya nggak
kena autocorrect kutip di HP, jadi lebih aman untuk kode panjang.

Operator yang butuh konteks UI dibungkus begini:

```python
with bpy.context.temp_override(window=win, screen=win.screen):
    bpy.ops.render.render("INVOKE_DEFAULT")
```

## Remote desktop lewat RustDesk

Selain lewat kode Telegram, Blender-nya bisa diremote langsung (klik, geser viewport, ketik) dari aplikasi RustDesk.

1. Pasang aplikasi **RustDesk** di HP/PC lu (rustdesk.com, ada Android, iOS, Windows, macOS, Linux).
2. **Run workflow** seperti biasa (input `rustdesk` dibiarkan `true`).
3. Beberapa saat setelah "Blender siap", bot mengirim pesan **RustDesk siap** berisi **ID** dan **Password** acak.
4. Di aplikasi RustDesk: masukkan ID, lalu password. Layar yang muncul adalah layar Blender yang sama dengan `/ss`.

- `/remote` mengirim ulang ID dan password. `/remote log` menampilkan log RustDesk (ID/password disensor) kalau gagal.
- Selama sesi remote tersambung, bot **nggak auto-stop**. Setelah selesai, tutup sesinya, atau kirim `/stop`
  biar menit Actions nggak terbuang.
- Password dibuat baru tiap run dan disensor di log Actions. Siapa pun yang tahu ID + password bisa mengontrol runner,
  jadi jangan bagikan pesan itu.
- Kalau RustDesk gagal nyala, Blender dan bot Telegram tetap jalan seperti biasa.
- Tanpa GPU, geser viewport tetap berat. Mode Solid sudah dipaksa supaya lebih ringan.
- Mau mematikan: Run workflow dengan input `rustdesk` = false. Versi RustDesk bisa diatur lewat `rustdesk_version`.

## Upload model dari Telegram

Kirim file model ke chat sebagai **file/dokumen** (di Telegram pilih Attach → File, bukan Gallery). Bot otomatis
pilih importer Blender sesuai ekstensinya, lalu zoom ke objek barunya dan kirim screenshot.

| Ekstensi | Importer |
|---|---|
| `.obj` | OBJ |
| `.fbx` | FBX |
| `.glb` `.gltf` | glTF |
| `.stl` `.ply` | STL / PLY |
| `.dae` `.abc` | Collada / Alembic |
| `.usd` `.usda` `.usdc` `.usdz` | USD |
| `.blend` | dibuka sebagai scene (menggantikan scene sekarang) |
| `.zip` | diekstrak, lalu model di dalamnya diimport (prioritas: fbx, obj, glb, ...) |

Batas dari Telegram: file maksimal **20 MB**. Untuk file lebih besar ada dua cara.

**Lewat link (disarankan, sampai 500 MB):** upload file ke MediaFire / Google Drive / Dropbox, lalu kirim ke bot:

```
/import https://www.mediafire.com/file/xxxxx/model.zip/file
```

- **MediaFire**: bot membuka halaman filenya, mencari link download asli, lalu mengunduhnya. Link folder nggak didukung.
- **Google Drive**: set akses "Siapa saja yang memiliki link", lalu tempel link bagikannya. File yang sangat besar kadang
  minta konfirmasi antivirus dan gagal diunduh otomatis.
- **Dropbox**: tempel link bagikan biasa (otomatis dijadikan link download).
- **Link langsung** (`https://.../model.fbx`) juga bisa.
- File boleh `.zip` berisi model dan tekstur, formatnya sama seperti upload biasa.
- Hanya `https`. Link yang menunjuk ke alamat internal (localhost, jaringan privat) ditolak.

**Lewat repo:** commit file ke repo (upload lewat web GitHub maksimal 25 MB per file), jalankan ulang workflow,
lalu `/import path/di/repo.fbx`. File `.zip` di repo juga bisa (`/import nama.zip`), termasuk zip di dalam zip
seperti download Sketchfab (`source/model.zip`); bot membuka sampai 2 lapis.
Kalau model di dalam zip punya tekstur, taruh satu zip supaya teksturnya ikut terbaca.
Pesan `Ukuran terbesar ~N unit` membantu kalau modelnya kegedean atau kekecilan (beda satuan antar software).

## Pasang HDRI dan script tweak lewat GitHub

**HDRI saat konversi:** kirim link model dan link HDRI (`.hdr` / `.exr`) sekaligus ke bot (spasi atau baris baru). Link yang isinya HDRI otomatis dipasang di World (gambarnya ikut terbungkus di .blend), sisanya diimpor sebagai model. Minimal satu link harus model.

**Script tweak:** upload file `.py` ke folder `tweaks/` di repo ini (Add file > Upload files > Commit). Workflow **Tweak Blend** jalan sendiri, memasang script itu ke .blend hasil konversi terakhir, lalu menyimpan .blend baru (`<nama>_tweak.blend`) di Release `tweak-out-<run>` (link ada di ringkasan run). Telegram tidak dipakai kecuali `notify` diubah.
Mau pilih script atau sumber .blend sendiri: Actions > Tweak Blend > Run workflow (`script`, `source`, `params` untuk menimpa nilai seperti `HDRI_STRENGTH=0.8;KAMERA_SUDUT=-40`).
Script yang sudah ada: `tweak_nissan_parkiran.py`, `tweak_nissan_garasi.py`, `tweak_alpine_garasi.py`, `tweak_scene.py`.

## Minta AI bikinin kode (`/ai`)

Tulis maunya dengan bahasa biasa, AI (Gemini, tier gratis) yang bikin kode bpy-nya:

```
/ai buka tab render
/ai ganti engine ke eevee dan resolusi 1280x720
/ai coba perbaiki          <- follow-up: AI tahu permintaan, kode, dan hasil/error sebelumnya
```

Bot mengirim kode yang dibuat AI ke chat. Baca dulu, lalu `/ok` untuk menjalankan atau `/batal` untuk membuang.
AI juga dikasih keadaan Blender sekarang (workspace, tab Properties, objek, engine), jadi jawabannya nyambung.
Kode yang mengandung `os`, `sys`, `subprocess`, `open(`, `eval`, dll. otomatis ditolak.

Setup: bikin API key gratis di <https://aistudio.google.com/apikey>, simpan sebagai secret repo
`GEMINI_API_KEY`, lalu jalankan ulang workflow. Model default `gemini-3.5-flash`, kalau gagal/kena batas
otomatis coba `gemini-2.5-flash` (bisa diubah lewat env `GEMINI_MODELS`). Tier gratis ada batas pemakaian
per menit/hari, dan menurut Google data tier gratis bisa dipakai untuk memperbaiki produk mereka, jadi
jangan kirim hal rahasia di `/ai`.

## Keamanan

- Hanya user dengan ID di `TELEGRAM_CHAT_ID` yang dilayani; pesan dari orang lain diabaikan.
- **`/py` dan `/run` menjalankan kode bebas di runner.** Artinya siapa pun yang bisa pakai akun Telegram kamu
  bisa menjalankan kode di sana. Jaga akun Telegram-mu, dan jangan taruh secret lain di repo ini.
  Kalau mau dimatikan, set env `ALLOW_PY=0` di langkah *Start Blender and bot* pada workflow.
- Token Telegram tidak diteruskan ke proses Blender, dan token GitHub tidak disimpan di `.git/config`
  (`persist-credentials: false`).
- `/open` cuma menerima file `.blend` di dalam repo.

## Batasan yang perlu diketahui

- **Nggak ada GPU**: render pakai CPU, dan viewport pakai software OpenGL (llvmpipe). UI bakal agak lambat dan render berat bakal lama.
- **Kuota**: repo private di akun Free dapat sekitar 2.000 menit/bulan. Bot yang nyala terus makan menit terus, makanya ada auto-stop idle. Satu job maksimal 6 jam.
- **Nyalain bot**: belum bisa dari Telegram, harus lewat tombol *Run workflow* (job-nya mati, jadi nggak ada yang dengerin Telegram). Nanti bisa ditambah webhook kecil kalau mau.
- **Hasil render hilang** saat job selesai kecuali kamu simpan/kirim; `/render` otomatis kirim hasil ke Telegram.

## Kalau gagal start

Bot kirim 40 baris terakhir log Blender ke Telegram. Log lengkap juga ada di artifact `logs` pada run Actions tersebut.
