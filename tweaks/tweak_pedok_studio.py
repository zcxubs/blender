# tweak_pedok_studio.py - motor Pedok (NRG-500) + HDRI studio (misal brown_photostudio_02_8k)
# (Blender 2.80 sampai 4.x/5.x). Cara pakai: upload ke folder tweaks/ di GitHub (workflow Tweak Blend),
# atau di Blender: Scripting > Text > Open > Run Script. Aman dijalankan berulang (hasil sama).
#
# Yang dilakukan:
#  1. Motor diletakkan di tengah dengan ban napak lantai (z = 0), arah depan dicari dari posisi roda
#  2. Peta gta3_img (rumah kecil yang melayang) disembunyikan saat render (PETA = "tampil" untuk memunculkan)
#  3. Material: tekstur yang hilang diganti cat/logam/karet/kaca yang masuk akal, cat pakai pernis
#  4. Lantai studio hitam mengkilap (pantulan motor), HDRI diputar dan terangnya diratakan otomatis
#  5. Softbox studio, kamera 3/4 lensa 70mm, depth of field, kurva S, glow, lensa, vignette
import bpy
import math
from mathutils import Vector

# ===== PENGATURAN (ubah angka di sini, lalu Run lagi) =====
MOTOR_KOLEKSI = "pedok"             # sebagian nama collection motor
PETA_KOLEKSI = "gta3_img"           # sebagian nama collection peta
PETA = "sembunyi"                   # "sembunyi" = peta tidak dirender, "tampil" = dibiarkan apa adanya
MOTOR_TENGAH = True                 # True = motor digeser ke tengah (0,0) dan ban napak z = 0

CAT_WARNA = "asli"                  # "asli" = pakai warna cat bawaan model; atau misal (0.6, 0.02, 0.02)
CAT_ROUGHNESS = 0.22                # cat bodi (tangki, rangka)
CAT_PERNIS = 1.0                    # lapisan pernis cat
LOGAM_ROUGHNESS = 0.28              # besi/chrome/knalpot
KARET_ROUGHNESS = 0.7               # ban, jok
KACA_GELAP = 0.9                    # makin kecil makin gelap

HDRI_ROTASI_Z = "auto"              # "auto" = cahaya terbesar HDRI diputar ke samping kamera; atau derajat
HDRI_STRENGTH = None                # None = otomatis (terang diratakan ke HDRI_TERANG)
HDRI_TERANG = 0.45                  # target terang HDRI. Kena terlalu terang? kecilkan; terlalu gelap? besarkan
MATAHARI_SUDUT = 55                 # cahaya terbesar HDRI dari arah kamera (derajat)
EXPOSURE = None
FILMIC = True
KONTRAS = 0.6                       # 0 = datar, 1 = kuat

LANTAI = True                       # lantai studio mengkilap
LANTAI_WARNA = 0.04                 # makin kecil makin hitam
LANTAI_ROUGHNESS = 0.10             # makin kecil makin mengkilap

STUDIO_LAMPU = True                 # softbox tambahan (pantulan panjang di cat)
STUDIO_KUAT = 1.0

KAMERA_ATUR = True
KAMERA_JARAK = 4.3                  # meter dari motor
KAMERA_SUDUT = -38                  # derajat dari hidung motor (0 = depan lurus, 90 = samping)
KAMERA_TINGGI = 0.85                # meter di atas lantai
KAMERA_LENSA = 70                   # mm
KAMERA_FSTOP = 2.8                  # blur latar (0 = mati)
EFEK_GLOW = 0.4
EFEK_LENSA = 0.3
EFEK_VIGNET = 0.3
RENDER_CYCLES = True
SAMPLES = 128

LAPORAN = []


def log(s):
    LAPORAN.append(s)
    print(s)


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


def koleksi_objs(sub):
    hasil = []
    for c in bpy.data.collections:
        if sub.lower() in c.name.lower():
            for o in c.all_objects:
                if o not in hasil:
                    hasil.append(o)
    return hasil


def bbox_dunia(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return (Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))))


def titik_rendah(o):
    mw = o.matrix_world
    return min((mw @ v.co).z for v in o.data.vertices)


def pusat_objek(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return sum(pts, Vector()) / 8.0


# ---------- 1. motor ----------
def siapkan_motor():
    sc = bpy.context.scene
    sembunyikan_kasar()
    motor = [o for o in koleksi_objs(MOTOR_KOLEKSI) if o.type == "MESH" and not o.hide_render]
    if not motor:
        log("MOTOR : collection '%s' tidak ketemu" % MOTOR_KOLEKSI)
        return None
    bpy.context.view_layer.update()
    if MOTOR_TENGAH:
        akar = []
        for o in koleksi_objs(MOTOR_KOLEKSI):
            r = o
            while r.parent is not None:
                r = r.parent
            if r not in akar:
                akar.append(r)
        ban = [o for o in motor if o.name.lower().startswith(("wheel_front", "wheel_rear", "banblkg", "bndpn"))]
        z_ban = min(titik_rendah(o) for o in ban) if ban else bbox_dunia(motor)[0].z
        lo, hi = bbox_dunia(motor)
        dx = -(lo.x + hi.x) / 2.0
        dy = -(lo.y + hi.y) / 2.0
        dz = -z_ban
        for r in akar:
            r.location = r.location + Vector((dx, dy, dz))
        bpy.context.view_layer.update()
        log("MOTOR : digeser ke tengah, ban napak lantai (geser %.2f, %.2f, %.2f m)" % (dx, dy, dz))
    lo, hi = bbox_dunia(motor)
    c = (lo + hi) / 2.0
    # arah depan: dari roda belakang ke roda depan
    d = None
    dep = next((o for o in motor if o.name.lower().startswith("wheel_front")), None)
    bel = next((o for o in motor if o.name.lower().startswith("wheel_rear")), None)
    if dep is not None and bel is not None:
        v = pusat_objek(dep) - pusat_objek(bel)
        v.z = 0
        if v.length > 0.1:
            d = v.normalized()
    if d is None:
        d = Vector((0, 1, 0)) if (hi.y - lo.y) >= (hi.x - lo.x) else Vector((1, 0, 0))
        log("MOTOR : arah depan tidak terdeteksi dari roda, ditebak sejajar sumbu terpanjang")
    log("MOTOR : panjang %.2f m, tinggi %.2f m, hidung menghadap (%.2f, %.2f)" % (hi.y - lo.y if abs(d.y) > abs(d.x) else hi.x - lo.x, hi.z - lo.z, d.x, d.y))
    return {"c": Vector((c.x, c.y, lo.z)), "d": d, "lantai": lo.z, "tinggi": hi.z - lo.z, "motor": motor}


def sembunyikan_kasar():
    """Model GTA membawa mesh kasar (_vlo = LOD jauh, _col = tabrakan) yang menimpa motor asli."""
    n = 0
    for o in koleksi_objs(MOTOR_KOLEKSI):
        nm = o.name.lower()
        if o.type == "MESH" and (nm.endswith("_vlo") or "_vlo." in nm or "_col" in nm or nm.endswith(".col")):
            o.hide_render = True
            o.hide_viewport = True
            n += 1
    if n:
        log("MOTOR : %d mesh kasar (LOD/tabrakan GTA) disembunyikan" % n)


def atur_peta():
    objs = koleksi_objs(PETA_KOLEKSI)
    if not objs:
        return
    sembunyi = PETA == "sembunyi"
    for o in objs:
        o.hide_render = sembunyi
    for nm in ("Cube", "Light"):
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.hide_render = True
    for o in bpy.data.objects:
        if o.name.startswith("2dfx_light") or o.name.startswith("Omni"):
            o.hide_render = True
    log("PETA   : %s (%d objek %s)" % (PETA, len(objs), "disembunyikan saat render" if sembunyi else "dibiarkan"))


# ---------- 2. material ----------
def kata(nm, daftar):
    n = nm.lower()
    return any(k in n for k in daftar)


def gambar_hilang(img):
    if img is None:
        return True
    try:
        if img.packed_file is not None:
            return False
        return img.size[0] == 0 or img.size[1] == 0
    except Exception:
        return True


def klasifikasi(mat, b):
    """Tipe bagian: KACA, KARET, JOK, CAT, LOGAM, CHROME, PLASTIK."""
    nm = mat.name.lower()
    img = ""
    sambungan = b.inputs["Base Color"].links
    if sambungan and sambungan[0].from_node.type == "TEX_IMAGE" and sambungan[0].from_node.image:
        img = sambungan[0].from_node.image.name.lower()
    if nm.startswith("glass") or nm.startswith("botol.1"):
        return "KACA"
    if nm.startswith(("slg1.1", "ban")):
        return "KARET"
    if nm.startswith(("jok", "wheel_front.2")):
        return "JOK"
    if kata(img, ("chrome", "titanium", "baut", "neon", "karat", "las")):
        return "CHROME"
    if nm.startswith(("gas", "rangka", "mudguard", "cupid", "cupit", "extra2", "tngki", "bottom1")):
        return "CAT"
    if nm.startswith(("knalpot", "mesin", "blokpiston", "cvt", "pbcvt", "radiator", "arm", "forks", "nitron",
                      "disk", "ringd", "mounting", "masterrem", "baut", "bosh", "slg", "hangrip", "stang")):
        return "LOGAM"
    if kata(img, ("hitam",)):
        return "PLASTIK"
    return "PLASTIK"


def tweak_material():
    motor = [o for o in koleksi_objs(MOTOR_KOLEKSI) if o.type == "MESH" and not o.hide_render]
    mats = []
    for o in motor:
        for m in o.data.materials:
            if m is not None and m not in mats:
                mats.append(m)
    hitung = {}
    ganti_gambar = 0
    for m in mats:
        b = principled(m)
        if b is None:
            continue
        if "tw_tipe" not in m:
            m["tw_tipe"] = klasifikasi(m, b)
            bc = b.inputs["Base Color"]
            m["tw_warna"] = [bc.default_value[0], bc.default_value[1], bc.default_value[2]]
        tipe = m["tw_tipe"]
        asli = tuple(m["tw_warna"])
        # tekstur yang hilang -> putuskan, pakai warna pengganti
        bc = b.inputs["Base Color"]
        for l in list(bc.links):
            if l.from_node.type == "TEX_IMAGE" and gambar_hilang(l.from_node.image):
                m.node_tree.links.remove(l)
                ganti_gambar += 1
        masih_gambar = bool(bc.links)
        gelap = (asli[0] + asli[1] + asli[2]) / 3.0 < 0.12
        if not masih_gambar:
            if tipe == "CAT":
                if CAT_WARNA != "asli":
                    bc.default_value = (CAT_WARNA[0], CAT_WARNA[1], CAT_WARNA[2], 1.0)
                elif gelap or (asli[0] > 0.97 and asli[1] > 0.97 and asli[2] > 0.97):
                    bc.default_value = (0.55, 0.02, 0.02, 1.0)       # merah kalau warna bawaan hitam/putih polos
                else:
                    bc.default_value = (asli[0], asli[1], asli[2], 1.0)
            elif tipe == "KARET":
                bc.default_value = (0.02, 0.02, 0.02, 1.0)
            elif tipe == "JOK":
                bc.default_value = (0.03, 0.03, 0.035, 1.0)
            elif tipe == "CHROME":
                bc.default_value = (0.8, 0.8, 0.82, 1.0)
            elif tipe == "LOGAM":
                bc.default_value = (max(asli[0], 0.35), max(asli[1], 0.35), max(asli[2], 0.38), 1.0) if gelap else (asli[0], asli[1], asli[2], 1.0)
            elif tipe == "KACA":
                bc.default_value = (KACA_GELAP, KACA_GELAP, KACA_GELAP, 1.0)
            else:
                bc.default_value = (asli[0], asli[1], asli[2], 1.0)
        # sifat permukaan
        if tipe == "CAT":
            set_in(b, ["Metallic"], 0.25)
            set_in(b, ["Roughness"], CAT_ROUGHNESS)
            set_in(b, ["Clearcoat", "Coat Weight"], CAT_PERNIS)
            set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.03)
        elif tipe == "CHROME":
            set_in(b, ["Metallic"], 1.0)
            set_in(b, ["Roughness"], LOGAM_ROUGHNESS * 0.6)
        elif tipe == "LOGAM":
            set_in(b, ["Metallic"], 0.9)
            set_in(b, ["Roughness"], LOGAM_ROUGHNESS)
        elif tipe == "KARET":
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], KARET_ROUGHNESS)
            set_in(b, ["Specular", "Specular IOR Level"], 0.3)
        elif tipe == "JOK":
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.55)
        elif tipe == "KACA":
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.02)
            set_in(b, ["Transmission", "Transmission Weight"], 1.0)
            set_in(b, ["IOR"], 1.45)
        else:
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Roughness"], 0.45)
        # semua kecuali kaca: buram penuh (hashed alpha bikin bintik)
        if tipe != "KACA":
            try:
                m.blend_method = "OPAQUE"
            except Exception:
                pass
        hitung[tipe] = hitung.get(tipe, 0) + 1
    log("MATERIAL: %s; %d tekstur hilang diganti warna" % (", ".join("%s %d" % (k, v) for k, v in sorted(hitung.items())), ganti_gambar))


# ---------- 3. HDRI ----------
def cari_matahari(img):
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
        log("HDRI: gagal cari cahaya terbesar (%s)" % e)
        return None


def hdri_rata(img):
    try:
        import numpy
        W, H = img.size
        px = img.pixels
        total, n = 0.0, 0
        for y in range(2, H, 8):
            baris = numpy.array(px[y * W * 4:(y + 1) * W * 4], dtype="float32").reshape(W, 4)[::4]
            lum = baris[:, 0] * 0.2126 + baris[:, 1] * 0.7152 + baris[:, 2] * 0.0722
            w = math.cos(((y + 0.5) / H - 0.5) * math.pi)
            total += float(numpy.minimum(lum, 10.0).sum()) * w
            n += len(lum) * w
        return total / n if n else None
    except Exception as e:
        log("HDRI: gagal hitung rata-rata terang (%s)" % e)
        return None


def tweak_dunia(info):
    sc = bpy.context.scene
    w = sc.world or bpy.data.worlds.new("World")
    sc.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = next((x for x in nt.nodes if x.type == "BACKGROUND"), None) or nt.nodes.new("ShaderNodeBackground")
    out = next((x for x in nt.nodes if x.type == "OUTPUT_WORLD"), None) or nt.nodes.new("ShaderNodeOutputWorld")
    if not out.inputs["Surface"].is_linked:
        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    ada = [n for n in nt.nodes if n.type == "TEX_ENVIRONMENT" and n.image]
    if not ada:
        bg.inputs["Strength"].default_value = 0.5
        bg.inputs["Color"].default_value = (0.5, 0.5, 0.5, 1.0)
        log("DUNIA : tidak ada HDRI di World, pakai abu-abu polos (pasang HDRI lewat link saat konversi)")
        return
    env = ada[0]
    target = None
    for l in env.outputs["Color"].links:
        if l.to_node.type == "BACKGROUND":
            target = l.to_node
    if target is None:
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
        target = bg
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
        rot_z = 0.0
        mt = cari_matahari(env.image) if (info is not None and sc.camera is not None) else None
        if mt:
            cam = sc.camera
            a_cam = math.atan2(cam.location.y - info["c"].y, cam.location.x - info["c"].x)
            ideal = a_cam + math.radians(MATAHARI_SUDUT)
            rot_z = mt[0] - ideal
            log("HDRI  : cahaya terbesar di azimuth %d, diputar ke %d derajat" % (math.degrees(mt[0]) % 360, math.degrees(ideal) % 360))
        else:
            log("HDRI  : cahaya terbesar tidak terdeteksi, rotasi 0 (isi HDRI_ROTASI_Z manual)")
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
            kuat = round(max(0.05, min(5.0, HDRI_TERANG / rata)), 3)
            log("HDRI  : rata-rata terang %.3f, strength %s (target %s)" % (rata, kuat, HDRI_TERANG))
        else:
            kuat = 0.5
    else:
        kuat = HDRI_STRENGTH
    target.inputs["Strength"].default_value = kuat
    log("DUNIA : HDRI %s, rotasi Z %d derajat, strength %s" % (env.image.name, math.degrees(rot_z) % 360, kuat))
    if EXPOSURE is not None:
        sc.view_settings.exposure = EXPOSURE


# ---------- 4. lantai, lampu, kamera ----------
def buat_lantai(info):
    for o in [o for o in bpy.data.objects if o.name == "TW_Lantai"]:
        bpy.data.objects.remove(o, do_unlink=True)
    if not LANTAI or info is None:
        return
    me = bpy.data.meshes.new("TW_Lantai")
    s = 60.0
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    me.update()
    o = bpy.data.objects.new("TW_Lantai", me)
    bpy.context.scene.collection.objects.link(o)
    o.location = (0, 0, info["lantai"] - 0.002)
    mat = bpy.data.materials.get("TW_Lantai") or bpy.data.materials.new("TW_Lantai")
    mat.use_nodes = True
    b = principled(mat)
    if b is not None:
        b.inputs["Base Color"].default_value = (LANTAI_WARNA, LANTAI_WARNA, LANTAI_WARNA * 1.05, 1.0)
        set_in(b, ["Roughness"], LANTAI_ROUGHNESS)
        set_in(b, ["Metallic"], 0.0)
        set_in(b, ["Specular", "Specular IOR Level"], 0.6)
    me.materials.clear()
    me.materials.append(mat)
    log("LANTAI : lantai studio hitam mengkilap (roughness %.2f)" % LANTAI_ROUGHNESS)


def tambah_lampu(info):
    for o in [o for o in bpy.data.objects if o.name.startswith("TW_Softbox")]:
        bpy.data.objects.remove(o, do_unlink=True)
    if not STUDIO_LAMPU or info is None:
        return
    d = info["d"]
    s = Vector((-d.y, d.x, 0))
    c = info["c"]
    daftar = [
        ("TW_Softbox_atas", c + Vector((0, 0, 2.6)), (2.8, 1.8), 350.0),
        ("TW_Softbox_kiri", c + s * 2.3 + d * 0.3 + Vector((0, 0, 0.8)), (2.4, 0.5), 200.0),
        ("TW_Softbox_kanan", c - s * 2.3 - d * 0.3 + Vector((0, 0, 0.8)), (2.4, 0.5), 200.0),
    ]
    for nama, pos, (lebar, tinggi), watt in daftar:
        ld = bpy.data.lights.new(nama, "AREA")
        ld.shape = "RECTANGLE"
        ld.size = lebar
        ld.size_y = tinggi
        ld.energy = watt * STUDIO_KUAT
        ld.color = (1.0, 0.98, 0.95)
        o = bpy.data.objects.new(nama, ld)
        bpy.context.scene.collection.objects.link(o)
        o.location = pos
        target = Vector((c.x, c.y, c.z + 0.5))
        o.rotation_euler = (target - pos).to_track_quat("-Z", "Y").to_euler()
        if hasattr(o, "visible_camera"):
            o.visible_camera = False
        cv = getattr(o, "cycles_visibility", None)
        if cv is not None:
            cv.camera = False
    log("STUDIO : 3 softbox (atas + 2 strip samping), kuat x%.2f" % STUDIO_KUAT)


def tweak_kamera(info):
    sc = bpy.context.scene
    cam = sc.camera
    if cam is None:
        cam_data = bpy.data.cameras.new("Camera")
        cam = bpy.data.objects.new("Camera", cam_data)
        sc.collection.objects.link(cam)
        sc.camera = cam
    if KAMERA_ATUR and info is not None:
        a = math.radians(KAMERA_SUDUT)
        d = info["d"]
        s = Vector((-d.y, d.x, 0))
        arah = d * math.cos(a) + s * math.sin(a)
        asal = Vector((info["c"].x, info["c"].y, info["lantai"] + KAMERA_TINGGI))
        cam.location = asal + arah * KAMERA_JARAK
        target = Vector((info["c"].x, info["c"].y, info["lantai"] + info["tinggi"] * 0.42))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = KAMERA_LENSA
        cam.data.clip_end = max(cam.data.clip_end, 500)
        log("KAMERA : %.1f m dari motor, sudut %d derajat, tinggi %.2f m, lensa %d mm" % (KAMERA_JARAK, KAMERA_SUDUT, KAMERA_TINGGI, KAMERA_LENSA))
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
                sc.cycles.sample_clamp_indirect = 10.0
            except Exception:
                pass
            log("RENDER : Cycles, samples %s, denoise nyala" % SAMPLES)
        except Exception as e:
            log("RENDER gagal diatur: %s" % e)


def efek_kamera(info):
    sc = bpy.context.scene
    cam = sc.camera
    if cam is not None and info is not None:
        try:
            dof = cam.data.dof
            if KAMERA_FSTOP:
                fokus = info["c"] + info["d"] * 0.15 + Vector((0, 0, info["tinggi"] * 0.5))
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
    vs = bpy.context.scene.view_settings
    if FILMIC:
        try:
            vs.view_transform = "Filmic"
            log("WARNA  : Filmic")
        except Exception:
            pass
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
    try:
        info = siapkan_motor()
    except Exception as e:
        log("MOTOR gagal disiapkan: %s" % e)
    for fn in (atur_peta, tweak_material):
        try:
            fn()
        except Exception as e:
            log("%s gagal: %s" % (fn.__name__, e))
    tweak_kamera(info)
    for fn in (buat_lantai, tambah_lampu):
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
