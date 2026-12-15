# tweak_alpine_garasi.py - khusus file Alpine A480 (Le Mans hypercar) + modern_garage + HDRI studio
# (Blender 2.80 sampai 4.x/5.x). Cara pakai: tab Scripting > Text > Open > Run Script,
# atau upload ke folder tweaks/ di GitHub (workflow Tweak Blend yang menjalankannya).
# Aman dijalankan berulang (hasil sama). Mau batal: File > Revert, selama belum Save.
#
# Yang dilakukan:
#  1. Mobil diperkecil dari ukuran aslinya yang kegedean (sekitar 27x) jadi MOBIL_PANJANG meter,
#     diletakkan di tengah lantai garasi dengan ban napak, hidung menghadap ARAH_DEPAN
#  2. Material mobil: livery/karbon jadi cat dengan pernis, bodi hitam jadi karbon, kaca bening,
#     ban dan jok tidak mengkilap logam
#  3. HDRI yang sudah terpasang di World dipakai: cahayanya dicari lalu diputar supaya jatuh bagus ke mobil.
#     Dengan HDRI_TEMBUS = True, dinding dan atap garasi tidak menghalangi cahaya dan pantulan HDRI
#     (kamera tetap melihat garasi), jadi cat mobil memantulkan softbox studio
#  4. Kamera diarahkan ke mobil dan otomatis dijaga supaya tidak menembus tembok,
#     Cycles + denoise, Cube dan Light bawaan disembunyikan saat render
import bpy
import math
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

# ===== PENGATURAN (ubah angka di sini, lalu Run lagi) =====
MOBIL_KOLEKSI = "alpine"            # sebagian nama collection mobil
GARASI_KOLEKSI = "modern_garage"    # sebagian nama collection garasi
PINDAHKAN_MOBIL = True              # False = jangan skala/pindahkan mobil
MOBIL_PANJANG = 4.7                 # meter. Model aslinya kegedean (sekitar 126 m). None = jangan diskalakan
MOBIL_DEPAN_AWAL = "-Y"             # arah hidung mobil di file asli: "+X", "-X", "+Y", "-Y" (hanya dibaca sekali)
ARAH_DEPAN = 90                     # derajat tujuan: 0 = hidung ke +X, 90 = +Y, 180 = -X, 270 = -Y
TEMPAT_MANUAL = None                # None = tengah lantai; atau (x, y) misal (0.0, -8.0)

LIVERY_METALLIC = 0.2               # cat livery dan karbon: 0 = cat biasa, 1 = logam penuh
LIVERY_ROUGHNESS = 0.30
LIVERY_CLEARCOAT = 1.0              # lapisan pernis
KARBON_ROUGHNESS = 0.38             # bagian hitam (karbon)
KACA_GELAP = 0.7                    # makin kecil makin gelap (0.7 = bening kehijauan tipis)

HDRI_PATH = ""                      # kosong = pakai HDRI yang sudah terpasang di World
HDRI_ROTASI_Z = "auto"              # "auto" = cari cahaya terang di HDRI dan putar otomatis; atau derajat (0, 90, 180, 270)
HDRI_STRENGTH = None                # None = otomatis: kecerahan HDRI diratakan ke HDRI_TERANG (jadi tidak tergantung HDRI apa yang dipakai). Angka = paksa manual
HDRI_TERANG = 0.12                  # target terang cahaya HDRI (kalau HDRI_STRENGTH None). Terlalu terang? turunkan; kurang terang? naikkan
HDRI_TEMBUS = True                  # True = tembok garasi tidak menghalangi cahaya/pantulan HDRI. False = garasi tertutup, hanya lampu garasi
LAMPU_GARASI = 1.0                  # kekuatan lampu panjang di langit-langit garasi (1.0 = bawaan model)
MATAHARI_SUDUT = 50                 # cahaya terkuat HDRI dari arah kamera (derajat). 0 = di belakang kamera, 90 = dari samping
MATAHARI_INTENSITAS = 0.3           # (langit procedural, hanya kalau tidak ada HDRI)
MATAHARI_ELEVASI = 35
MATAHARI_ARAH = 200
EXPOSURE = None                     # misal 0.3; None = jangan diubah
FILMIC = True                       # warna sinematik (kalau ada di versi Blender-mu)
KONTRAS = 0.6                       # 0 = datar, 1 = kontras kuat (kurva S, supaya hitam tidak pucat)

LANTAI_GELAP = True                 # lantai beton poles gelap dan mengkilap (mobil terpantul, kontras naik)
LANTAI_WARNA = 0.05                 # makin kecil makin hitam
LANTAI_ROUGHNESS = 0.12             # makin kecil makin mengkilap
DINDING_WARNA = 0.45                # putih bawaan garasi terlalu terang dan datar; 1.0 = tidak diubah

KAMERA_FSTOP = 4.0                  # blur latar (depth of field), fokus otomatis ke mobil. Makin kecil makin blur. None = mati
EFEK_GLOW = 0.5                     # cahaya menyebar di highlight (0 = mati, 1 = kuat)
EFEK_LENSA = 0.4                    # distorsi dan pinggiran warna (chromatic aberration) tipis ala lensa asli (0 = mati)
EFEK_VIGNET = 0.3                   # pinggiran foto lebih gelap (0 = mati)

STUDIO_LAMPU = True                 # tambah softbox studio (pantulan panjang di bodi mobil)
STUDIO_KUAT = 1.0                   # pengali kekuatan softbox

KAMERA_ATUR = True
KAMERA_JARAK = 7.5                  # meter dari mobil (otomatis dipendekkan kalau ada tembok)
KAMERA_SUDUT = -40                  # derajat dari hidung mobil (0 = depan lurus, 90 = samping)
KAMERA_TINGGI = 0.75                # meter di atas lantai
KAMERA_LENSA = 50                   # mm
RENDER_CYCLES = True
SAMPLES = 128                       # None = jangan diubah

LAPORAN = []


def log(s):
    LAPORAN.append(s)
    print(s)


def objs_koleksi(sub, tipe=None):
    hasil = []
    for o in bpy.context.scene.objects:
        if tipe and o.type != tipe:
            continue
        if any(sub.lower() in c.name.lower() for c in o.users_collection):
            hasil.append(o)
    return hasil


def principled(mat):
    if not mat or not mat.use_nodes or not mat.node_tree:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    return None


def set_in(b, names, value):
    for nm in names:
        s = b.inputs.get(nm)
        if s is not None:
            if not s.is_linked:
                s.default_value = value
            return True
    return False


def has(name, keys):
    n = name.lower()
    return any(k in n for k in keys)


# ---------- 1. mobil ke lantai garasi ----------
def bangun_bvh(garasi):
    dg = bpy.context.evaluated_depsgraph_get()
    hasil = []
    for o in garasi:
        hasil.append((o, BVHTree.FromObject(o, dg), o.matrix_world.inverted()))
    return hasil


def tinggi_di(bvhs, x, y, z0):
    terbaik = None
    for o, t, inv in bvhs:
        org = inv @ Vector((x, y, z0))
        d = (inv.to_3x3() @ Vector((0, 0, -1))).normalized()
        h = t.ray_cast(org, d)
        if h[0] is not None:
            z = (o.matrix_world @ h[0]).z
            if terbaik is None or z > terbaik:
                terbaik = z
    return terbaik


def bbox_dunia(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return (Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))))


def z_bawah_ban(mobil):
    """Titik terendah ban (objek bernama tie/tire/tyre/wheel); kalau tidak ada, titik terendah mobil."""
    zs = []
    for o in mobil:
        if o.type == "MESH" and any(k in o.name.lower() for k in ("tie", "tire", "tyre", "wheel")):
            mw = o.matrix_world
            zs.append(min((mw @ v.co).z for v in o.data.vertices))
    if zs:
        return min(zs)
    return bbox_dunia([o for o in mobil if o.type == "MESH"])[0].z


ARAH_AWAL = {"+X": 0.0, "+Y": 90.0, "-X": 180.0, "-Y": 270.0}


def pindahkan_mobil():
    mobil = objs_koleksi(MOBIL_KOLEKSI)
    garasi = objs_koleksi(GARASI_KOLEKSI, "MESH")
    if not mobil or not garasi:
        log("MOBIL: collection mobil/garasi tidak ketemu (cek MOBIL_KOLEKSI / GARASI_KOLEKSI)")
        return None
    meshm = [o for o in mobil if o.type == "MESH"]
    akar = [o for o in mobil if o.parent is None or o.parent not in mobil]
    bvhs = bangun_bvh(garasi)
    gmin, gmax = bbox_dunia(garasi)
    # lantai: tembakkan sinar ke bawah dari 1 m di atas dasar garasi (di dalam ruangan, bukan dari atas atap)
    z0 = gmin.z + 1.0
    LANGKAH = 0.5
    hits = []
    x = gmin.x + LANGKAH
    while x < gmax.x:
        y = gmin.y + LANGKAH
        while y < gmax.y:
            h = tinggi_di(bvhs, x, y, z0)
            if h is not None and h < z0:
                hits.append((x, y, h))
            y += LANGKAH
        x += LANGKAH
    if not hits:
        log("MOBIL: lantai garasi tidak ketemu")
        return None
    hs = sorted(h[2] for h in hits)
    lantai = hs[int(len(hs) * 0.3)]
    rata = [h for h in hits if abs(h[2] - lantai) < 0.15]
    if TEMPAT_MANUAL:
        tx, ty = TEMPAT_MANUAL
    else:
        tx = (min(h[0] for h in rata) + max(h[0] for h in rata)) / 2
        ty = (min(h[1] for h in rata) + max(h[1] for h in rata)) / 2
    z_tanah = tinggi_di(bvhs, tx, ty, z0) or lantai

    # skala (1.0 kalau sudah sesuai, jadi aman diulang)
    mn, mx = bbox_dunia(meshm)
    pusat = (mn + mx) / 2
    k = 1.0
    if MOBIL_PANJANG:
        k = MOBIL_PANJANG / max(mx.x - mn.x, mx.y - mn.y)
        if abs(k - 1.0) < 0.02:
            k = 1.0
    # arah hidung sekarang (diingat di objek akar supaya run kedua tidak salah)
    ref = akar[0]
    if "tw_depan" in ref:
        sudut_skrg = math.radians(ref["tw_depan"])
    else:
        sudut_skrg = math.radians(ARAH_AWAL.get(MOBIL_DEPAN_AWAL.upper(), 270.0))
    sudut_mau = math.radians(ARAH_DEPAN)
    d = Vector((math.cos(sudut_mau), math.sin(sudut_mau), 0))
    rot = Matrix.Rotation(sudut_mau - sudut_skrg, 4, "Z")
    skl = Matrix.Scale(k, 4)
    pos = Matrix.Translation(Vector((tx, ty, 0))) @ rot @ skl @ Matrix.Translation(-Vector((pusat.x, pusat.y, 0)))
    for o in akar:
        o.matrix_world = pos @ o.matrix_world
    bpy.context.view_layer.update()
    dz = z_tanah - z_bawah_ban(mobil)
    for o in akar:
        o.matrix_world = Matrix.Translation(Vector((0, 0, dz))) @ o.matrix_world
        o["tw_depan"] = float(ARAH_DEPAN)
    bpy.context.view_layer.update()
    mn, mx = bbox_dunia(meshm)
    log("MOBIL: skala x%.4f, panjang %.2f m, lebar %.2f m, tinggi %.2f m" % (k, max(mx.x - mn.x, mx.y - mn.y), min(mx.x - mn.x, mx.y - mn.y), mx.z - mn.z))
    log("MOBIL: di x=%.2f y=%.2f, lantai z=%.2f, hidung ke %d derajat" % (tx, ty, z_tanah, ARAH_DEPAN))
    return {"c": Vector((tx, ty, z_tanah)), "d": d, "lantai": z_tanah, "bvhs": bvhs}


# ---------- 2. material ----------
def tweak_material():
    mobil = objs_koleksi(MOBIL_KOLEKSI)
    mat_mobil = set(s.material.name for o in mobil if o.type == "MESH" for s in o.material_slots if s.material)
    mat_ban = set(s.material.name for o in mobil if o.type == "MESH" and any(k in o.name.lower() for k in ("tie", "tire", "tyre"))
                  for s in o.material_slots if s.material)
    for mat in bpy.data.materials:
        b = principled(mat)
        if b is None or mat.name not in mat_mobil:
            continue
        n = mat.name.lower()
        bc = b.inputs["Base Color"]
        bertekstur = bc.is_linked
        gelap = (not bertekstur) and max(bc.default_value[:3]) < 0.05
        logam = b.inputs["Metallic"].default_value if not b.inputs["Metallic"].is_linked else 1.0
        tipe = mat.get("tw_tipe")           # diingat supaya run kedua tidak salah mengenali material yang sudah diubah
        if tipe is None:
            if n.startswith("window") or n.startswith("glass"):
                tipe = "KACA"
            elif mat.name in mat_ban:
                tipe = "BAN"
            elif n.startswith("seat"):
                tipe = "JOK"
            elif bertekstur and logam > 0.9 and not n.startswith("luosi"):
                tipe = "LIVERY"
            elif gelap and logam > 0.7:
                tipe = "KARBON"
            else:
                continue
            mat["tw_tipe"] = tipe
        if tipe == "KACA":
            if not bc.is_linked and "tw_kaca" not in mat:
                v = bc.default_value
                bc.default_value = (min(1.0, max(v[0], KACA_GELAP)), min(1.0, max(v[1], KACA_GELAP)), min(1.0, max(v[2], KACA_GELAP)), 1.0)
                mat["tw_kaca"] = 1
            set_in(b, ["Transmission", "Transmission Weight"], 1.0)
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.0)
            set_in(b, ["IOR"], 1.45)
            set_in(b, ["Alpha"], 1.0)
            mat.blend_method = "OPAQUE"
        elif tipe == "BAN":
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.85)
        elif tipe == "JOK":
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.8)
        elif tipe == "LIVERY":
            set_in(b, ["Metallic"], LIVERY_METALLIC)
            set_in(b, ["Roughness"], LIVERY_ROUGHNESS)
            set_in(b, ["Clearcoat", "Coat Weight"], LIVERY_CLEARCOAT)
            set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.03)
        elif tipe == "KARBON":
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], KARBON_ROUGHNESS)
            set_in(b, ["Clearcoat", "Coat Weight"], 1.0)
            set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.08)
        log("%-7s: %s" % (tipe, mat.name))
    # lampu panjang garasi
    for mat in bpy.data.materials:
        if mat.use_nodes and mat.name.startswith("Basic_White_Light"):
            for nd in mat.node_tree.nodes:
                if nd.type == "EMISSION":
                    if "tw_asli" not in mat:
                        mat["tw_asli"] = nd.inputs["Strength"].default_value
                    nd.inputs["Strength"].default_value = mat["tw_asli"] * LAMPU_GARASI
            log("LAMPU GARASI: x%.2f" % LAMPU_GARASI)


def atur_dinding():
    """Dinding/atap garasi: tidak menghalangi cahaya dan pantulan HDRI (kamera tetap melihatnya)."""
    n = 0
    for o in objs_koleksi(GARASI_KOLEKSI, "MESH"):
        for attr in ("visible_shadow", "visible_glossy"):
            if hasattr(o, attr):
                setattr(o, attr, not HDRI_TEMBUS)
        cv = getattr(o, "cycles_visibility", None)
        if cv is not None:
            cv.shadow = not HDRI_TEMBUS
            cv.glossy = not HDRI_TEMBUS
        n += 1
    log("GARASI : %d objek, HDRI %s dinding" % (n, "menembus" if HDRI_TEMBUS else "TIDAK menembus"))


# ---------- 3. dunia ----------
def cari_matahari(img):
    """Arah matahari di gambar HDRI: (azimuth, elevasi) dalam radian, atau None kalau gagal."""
    try:
        import numpy
        W, H = img.size
        if W < 16 or H < 8:
            return None
        px = img.pixels
        terbaik, by, bx = -1.0, 0, 0
        for y in range(0, H, 2):
            baris = numpy.array(px[y * W * 4:(y + 1) * W * 4], dtype="float32").reshape(W, 4)
            lum = baris[:, 0] * 0.2126 + baris[:, 1] * 0.7152 + baris[:, 2] * 0.0722
            m = float(lum.max())
            if m > terbaik:
                terbaik, by, bx = m, y, int(lum.argmax())
        if terbaik <= 0:
            return None
        sx = sy = sz = 0.0
        for y in range(max(0, by - 24), min(H, by + 25)):
            baris = numpy.array(px[y * W * 4:(y + 1) * W * 4], dtype="float32").reshape(W, 4)
            lum = baris[:, 0] * 0.2126 + baris[:, 1] * 0.7152 + baris[:, 2] * 0.0722
            for dx in range(-24, 25):
                x = (bx + dx) % W
                l = float(lum[x])
                if l >= terbaik * 0.5:
                    az = -((x + 0.5) / W - 0.5) * 2 * math.pi
                    el = ((y + 0.5) / H - 0.5) * math.pi
                    ce = math.cos(el)
                    sx += l * ce * math.cos(az)
                    sy += l * ce * math.sin(az)
                    sz += l * math.sin(el)
        n = math.sqrt(sx * sx + sy * sy + sz * sz)
        if n == 0:
            return None
        return math.atan2(sy, sx), math.asin(sz / n)
    except Exception as e:
        log("HDRI: gagal cari matahari (%s)" % e)
        return None


def hdri_rata(img):
    """Rata-rata terang HDRI (nilai ekstrem dipotong di 10 supaya lampu kecil tidak mendominasi). None kalau gagal."""
    try:
        import numpy
        W, H = img.size
        px = img.pixels
        total, n = 0.0, 0
        for y in range(2, H, 8):
            baris = numpy.array(px[y * W * 4:(y + 1) * W * 4], dtype="float32").reshape(W, 4)[::4]
            lum = baris[:, 0] * 0.2126 + baris[:, 1] * 0.7152 + baris[:, 2] * 0.0722
            w = math.cos(((y + 0.5) / H - 0.5) * math.pi)       # baris dekat kutub lebih sempit
            total += float(numpy.minimum(lum, 10.0).sum()) * w
            n += len(lum) * w
        return total / n if n else None
    except Exception as e:
        log("HDRI: gagal hitung rata-rata terang (%s)" % e)
        return None


def terhalang(bvhs, asal, arah):
    for o, t, inv in bvhs:
        h = t.ray_cast(inv @ asal, (inv.to_3x3() @ arah).normalized())
        if h[0] is not None:
            return True
    return False


def pilih_rotasi(az_img, el_img, info):
    """Rotasi Z (radian) untuk node Mapping supaya matahari jatuh di arah yang bagus."""
    cam = bpy.context.scene.camera
    pusat = info["c"] + Vector((0, 0, 1.0))
    a_cam = math.atan2(cam.location.y - pusat.y, cam.location.x - pusat.x)
    ideal = [a_cam + math.radians(MATAHARI_SUDUT), a_cam - math.radians(MATAHARI_SUDUT)]
    terbaik = None
    for k in range(72):
        A = math.radians(k * 5)
        arah = Vector((math.cos(el_img) * math.cos(A), math.cos(el_img) * math.sin(A), math.sin(el_img)))
        selisih = min(abs(math.remainder(A - i, 2 * math.pi)) for i in ideal)
        blok = (not HDRI_TEMBUS) and terhalang(info["bvhs"], pusat, arah)
        skor = selisih + (100.0 if blok else 0.0)
        if terbaik is None or skor < terbaik[0]:
            terbaik = (skor, A, blok)
    log("HDRI  : matahari di HDRI azimuth %d elevasi %d derajat; diputar supaya jatuh di %d derajat%s" % (
        math.degrees(az_img) % 360, math.degrees(el_img), math.degrees(terbaik[1]),
        " (SEMUA arah terhalang, pakai yang terbaik)" if terbaik[2] else ", tidak terhalang"))
    return az_img - terbaik[1]


def tweak_dunia(info):
    import os
    sc = bpy.context.scene
    w = sc.world or bpy.data.worlds.new("World")
    sc.world = w
    w.use_nodes = True
    nt = w.node_tree
    for n in [x for x in nt.nodes if x.name == "TW_Sky"]:
        nt.nodes.remove(n)
    bg = next((x for x in nt.nodes if x.type == "BACKGROUND"), None) or nt.nodes.new("ShaderNodeBackground")
    out = next((x for x in nt.nodes if x.type == "OUTPUT_WORLD"), None) or nt.nodes.new("ShaderNodeOutputWorld")
    if not out.inputs["Surface"].is_linked:
        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    env = None
    asal = ""
    if HDRI_PATH and os.path.exists(HDRI_PATH):
        img = bpy.data.images.load(HDRI_PATH, check_existing=True)
        env = nt.nodes.get("TW_Env") or nt.nodes.new("ShaderNodeTexEnvironment")
        env.name = "TW_Env"
        env.image = img
        env.location = (bg.location.x - 520, bg.location.y)
        asal = "file " + os.path.basename(HDRI_PATH)
    else:
        if HDRI_PATH:
            log("DUNIA : file HDRI tidak ketemu (%s)" % HDRI_PATH)
        ada = [n for n in nt.nodes if n.type == "TEX_ENVIRONMENT" and n.image]
        if ada:
            env = ada[0]
            asal = "HDRI yang sudah terpasang (%s)" % env.image.name
    if env is not None:
        # pastikan nyambung ke Background
        target = None
        for l in env.outputs["Color"].links:
            if l.to_node.type == "BACKGROUND":
                target = l.to_node
        if target is None:
            nt.links.new(env.outputs["Color"], bg.inputs["Color"])
            target = bg
        # mapping buat rotasi
        vec = env.inputs["Vector"]
        mp = vec.links[0].from_node if vec.is_linked and vec.links[0].from_node.type == "MAPPING" else None
        if mp is None:
            mp = nt.nodes.get("TW_Map") or nt.nodes.new("ShaderNodeMapping")
            mp.name = "TW_Map"
            mp.location = (env.location.x - 220, env.location.y)
            tc = nt.nodes.get("TW_TC") or nt.nodes.new("ShaderNodeTexCoord")
            tc.name = "TW_TC"
            tc.location = (mp.location.x - 220, mp.location.y)
            nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
            nt.links.new(mp.outputs["Vector"], vec)
        if HDRI_ROTASI_Z == "auto":
            rot_z = None
            if info is not None and sc.camera is not None:
                matahari = cari_matahari(env.image)
                if matahari:
                    rot_z = pilih_rotasi(matahari[0], matahari[1], info)
            if rot_z is None:
                rot_z = 0.0
                log("HDRI  : matahari tidak terdeteksi / mobil tidak dipindah, rotasi 0 (isi HDRI_ROTASI_Z manual)")
        else:
            rot_z = math.radians(HDRI_ROTASI_Z)
        rot = (0.0, 0.0, rot_z)
        if mp.inputs.get("Rotation") is not None:
            mp.inputs["Rotation"].default_value = rot
        else:
            mp.rotation = rot
        if HDRI_STRENGTH is None:
            rata = hdri_rata(env.image)
            if rata and rata > 0:
                kuat = round(max(0.02, min(3.0, HDRI_TERANG / rata)), 3)
                log("HDRI  : rata-rata terang %.3f, strength diatur ke %s (target %s)" % (rata, kuat, HDRI_TERANG))
            else:
                kuat = 0.1
        else:
            kuat = HDRI_STRENGTH
        target.inputs["Strength"].default_value = kuat
        log("DUNIA : %s, rotasi Z %d derajat, strength %s" % (asal, math.degrees(rot_z) % 360, kuat))
    else:
        sky = nt.nodes.new("ShaderNodeTexSky")
        sky.name = "TW_Sky"
        sky.location = (bg.location.x - 300, bg.location.y)
        for tipe in ("NISHITA", "MULTIPLE_SCATTERING", "HOSEK_WILKIE", "PREETHAM"):
            try:
                sky.sky_type = tipe
                break
            except Exception:
                continue
        el = math.radians(MATAHARI_ELEVASI)
        az = math.radians(MATAHARI_ARAH)
        if hasattr(sky, "sun_elevation"):
            sky.sun_elevation = el
            sky.sun_rotation = az
        if hasattr(sky, "sun_intensity"):
            sky.sun_intensity = MATAHARI_INTENSITAS
        if hasattr(sky, "sun_direction"):
            sky.sun_direction = Vector((math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), math.sin(el)))
        nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
        kuat = 0.4 if HDRI_STRENGTH is None else HDRI_STRENGTH
        bg.inputs["Strength"].default_value = kuat
        log("DUNIA : tidak ada HDRI, pakai langit procedural (%s), strength %s" % (sky.sky_type, kuat))
    if EXPOSURE is not None:
        sc.view_settings.exposure = EXPOSURE


# ---------- 4. kamera + render ----------
def tweak_kamera(info):
    sc = bpy.context.scene
    cam = sc.camera
    if KAMERA_ATUR and cam is not None and info is not None:
        a = math.radians(KAMERA_SUDUT)
        d = info["d"]
        s = Vector((-d.y, d.x, 0))
        arah = d * math.cos(a) + s * math.sin(a)
        lantai = info["lantai"]
        asal = Vector((info["c"].x, info["c"].y, lantai + KAMERA_TINGGI))
        jarak = KAMERA_JARAK
        for o, t, inv in info["bvhs"]:      # jaga supaya kamera tidak menembus tembok
            h = t.ray_cast(inv @ asal, (inv.to_3x3() @ arah).normalized())
            if h[0] is not None:
                jarak = min(jarak, 0.85 * (o.matrix_world @ h[0] - asal).length)
        cam.location = asal + arah * jarak
        target = Vector((info["c"].x, info["c"].y, lantai + 0.45))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = KAMERA_LENSA
        cam.data.clip_end = max(cam.data.clip_end, 500)
        log("KAMERA : %.1f m dari mobil, sudut %d derajat, tinggi %.1f m" % (jarak, KAMERA_SUDUT, KAMERA_TINGGI))
    for nm in ("Cube", "Light"):
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.hide_render = True
            log("SEMBUNYI (render): " + nm)
    if RENDER_CYCLES:
        try:
            sc.render.engine = "CYCLES"
            if SAMPLES:
                sc.cycles.samples = SAMPLES
            for tujuan in (sc.cycles, bpy.context.view_layer.cycles):
                try:
                    tujuan.use_denoising = True
                except Exception:
                    pass
            try:
                sc.cycles.sample_clamp_indirect = 10.0      # redam bintik terang (fireflies) dari softbox HDRI
            except Exception:
                pass
            log("RENDER : Cycles, samples %s, denoise nyala" % SAMPLES)
        except Exception as e:
            log("RENDER gagal diatur: %s" % e)


def tweak_garasi_mat(info):
    """Lantai jadi beton poles gelap, dinding sedikit digelapkan (garasi bawaan putih polos dan datar)."""
    if info is None:
        return
    lantai = info["lantai"]
    mat_dinding = bpy.data.materials.get("Basic_White")
    if mat_dinding is not None and principled(mat_dinding) is not None:
        b = principled(mat_dinding)
        if "tw_warna" not in mat_dinding:
            mat_dinding["tw_warna"] = list(b.inputs["Base Color"].default_value)[:3]
        if not b.inputs["Base Color"].is_linked:
            a = mat_dinding["tw_warna"]
            k = DINDING_WARNA
            b.inputs["Base Color"].default_value = (a[0] * k, a[1] * k, a[2] * k, 1.0)
            log("DINDING: terang x%.2f" % k)
    if not LANTAI_GELAP:
        return
    mat = bpy.data.materials.get("TW_Lantai")
    if mat is None:
        mat = bpy.data.materials.new("TW_Lantai")
        mat.use_nodes = True
    b = principled(mat)
    b.inputs["Base Color"].default_value = (LANTAI_WARNA, LANTAI_WARNA, LANTAI_WARNA * 1.05, 1.0)
    set_in(b, ["Metallic"], 0.0)
    set_in(b, ["Roughness"], LANTAI_ROUGHNESS)
    set_in(b, ["Specular", "Specular IOR Level"], 0.6)
    n = 0
    for o in objs_koleksi(GARASI_KOLEKSI, "MESH"):
        me = o.data
        if me.users > 1:
            me = o.data = me.copy()
        idx = None
        for i, sl in enumerate(o.material_slots):
            if sl.material == mat:
                idx = i
        if idx is None:
            me.materials.append(mat)
            idx = len(me.materials) - 1
        mw = o.matrix_world
        nm = mw.to_3x3().inverted().transposed()
        for p in me.polygons:
            c = mw @ p.center
            nz = (nm @ p.normal).normalized().z
            if nz > 0.95 and c.z < lantai + 0.08:
                if p.material_index != idx:
                    p.material_index = idx
                n += 1
    log("LANTAI : %d poligon jadi beton poles gelap (warna %.2f, roughness %.2f)" % (n, LANTAI_WARNA, LANTAI_ROUGHNESS))


def tambah_lampu(info):
    """Softbox studio: satu besar di atas mobil dan dua strip di samping (bahan pantulan panjang di cat)."""
    for o in [o for o in bpy.data.objects if o.name.startswith("TW_Softbox")]:
        bpy.data.objects.remove(o, do_unlink=True)
    if not STUDIO_LAMPU or info is None:
        return
    d = info["d"]
    s = Vector((-d.y, d.x, 0))
    c = info["c"]
    lantai = info["lantai"]
    daftar = [
        ("TW_Softbox_atas", c + Vector((0, 0, 3.0)), (3.5, 2.4), 700.0, "atas"),
        ("TW_Softbox_kiri", c + s * 2.9 + d * 0.3 + Vector((0, 0, 0.9)), (3.0, 0.7), 450.0, "samping"),
        ("TW_Softbox_kanan", c - s * 2.9 - d * 0.3 + Vector((0, 0, 0.9)), (3.0, 0.7), 450.0, "samping"),
    ]
    for nama, pos, (lebar, tinggi), watt, _t in daftar:
        ld = bpy.data.lights.new(nama, "AREA")
        ld.shape = "RECTANGLE"
        ld.size = lebar
        ld.size_y = tinggi
        ld.energy = watt * STUDIO_KUAT
        ld.color = (1.0, 0.98, 0.95)
        o = bpy.data.objects.new(nama, ld)
        bpy.context.scene.collection.objects.link(o)
        o.location = pos
        target = Vector((c.x, c.y, lantai + 0.5))
        o.rotation_euler = (target - pos).to_track_quat("-Z", "Y").to_euler()
        for attr in ("visible_camera",):
            if hasattr(o, attr):
                setattr(o, attr, False)
        cv = getattr(o, "cycles_visibility", None)
        if cv is not None:
            cv.camera = False
    log("STUDIO : 3 softbox (atas + 2 strip samping), kuat x%.2f" % STUDIO_KUAT)


def efek_kamera(info):
    """Depth of field (fokus ke mobil) dan compositor ringan: glow, lensa, vignette."""
    sc = bpy.context.scene
    cam = sc.camera
    if cam is not None and info is not None:
        try:
            dof = cam.data.dof
            if KAMERA_FSTOP:
                fokus = info["c"] + info["d"] * 0.8 + Vector((0, 0, 0.4))    # sedikit ke arah hidung
                dof.use_dof = True
                dof.focus_object = None
                dof.focus_distance = (fokus - cam.location).length
                dof.aperture_fstop = KAMERA_FSTOP
                log("DOF    : fokus %.1f m, f/%.1f" % (dof.focus_distance, KAMERA_FSTOP))
            else:
                dof.use_dof = False
        except Exception as e:
            log("DOF gagal diatur: %s" % e)
    try:
        sc.use_nodes = True
        nt = getattr(sc, "node_tree", None)
        if nt is None:
            log("EFEK   : compositor tidak didukung di Blender versi ini lewat script, dilewati (DoF tetap jalan)")
            return
        for n in [n for n in nt.nodes if n.name.startswith("TW_")]:
            nt.nodes.remove(n)
        rl = next((n for n in nt.nodes if n.type == "R_LAYERS"), None) or nt.nodes.new("CompositorNodeRLayers")
        comp = next((n for n in nt.nodes if n.type == "COMPOSITE"), None) or nt.nodes.new("CompositorNodeComposite")
        for l in list(comp.inputs["Image"].links):
            nt.links.remove(l)
        arus = rl.outputs["Image"]
        x = rl.location.x + 250

        def tambah(tipe, nama):
            nonlocal x
            nd = nt.nodes.new(tipe)
            nd.name = nama
            nd.location = (x, rl.location.y)
            x += 250
            return nd

        if EFEK_GLOW > 0:
            g = tambah("CompositorNodeGlare", "TW_Glow")
            g.glare_type = "FOG_GLOW"
            g.quality = "MEDIUM"
            g.threshold = 1.0
            g.size = 7
            g.mix = -1.0 + (1.0 - min(1.0, EFEK_GLOW))      # -1 = hanya gambar asli, 0 = seimbang
            g.mix = -0.9 + 0.9 * min(1.0, EFEK_GLOW)
            nt.links.new(arus, g.inputs["Image"])
            arus = g.outputs["Image"]
        if EFEK_LENSA > 0:
            ld = tambah("CompositorNodeLensdist", "TW_Lensa")
            ld.inputs["Distort"].default_value = -0.012 * EFEK_LENSA
            ld.inputs["Dispersion"].default_value = 0.02 * EFEK_LENSA
            nt.links.new(arus, ld.inputs["Image"])
            arus = ld.outputs["Image"]
        if EFEK_VIGNET > 0:
            m = tambah("CompositorNodeEllipseMask", "TW_VigMask")
            m.x, m.y, m.width, m.height = 0.5, 0.5, 0.95, 0.85
            b = tambah("CompositorNodeBlur", "TW_VigBlur")
            b.filter_type = "GAUSS"
            b.use_relative = True
            b.factor_x = 25
            b.factor_y = 25
            nt.links.new(m.outputs["Mask"], b.inputs["Image"])
            mx = tambah("CompositorNodeMixRGB", "TW_VigMix")
            mx.blend_type = "MULTIPLY"
            mx.inputs["Fac"].default_value = min(1.0, EFEK_VIGNET)
            nt.links.new(arus, mx.inputs[1])
            nt.links.new(b.outputs["Image"], mx.inputs[2])
            arus = mx.outputs["Image"]
        comp.location = (x, rl.location.y)
        nt.links.new(arus, comp.inputs["Image"])
        sc.render.use_compositing = True
        log("EFEK   : glow %.1f, lensa %.1f, vignette %.1f (compositor)" % (EFEK_GLOW, EFEK_LENSA, EFEK_VIGNET))
    except Exception as e:
        log("EFEK compositor gagal: %s" % e)


def atur_tampilan():
    sc = bpy.context.scene
    vs = sc.view_settings
    if FILMIC:
        try:
            vs.view_transform = "Filmic"
            log("WARNA  : Filmic")
        except Exception:
            pass
    # kontras: kurva S pada kurva warna gabungan (jalan di semua versi), hitam tidak lagi pucat
    try:
        vs.use_curve_mapping = True
        cm = vs.curve_mapping
        kurva = cm.curves[3]
        while len(kurva.points) > 2:
            kurva.points.remove(kurva.points[1])
        k = max(0.0, min(1.0, KONTRAS)) * 0.12
        kurva.points.new(0.25, 0.25 - k)
        kurva.points.new(0.75, 0.75 + k)
        cm.update()
        log("KONTRAS: kurva S %.2f" % KONTRAS)
    except Exception as e:
        log("KONTRAS gagal diatur: %s" % e)


def main():
    del LAPORAN[:]
    info = None
    if PINDAHKAN_MOBIL:
        try:
            info = pindahkan_mobil()
        except Exception as e:
            log("MOBIL gagal dipindah: %s" % e)
    try:
        tweak_material()
    except Exception as e:
        log("MATERIAL gagal: %s" % e)
    try:
        atur_dinding()
    except Exception as e:
        log("GARASI gagal: %s" % e)
    tweak_kamera(info)
    for fn in (tweak_garasi_mat, tambah_lampu):
        try:
            fn(info)
        except Exception as e:
            log("%s gagal: %s" % (fn.__name__, e))
    atur_tampilan()
    efek_kamera(info)
    try:
        tweak_dunia(info)
    except Exception as e:
        log("DUNIA gagal: %s" % e)
    t = bpy.data.texts.get("hasil_tweak") or bpy.data.texts.new("hasil_tweak")
    t.clear()
    t.write("\n".join(LAPORAN) + "\n")
    log("Selesai. Detail ada di Text 'hasil_tweak'.")


main()
