# tweak_nissan_parkiran.py - khusus file queen__augusta_parking_lot + nissan_180sx_free
# (Blender 2.80 sampai 4.x/5.x). Cara pakai: tab Scripting > Text > Open > Run Script.
# Aman dijalankan berulang (hasil sama). Mau batal: File > Revert, selama belum Save.
#
# Yang dilakukan:
#  1. Mobil diturunkan dari atas tembok ke lantai batu garasi (datar), diputar menghadap arah tertentu
#  2. Material mobil: cat (pernis), kaca gelap tembus pandang, chrome, ban, dashboard
#  3. Dunia/langit: pakai HDRI yang sudah kamu pasang di World (atau HDRI_PATH). Script mencari arah
#     matahari di HDRI lalu memutarnya otomatis supaya cahaya jatuh bagus ke mobil dan tidak terhalang tembok.
#     Kalau tidak ada HDRI sama sekali, dipakai langit procedural + matahari
#  4. Kamera diarahkan ke mobil, Cycles + denoise, Cube dan Light bawaan disembunyikan saat render
import bpy
import math
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

# ===== PENGATURAN (ubah angka di sini, lalu Run lagi) =====
MOBIL_KOLEKSI = "nissan"            # sebagian nama collection mobil
GARASI_KOLEKSI = "parking"          # sebagian nama collection lokasi (parkiran)
PINDAHKAN_MOBIL = True              # False = jangan pindahkan mobil
ARAH_DEPAN = 0                      # derajat: 0 = hidung ke +X, 90 = +Y, 180 = -X, 270 = -Y
TEMPAT_MANUAL = None                # None = cari otomatis; atau (x, y) misal (-2.0, -6.0)

CAT_METALLIC = 0.25                 # cat wrap/stiker: 0 = cat biasa, 1 = logam penuh
CAT_ROUGHNESS = 0.30
CAT_CLEARCOAT = 1.0
KACA_GELAP = 0.10                   # warna kaca (0 hitam pekat, makin besar makin terang)
GARASI_UNLIT = False                # True = tekstur garasi tampil apa adanya (tanpa kena cahaya)

HDRI_PATH = ""                      # kosong = pakai HDRI yang sudah terpasang di World. Atau isi: r"C:\users\u0_a539\Documents\storage\downloads\kloofendal_43d_clear_8k.hdr"
HDRI_ROTASI_Z = "auto"              # "auto" = putar otomatis ke arah matahari yang bagus; atau angka derajat (0, 90, 180, 270)
HDRI_STRENGTH = None                # None = otomatis (1.0 untuk HDRI asli, 0.4 untuk langit procedural)
MATAHARI_SUDUT = 50                 # matahari dari arah kamera (derajat). 0 = di belakang kamera (datar), 90 = dari samping
MATAHARI_INTENSITAS = 0.3           # kekuatan matahari (langit procedural, kalau ada)
MATAHARI_ELEVASI = 35               # derajat di atas horizon (langit procedural)
MATAHARI_ARAH = 200                 # derajat arah matahari (langit procedural)
EXPOSURE = None                     # misal 0.3; None = jangan diubah

KAMERA_ATUR = True
KAMERA_JARAK = 8.5                  # meter dari mobil
KAMERA_SUDUT = -50                  # derajat dari hidung mobil (0 = depan lurus, 90 = samping)
KAMERA_TINGGI = 1.2                 # meter di atas lantai
KAMERA_LENSA = 70                   # mm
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


# ---------- 1. mobil ke lantai ----------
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


def arah_depan_mobil(mobil):
    """Vektor XY dari bagasi ke kap mesin. None kalau tidak ketemu."""
    kap = [o for o in mobil if "bonnet" in o.name.lower() or "hood" in o.name.lower()]
    bag = [o for o in mobil if "boot" in o.name.lower() or "trunk" in o.name.lower()]
    if not kap or not bag:
        return None
    ck = sum(((bbox_dunia([o])[0] + bbox_dunia([o])[1]) / 2 for o in kap), Vector()) / len(kap)
    cb = sum(((bbox_dunia([o])[0] + bbox_dunia([o])[1]) / 2 for o in bag), Vector()) / len(bag)
    v = Vector((ck.x - cb.x, ck.y - cb.y, 0))
    return v.normalized() if v.length > 1e-6 else None


def z_bawah_ban(mobil):
    zs = []
    for o in mobil:
        if o.type != "MESH":
            continue
        if any(s.material and "tire" in s.material.name.lower() for s in o.material_slots):
            mw = o.matrix_world
            zs.append(min((mw @ v.co).z for v in o.data.vertices))
    if zs:
        return min(zs)
    return bbox_dunia([o for o in mobil if o.type == "MESH"])[0].z


def pindahkan_mobil():
    mobil = objs_koleksi(MOBIL_KOLEKSI)
    garasi = objs_koleksi(GARASI_KOLEKSI, "MESH")
    if not mobil or not garasi:
        log("MOBIL: collection mobil/garasi tidak ketemu (cek MOBIL_KOLEKSI / GARASI_KOLEKSI)")
        return None
    meshm = [o for o in mobil if o.type == "MESH"]
    bvhs = bangun_bvh(garasi)
    gmin, gmax = bbox_dunia(garasi)
    z0 = gmax.z + 1.0
    # peta tinggi (langkah 0.25 m) dari atas
    LANGKAH = 0.25
    peta = {}
    nx = int((gmax.x - gmin.x) / LANGKAH) + 1
    ny = int((gmax.y - gmin.y) / LANGKAH) + 1
    for i in range(nx):
        for j in range(ny):
            x = gmin.x + i * LANGKAH
            y = gmin.y + j * LANGKAH
            h = tinggi_di(bvhs, x, y, z0)
            if h is not None:
                peta[(i, j)] = h
    zs = sorted(peta.values())
    lantai = zs[int(len(zs) * 0.05)]

    def h_di(x, y):
        return peta.get((int(round((x - gmin.x) / LANGKAH)), int(round((y - gmin.y) / LANGKAH))))

    # ukuran mobil dan arah sekarang
    depan = arah_depan_mobil(meshm)
    mn, mx = bbox_dunia(meshm)
    pusat = (mn + mx) / 2
    if depan is None:
        depan = Vector((0, 1, 0))
        log("MOBIL: kap/bagasi tidak ketemu, dianggap hidung ke +Y")
    sudut_skrg = math.atan2(depan.y, depan.x)
    sudut_mau = math.radians(ARAH_DEPAN)
    # ukuran badan mobil terhadap arah depan (panjang searah depan, lebar tegak lurus)
    lebar_x = mx.x - mn.x
    lebar_y = mx.y - mn.y
    if abs(depan.y) >= abs(depan.x):
        panjang, lebar = lebar_y, lebar_x
    else:
        panjang, lebar = lebar_x, lebar_y
    d = Vector((math.cos(sudut_mau), math.sin(sudut_mau), 0))
    s = Vector((-d.y, d.x, 0))

    def titik_jejak(c):
        pts = []
        pm = 0.15
        a = -(panjang / 2 + pm)
        while a <= panjang / 2 + pm + 1e-6:
            b = -(lebar / 2 + pm)
            while b <= lebar / 2 + pm + 1e-6:
                pts.append((c.x + d.x * a + s.x * b, c.y + d.y * a + s.y * b))
                b += 0.4
            a += 0.4
        return pts

    def nilai(c):
        hs = []
        for (x, y) in titik_jejak(c):
            h = h_di(x, y)
            if h is None or h > lantai + 0.6:
                return None
            hs.append(h)
        return max(hs) - min(hs), max(hs)

    if TEMPAT_MANUAL:
        tujuan = Vector((TEMPAT_MANUAL[0], TEMPAT_MANUAL[1], 0))
        v = nilai(tujuan)
        z_tanah = v[1] if v else (h_di(tujuan.x, tujuan.y) or lantai)
    else:
        rata = [(gmin.x + i * LANGKAH, gmin.y + j * LANGKAH) for (i, j), h in peta.items() if h < lantai + 0.5]
        ax = sum(p[0] for p in rata) / len(rata)
        ay = sum(p[1] for p in rata) / len(rata)
        terbaik = None
        for (i, j), h in peta.items():
            if h > lantai + 0.5 or i % 2 or j % 2:
                continue
            c = Vector((gmin.x + i * LANGKAH, gmin.y + j * LANGKAH, 0))
            v = nilai(c)
            if v is None or v[0] > 0.35:
                continue
            skor = v[0] * 5 + math.hypot(c.x - ax, c.y - ay) * 0.05
            if terbaik is None or skor < terbaik[0]:
                terbaik = (skor, c, v[1], v[0])
        if terbaik is None:
            log("MOBIL: tidak ada tempat datar yang cukup. Isi TEMPAT_MANUAL = (x, y).")
            return None
        tujuan, z_tanah = terbaik[1], terbaik[2]
    # putar mobil di tempat, lalu geser ke tujuan
    rot = Matrix.Rotation(sudut_mau - sudut_skrg, 4, "Z")
    pos = Matrix.Translation(Vector((tujuan.x, tujuan.y, 0))) @ rot @ Matrix.Translation(-Vector((pusat.x, pusat.y, 0)))
    akar = [o for o in mobil if o.parent is None or o.parent not in mobil]
    for o in akar:
        o.matrix_world = pos @ o.matrix_world
    bpy.context.view_layer.update()
    dz = z_tanah - z_bawah_ban(mobil)
    for o in akar:
        o.matrix_world = Matrix.Translation(Vector((0, 0, dz))) @ o.matrix_world
    bpy.context.view_layer.update()
    log("MOBIL: dipindah ke x=%.2f y=%.2f, lantai z=%.2f, hidung ke %d derajat" % (tujuan.x, tujuan.y, z_tanah, ARAH_DEPAN))
    return {"c": Vector((tujuan.x, tujuan.y, z_tanah)), "d": d, "lantai": z_tanah, "bvhs": bvhs}


# ---------- 2. material ----------
def tweak_material():
    lokasi_mat = set(s.material.name for o in objs_koleksi(GARASI_KOLEKSI, "MESH")
                     for s in o.material_slots if s.material)
    for mat in bpy.data.materials:
        b = principled(mat)
        if b is None:
            continue
        n = mat.name.lower()
        if "prim" in n and "env" in n:
            set_in(b, ["Metallic"], CAT_METALLIC)
            set_in(b, ["Roughness"], CAT_ROUGHNESS)
            set_in(b, ["Clearcoat", "Coat Weight"], CAT_CLEARCOAT)
            set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.03)
            log("CAT    : " + mat.name)
        elif n in ("glass", "glass_v2", "apexiglass__spec") or n.startswith("glass"):
            c = b.inputs["Base Color"]
            if not c.is_linked:
                v = c.default_value
                c.default_value = (max(v[0], KACA_GELAP), max(v[1], KACA_GELAP), max(v[2], KACA_GELAP), 1.0)
            set_in(b, ["Transmission", "Transmission Weight"], 1.0)
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.0)
            set_in(b, ["IOR"], 1.45)
            set_in(b, ["Alpha"], 1.0)
            log("KACA   : " + mat.name)
        elif "chrom" in n or "xhrome" in n:
            set_in(b, ["Metallic"], 1.0)
            set_in(b, ["Roughness"], 0.08)
            log("CHROME : " + mat.name)
        elif n.startswith("tire"):
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.9)
            log("BAN    : " + mat.name)
        elif n.startswith("dashedint") or n.startswith("240sx_94_interior") or n.startswith("alcantara") or n.startswith("carpets"):
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.85)
            log("INTERIOR: " + mat.name)
        elif mat.name in lokasi_mat:
            if GARASI_UNLIT:
                tex = next((x for x in mat.node_tree.nodes if x.type == "TEX_IMAGE"), None)
                if tex is not None:
                    set_in(b, ["Base Color"], (0, 0, 0, 1))
                    set_in(b, ["Specular", "Specular IOR Level"], 0.0)
                    mat.node_tree.links.new(tex.outputs["Color"], b.inputs["Emission"] if "Emission" in b.inputs else b.inputs["Emission Color"])
                    set_in(b, ["Emission Strength"], 1.0)
            else:
                set_in(b, ["Specular", "Specular IOR Level"], 0.1)
            log("LOKASI : " + mat.name + (" (unlit)" if GARASI_UNLIT else ""))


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
        blok = terhalang(info["bvhs"], pusat, arah)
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
        kuat = 1.0 if HDRI_STRENGTH is None else HDRI_STRENGTH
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
        cam.location = Vector((info["c"].x, info["c"].y, 0)) + arah * KAMERA_JARAK
        cam.location.z = lantai + KAMERA_TINGGI
        target = Vector((info["c"].x, info["c"].y, lantai + 0.55))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = KAMERA_LENSA
        cam.data.clip_end = max(cam.data.clip_end, 500)
        log("KAMERA : %.1f m dari mobil, sudut %d derajat, tinggi %.1f m" % (KAMERA_JARAK, KAMERA_SUDUT, KAMERA_TINGGI))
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
            try:
                bpy.context.view_layer.cycles.use_denoising = True
            except Exception:
                sc.cycles.use_denoising = True
            log("RENDER : Cycles, samples %s, denoise nyala" % SAMPLES)
        except Exception as e:
            log("RENDER gagal diatur: %s" % e)


def main():
    del LAPORAN[:]
    info = None
    if PINDAHKAN_MOBIL:
        try:
            info = pindahkan_mobil()
        except Exception as e:
            log("MOBIL gagal dipindah: %s" % e)
    tweak_material()
    tweak_kamera(info)
    try:
        tweak_dunia(info)
    except Exception as e:
        log("DUNIA gagal: %s" % e)
    t = bpy.data.texts.get("hasil_tweak") or bpy.data.texts.new("hasil_tweak")
    t.clear()
    t.write("\n".join(LAPORAN) + "\n")
    log("Selesai. Detail ada di Text 'hasil_tweak'.")


main()
