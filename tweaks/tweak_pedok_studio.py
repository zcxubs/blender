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
PETA = "bengkel"                    # "bengkel" = motor ditaruh di dalam bengkel (peta twoplayer), "sembunyi" = lantai studio saja,
                                    # "tampil" = peta dibiarkan apa adanya
PETA_UTAMA = "twoplayer"            # nama objek bangunan bengkel (objek peta lain yang bertumpuk disembunyikan)
BENGKEL_TERANG = 0.4                # pengali terang HDRI di dalam bengkel (atap/tembok tidak menghalangi cahaya HDRI)
MOTOR_TENGAH = True                 # True = motor digeser ke tengah (0,0) dan ban napak z = 0

CAT_WARNA = "asli"                  # "asli" = pakai warna cat bawaan model; atau misal (0.6, 0.02, 0.02)
CAT_ROUGHNESS = 0.22                # cat bodi (tangki, rangka)
CAT_PERNIS = 1.0                    # lapisan pernis cat
ALUMINIUM_ROUGHNESS = 0.38          # mesin, stang, radiator, tangki dll yang teksturnya logam abu-abu: aluminium/besi satin
KROM_ROUGHNESS = 0.12              # chrome asli (jari-jari, bagian berpantulan 1.5): nyaris cermin
POLES_ROUGHNESS = 0.16             # baja/knalpot poles
LOGAM_ROUGHNESS = 0.36              # besi/chrome/knalpot (makin besar makin tidak silau)
RANGKA_WARNA = (0.012, 0.012, 0.014)  # tekstur asli rangka (neon pearl) hilang dari file mod. Default hitam; isi "asli" untuk abu-abu chrome, atau warna lain (r, g, b)
RANGKA_ROUGHNESS = 0.38
MESIN_WARNA = "asli"                # "asli" = ikut tekstur/material bawaan mod. Mau aluminium doff? isi (0.30, 0.31, 0.33)
MESIN_ROUGHNESS = 0.62
KARET_ROUGHNESS = 0.7               # ban, jok
KACA_GELAP = 0.9                    # makin kecil makin gelap

HDRI_ROTASI_Z = "auto"              # "auto" = cahaya terbesar HDRI diputar ke samping kamera; atau derajat
HDRI_STRENGTH = None                # None = otomatis (terang diratakan ke HDRI_TERANG)
HDRI_TERANG = 0.45                  # target terang HDRI. Kena terlalu terang? kecilkan; terlalu gelap? besarkan
MATAHARI_SUDUT = 55                 # cahaya terbesar HDRI dari arah kamera (derajat)
EXPOSURE = -0.5                     # None = tidak diubah; negatif = lebih gelap (bengkel jadi tidak terlalu putih)
FILMIC = True
KONTRAS = 0.6                       # 0 = datar, 1 = kuat

LANTAI = True                       # lantai studio mengkilap
LANTAI_WARNA = 0.04                 # makin kecil makin hitam
LANTAI_ROUGHNESS = 0.10             # makin kecil makin mengkilap

STUDIO_LAMPU = True                 # softbox tambahan (pantulan panjang di cat)
STUDIO_KUAT = 1.0

KAMERA_ATUR = True
KAMERA_JARAK = 3.8                  # meter dari motor
KAMERA_SUDUT = 40                   # derajat dari hidung motor (0 = depan lurus, 90 = samping)
KAMERA_TINGGI = 0.65                # meter di atas lantai
KAMERA_LENSA = 45                   # mm
KAMERA_FSTOP = 2.2                  # blur latar (0 = mati)
EFEK_GLOW = 0.4
EFEK_LENSA = 0.3
EFEK_VIGNET = 0.3
RENDER_CYCLES = True
SAMPLES = 384                       # makin besar makin halus tapi render lama (adaptive sampling nyala, jadi tidak selalu penuh)
PANTUL = 12                         # jumlah pantulan cahaya (bounce) total
DETAIL_MATERIAL = False             # variasi kilap, bump halus, kotor di semua material motor
DETAIL_PETA = True                  # kotor dan variasi kilap di lantai/dinding bengkel
DEBU = 0.6                          # kotor/debu di celah (0 = bersih, 1 = kotor)
BEVEL = True                        # tepi benda sedikit membulat supaya menangkap cahaya
GRADING = 0.5                       # warna akhir: bayangan agak dingin, highlight agak hangat (0 = mati)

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
def bvh_peta():
    """BVH bangunan bengkel (untuk cari tempat kosong dan cek kamera menabrak tembok)."""
    try:
        from mathutils.bvhtree import BVHTree
    except Exception:
        return None, None
    objs = [o for o in koleksi_objs(PETA_KOLEKSI) if o.type == "MESH"]
    if not objs:
        return None, None
    utama = next((o for o in objs if PETA_UTAMA.lower() in o.name.lower()), None) or max(objs, key=lambda o: len(o.data.polygons))
    dg = bpy.context.evaluated_depsgraph_get()
    inv = utama.matrix_world.inverted()
    t = BVHTree.FromObject(utama, dg)
    return utama, (t, utama.matrix_world, inv)


def sinar(b, asal, arah):
    t, mw, inv = b
    h = t.ray_cast(inv @ asal, (inv.to_3x3() @ arah).normalized())
    if h[0] is None:
        return None
    w = mw @ h[0]
    return w, (w - asal).length


def cari_tempat(utama, b):
    """Titik di dalam bengkel yang paling lega: ada lantai, ada atap >= 2.2 m di atasnya, jauh dari tembok."""
    lo, hi = bbox_dunia([utama])
    terbaik = None
    x = lo.x + 0.5
    while x < hi.x - 0.5:
        y = lo.y + 0.5
        while y < hi.y - 0.5:
            # semua tabrakan ke bawah dari atas bangunan
            zs = []
            p = Vector((x, y, hi.z + 1.0))
            for _ in range(8):
                r = sinar(b, p, Vector((0, 0, -1)))
                if r is None:
                    break
                zs.append(r[0].z)
                p = Vector((x, y, r[0].z - 0.02))
            zs.sort()
            if len(zs) >= 2 and zs[1] - zs[0] >= 2.2:
                lantai = zs[0]
                p0 = Vector((x, y, lantai + 0.7))
                jarak = 6.0
                for k in range(16):
                    a = k * math.pi / 8
                    r = sinar(b, p0, Vector((math.cos(a), math.sin(a), 0)))
                    if r is not None:
                        jarak = min(jarak, r[1])
                if terbaik is None or jarak > terbaik[0] + 0.05:
                    terbaik = (jarak, x, y, lantai)
            y += 0.5
        x += 0.5
    return terbaik


def siapkan_motor():
    sc = bpy.context.scene
    sembunyikan_kasar()
    motor = [o for o in koleksi_objs(MOTOR_KOLEKSI) if o.type == "MESH" and not o.hide_render]
    if not motor:
        log("MOTOR : collection '%s' tidak ketemu" % MOTOR_KOLEKSI)
        return None
    bpy.context.view_layer.update()
    tujuan = Vector((0.0, 0.0, 0.0))
    if PETA == "bengkel":
        utama, b = bvh_peta()
        if b is not None:
            t = cari_tempat(utama, b)
            if t is not None:
                tujuan = Vector((t[1], t[2], t[3]))
                log("TEMPAT : bengkel '%s', spot lega di (%.1f, %.1f), lantai z %.2f, jarak ke tembok %.1f m" % (utama.name, t[1], t[2], t[3], t[0]))
            else:
                log("TEMPAT : spot di dalam bengkel tidak ketemu, motor ditaruh di titik 0,0 lantai studio")
        else:
            log("TEMPAT : peta '%s' tidak ada, motor ditaruh di titik 0,0 lantai studio" % PETA_KOLEKSI)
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
        dx = tujuan.x - (lo.x + hi.x) / 2.0
        dy = tujuan.y - (lo.y + hi.y) / 2.0
        dz = tujuan.z - z_ban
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


def tembus(o, ya):
    """Atap/tembok tidak menghalangi cahaya HDRI dan pantulan (kamera tetap melihatnya)."""
    try:
        if hasattr(o, "visible_shadow"):
            o.visible_shadow = not ya
            o.visible_glossy = not ya
        else:
            o.cycles_visibility.shadow = not ya
            o.cycles_visibility.glossy = not ya
    except Exception:
        pass


def atur_peta():
    objs = koleksi_objs(PETA_KOLEKSI)
    if not objs:
        return
    sembunyi = PETA == "sembunyi"
    for o in objs:
        o.hide_render = sembunyi
        if PETA == "bengkel" and PETA_UTAMA.lower() not in o.name.lower():
            o.hide_render = True
        if PETA == "bengkel" and o.type == "MESH" and PETA_UTAMA.lower() in o.name.lower():
            tembus(o, True)
        elif o.type == "MESH":
            tembus(o, False)
    for nm in ("Cube", "Light"):
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.hide_render = True
    for o in bpy.data.objects:
        if o.name.startswith("2dfx_light") or o.name.startswith("Omni"):
            o.hide_render = True
    log("PETA   : %s (%d objek)" % (PETA, len(objs)))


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


# ---------- detail material (variasi kilap, bump halus, kotor di celah) ----------
def _n(nt, tipe, nama, x, y):
    n = nt.nodes.new(tipe)
    n.name = nama
    n.label = nama
    n.location = (x, y)
    return n


def bersihkan_detail(m):
    """Hapus node TW_* dan kembalikan sumber Base Color aslinya (supaya script aman dijalankan berulang)."""
    if not m.use_nodes or not m.node_tree:
        return
    nt = m.node_tree
    b = principled(m)
    mix = nt.nodes.get("TW_Grime")
    if mix is not None and b is not None:
        src = mix.inputs[1]
        bc = b.inputs["Base Color"]
        if src.links:
            nt.links.new(src.links[0].from_socket, bc)
        else:
            bc.default_value = src.default_value
    pm = nt.nodes.get("TW_Pantul")
    if pm is not None and b is not None:
        for tujuan in [l.to_socket for l in pm.outputs[0].links]:
            nt.links.new(b.outputs["BSDF"], tujuan)
    for n in [n for n in nt.nodes if n.name.startswith("TW_")]:
        nt.nodes.remove(n)


_LUM = {}


def lum_gambar(img):
    """Rata-rata terang sebuah gambar (0 hitam, 1 putih). None kalau tidak bisa dibaca."""
    if img is None:
        return None
    if img.name in _LUM:
        return _LUM[img.name]
    hasil = None
    try:
        import numpy
        t = img.copy()
        t.scale(64, 64)
        px = numpy.array(t.pixels[:], dtype="float32").reshape(-1, 4)
        hasil = float(px[:, :3].mean())
        bpy.data.images.remove(t)
    except Exception:
        hasil = None
    _LUM[img.name] = hasil
    return hasil


def tambah_pantulan(m, b, fac):
    """Efek 'env map' GTA: hitam dasar + pantulan chrome di atasnya (supaya hitam mengkilap seperti logam gelap, bukan datar)."""
    nt = m.node_tree
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        return
    tujuan = [l.to_socket for l in b.outputs["BSDF"].links if l.to_node == out]
    if not tujuan:
        return
    g = _n(nt, "ShaderNodeBsdfGlossy", "TW_Glossy", b.location.x + 200, b.location.y - 300)
    g.inputs["Color"].default_value = (0.9, 0.9, 0.92, 1.0)
    g.inputs["Roughness"].default_value = 0.12
    mx = _n(nt, "ShaderNodeMixShader", "TW_Pantul", b.location.x + 400, b.location.y)
    mx.inputs["Fac"].default_value = max(0.0, min(0.85, fac))
    nt.links.new(b.outputs["BSDF"], mx.inputs[1])
    nt.links.new(g.outputs["BSDF"], mx.inputs[2])
    nt.links.new(mx.outputs["Shader"], tujuan[0])


def tambah_detail(m, kasar, var=0.1, skala_k=30.0, bump=0.0, skala_b=200.0, kotor=0.3, bevel=False, noda=0.65):
    b = principled(m)
    if b is None:
        return
    nt = m.node_tree
    ln = nt.links
    x0 = b.location.x - 900
    y0 = b.location.y
    tc = _n(nt, "ShaderNodeTexCoord", "TW_TC", x0, y0)
    # 1. variasi kilap (tidak ada permukaan yang rata sempurna)
    if var > 0 and not b.inputs["Roughness"].is_linked:
        nz = _n(nt, "ShaderNodeTexNoise", "TW_NoiseK", x0 + 200, y0 + 300)
        nz.inputs["Scale"].default_value = skala_k
        nz.inputs["Detail"].default_value = 6.0
        mr = _n(nt, "ShaderNodeValToRGB", "TW_RangeK", x0 + 400, y0 + 300)
        lo_k = max(0.02, kasar - var)
        hi_k = min(1.0, kasar + var * 1.3)
        mr.color_ramp.elements[0].position = 0.0
        mr.color_ramp.elements[0].color = (lo_k, lo_k, lo_k, 1.0)
        mr.color_ramp.elements[1].position = 1.0
        mr.color_ramp.elements[1].color = (hi_k, hi_k, hi_k, 1.0)
        ln.new(tc.outputs["Object"], nz.inputs["Vector"])
        ln.new(nz.outputs["Fac"], mr.inputs["Fac"])
        ln.new(mr.outputs["Color"], b.inputs["Roughness"])
    # 2. bump halus + tepi membulat
    if (bump > 0 or bevel) and not b.inputs["Normal"].is_linked:
        sumber = None
        if bump > 0:
            nb = _n(nt, "ShaderNodeTexNoise", "TW_NoiseB", x0 + 200, y0)
            nb.inputs["Scale"].default_value = skala_b
            nb.inputs["Detail"].default_value = 4.0
            bp = _n(nt, "ShaderNodeBump", "TW_Bump", x0 + 400, y0)
            bp.inputs["Strength"].default_value = bump
            bp.inputs["Distance"].default_value = 0.01
            ln.new(tc.outputs["Object"], nb.inputs["Vector"])
            ln.new(nb.outputs["Fac"], bp.inputs["Height"])
            sumber = bp.outputs["Normal"]
        if bevel and BEVEL:
            bv = _n(nt, "ShaderNodeBevel", "TW_Bevel", x0 + 600, y0)
            try:
                bv.samples = 4
            except Exception:
                pass
            bv.inputs["Radius"].default_value = 0.0025
            if sumber is not None:
                ln.new(sumber, bv.inputs["Normal"])
            sumber = bv.outputs["Normal"]
        if sumber is not None:
            ln.new(sumber, b.inputs["Normal"])
    # 3. kotor di celah (ambient occlusion) + noda acak, dikalikan ke warna dasar
    if kotor > 0 and DEBU > 0:
        bc = b.inputs["Base Color"]
        ao = _n(nt, "ShaderNodeAmbientOcclusion", "TW_AO", x0 + 200, y0 - 300)
        ao.inputs["Distance"].default_value = 0.08
        try:
            ao.samples = 8
        except Exception:
            pass
        nn = _n(nt, "ShaderNodeTexNoise", "TW_NoiseN", x0 + 200, y0 - 550)
        nn.inputs["Scale"].default_value = 6.0
        nn.inputs["Detail"].default_value = 8.0
        mr2 = _n(nt, "ShaderNodeValToRGB", "TW_RangeN", x0 + 400, y0 - 550)
        mr2.color_ramp.elements[0].position = 0.0
        mr2.color_ramp.elements[0].color = (noda, noda, noda, 1.0)
        mr2.color_ramp.elements[1].position = 1.0
        mr2.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        kali = _n(nt, "ShaderNodeMath", "TW_Kali", x0 + 600, y0 - 400)
        kali.operation = "MULTIPLY"
        rp = _n(nt, "ShaderNodeValToRGB", "TW_Ramp", x0 + 800, y0 - 400)
        gel = 1.0 - min(0.9, 0.7 * kotor * DEBU * 1.6)
        rp.color_ramp.elements[0].position = 0.0
        rp.color_ramp.elements[0].color = (gel, gel, gel * 0.97, 1.0)
        rp.color_ramp.elements[1].position = 1.0
        rp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
        ln.new(tc.outputs["Object"], nn.inputs["Vector"])
        ln.new(nn.outputs["Fac"], mr2.inputs["Fac"])
        ln.new(ao.outputs["AO"], kali.inputs[0])
        ln.new(mr2.outputs["Color"], kali.inputs[1])
        ln.new(kali.outputs["Value"], rp.inputs["Fac"])
        mx = _n(nt, "ShaderNodeMixRGB", "TW_Grime", x0 + 1000, y0 - 200)
        mx.blend_type = "MULTIPLY"
        mx.inputs["Fac"].default_value = 1.0
        if bc.links:
            ln.new(bc.links[0].from_socket, mx.inputs[1])
        else:
            mx.inputs[1].default_value = bc.default_value
        ln.new(rp.outputs["Color"], mx.inputs[2])
        ln.new(mx.outputs["Color"], bc)


def tweak_peta_material():
    """Lantai dan dinding bengkel: kilap tidak rata, noda, kotor di sudut."""
    if PETA != "bengkel" or not DETAIL_PETA:
        return
    objs = [o for o in koleksi_objs(PETA_KOLEKSI) if o.type == "MESH" and PETA_UTAMA.lower() in o.name.lower()]
    n = 0
    for o in objs:
        for m in o.data.materials:
            if m is None or not m.use_nodes or not m.node_tree or m.get("tw_peta") == "ok_%s" % DEBU:
                continue
            b = principled(m)
            if b is None:
                continue
            try:
                bersihkan_detail(m)
                img = ""
                for l in b.inputs["Base Color"].links:
                    if l.from_node.type == "TEX_IMAGE" and l.from_node.image:
                        img = l.from_node.image.name.lower()
                if "keramik" in img or "lantai" in img:
                    set_in(b, ["Roughness"], 0.32)
                    set_in(b, ["Specular", "Specular IOR Level"], 0.6)
                    tambah_detail(m, 0.32, 0.22, 4, 0.04, 40, 0.9, False, 0.28)
                elif "genteng" in img or "atap" in img:
                    set_in(b, ["Roughness"], 0.8)
                    tambah_detail(m, 0.8, 0.1, 10, 0.1, 60, 0.5, False)
                else:
                    set_in(b, ["Roughness"], 0.7)
                    tambah_detail(m, 0.7, 0.12, 8, 0.05, 80, 0.7, False, 0.5)
                m["tw_peta"] = "ok_%s" % DEBU
                n += 1
            except Exception as e:
                log("detail peta gagal (%s): %s" % (m.name, e))
    log("PETA   : detail kotor/kilap di %d material bengkel" % n)


def refleksi(mat):
    """Angka pantulan asli dari model GTA (disimpan DragonFF di properti material)."""
    try:
        d = mat["dff"]
        return float(d.get("reflection_intensity", 0.0)), float(d.get("specular_level", 0.0))
    except Exception:
        return None, None


def env_chrome(mat):
    """Material yang di mod aslinya diberi efek pantulan bertipe 'chrome' (misal hub roda)."""
    try:
        return str(mat["dff"].get("env_map_tex", "")).lower() == "chrome"
    except Exception:
        return False


def klasifikasi(mat, b):
    """Tipe dari nama saja untuk bagian yang jelas: KACA, KARET, JOK, CAT. Sisanya AUTO (ikut angka pantulan model)."""
    nm = mat.name.lower()
    if nm.startswith("glass") or nm.startswith("botol.1"):
        return "KACA"
    if nm.startswith(("slg1.1", "ban")):
        return "KARET"
    if nm.startswith(("jok", "wheel_front.2")):
        return "JOK"
    if nm.startswith(("gas", "mudguard", "cupid", "cupit", "extra2", "tngki", "bottom1")):
        return "CAT"
    return "AUTO"


def tweak_material():
    """Tekstur asli model DIPERTAHANKAN. Warna hanya diganti kalau gambarnya hilang (pakai warna dasar material itu sendiri),
    atau untuk rangka (hitam) dan mesin (aluminium doff) sesuai permintaan. Logam/doff diatur dari angka pantulan asli model."""
    motor = [o for o in koleksi_objs(MOTOR_KOLEKSI) if o.type == "MESH" and not o.hide_render]
    mats = []
    for o in motor:
        for m in o.data.materials:
            if m is not None and m not in mats:
                mats.append(m)
    hitung = {}
    gambar_hilang_n = 0
    for m in mats:
        b = principled(m)
        if b is None:
            continue
        bc = b.inputs["Base Color"]
        if "tw_tipe" not in m:
            m["tw_tipe"] = klasifikasi(m, b)
            m["tw_warna"] = [bc.default_value[0], bc.default_value[1], bc.default_value[2]]
            lum0, krom0 = -1.0, False
            for l in bc.links:
                if l.from_node.type == "TEX_IMAGE" and l.from_node.image:
                    v = lum_gambar(l.from_node.image)
                    lum0 = -1.0 if v is None else v
                    krom0 = "chrome" in l.from_node.image.name.lower()
            m["tw_lum"] = lum0
            m["tw_krom"] = krom0
        nmk = m.name.lower()
        if nmk.startswith("rangka") and RANGKA_WARNA != "asli":
            m["tw_tipe"] = "RANGKA"
        elif nmk.startswith(("mesin", "cvt", "pbcvt", "radiator", "magnet")) and MESIN_WARNA != "asli":
            m["tw_tipe"] = "MESIN"
        tipe = m["tw_tipe"]
        asli = tuple(m["tw_warna"])
        ri, sl = refleksi(m)
        mode = ""
        try:
            bersihkan_detail(m)
        except Exception as e:
            log("detail lama gagal dibersihkan (%s): %s" % (m.name, e))
        if tipe in ("RANGKA", "MESIN"):
            for l in list(bc.links):
                m.node_tree.links.remove(l)
        # tekstur yang hilang -> putuskan; warna pengganti = warna dasar material itu sendiri
        for l in list(bc.links):
            if l.from_node.type == "TEX_IMAGE" and gambar_hilang(l.from_node.image):
                m.node_tree.links.remove(l)
                gambar_hilang_n += 1
        if not bc.links:
            if tipe == "RANGKA":
                warna = RANGKA_WARNA
            elif tipe == "MESIN":
                warna = MESIN_WARNA
            elif tipe == "KACA":
                warna = (KACA_GELAP, KACA_GELAP, KACA_GELAP)
            elif tipe == "CAT" and CAT_WARNA != "asli":
                warna = CAT_WARNA
            elif min(asli) > 0.95:
                # warna dasar putih polos + gambar hilang: abu-abu netral, lebih terang kalau pantulannya kuat
                v = 0.6 if (ri or 0) >= 0.5 else 0.35
                warna = (v, v, v)
            else:
                warna = asli
            bc.default_value = (warna[0], warna[1], warna[2], 1.0)
        # sifat permukaan
        if tipe == "CAT":
            set_in(b, ["Metallic"], 0.25)
            set_in(b, ["Roughness"], CAT_ROUGHNESS)
            set_in(b, ["Clearcoat", "Coat Weight"], CAT_PERNIS)
            set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.03)
        elif tipe == "RANGKA":
            set_in(b, ["Metallic"], 0.2)
            set_in(b, ["Roughness"], RANGKA_ROUGHNESS)
            set_in(b, ["Clearcoat", "Coat Weight"], 0.3)
            set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.15)
        elif tipe == "MESIN":
            set_in(b, ["Metallic"], 1.0)
            set_in(b, ["Roughness"], MESIN_ROUGHNESS)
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
            # ikut angka pantulan asli model + terang tekstur: dasar terang berpantulan = logam/chrome,
            # dasar gelap berpantulan = hitam mengkilap (hitam + pantulan chrome seperti env map GTA)
            r = ri if ri is not None else 0.0
            lum_t = m.get("tw_lum", -1.0)
            if lum_t is None or lum_t < 0:
                lum_t = 0.6 if min(asli) > 0.5 else 0.3
            if env_chrome(m) and nmk.startswith(("wheel_front.0", "wheel_rear.0", "slgrad.1")):
                # efek 'chrome' bawaan mod di atas dasar hitam = tampil chrome (hub roda dll), bukan hitam datar
                mode = "chrome"
                met, kasar = 1.0, KROM_ROUGHNESS
                for l in list(bc.links):
                    if l.from_node.type == "TEX_IMAGE" and lum_t < 0.4:
                        m.node_tree.links.remove(l)
                if not bc.links:
                    bc.default_value = (0.85, 0.85, 0.88, 1.0)
            elif r >= 1.0 and (m.get("tw_krom") or lum_t >= 0.4):
                mode = "chrome"
                met, kasar = 1.0, KROM_ROUGHNESS
            elif r >= 0.05 and lum_t >= 0.4 and (m.get("tw_krom") or nmk.startswith("knalpot")):
                mode = "logam"
                if nmk.startswith("knalpot"):
                    met, kasar = 1.0, POLES_ROUGHNESS          # pipa knalpot baja poles
                else:
                    # tekstur logam abu-abu (chrome_bg) dengan pantulan lemah/sedang: aluminium/besi satin (logam penuh, tidak cermin)
                    met, kasar = 1.0, ALUMINIUM_ROUGHNESS
            elif r >= 0.05:
                mode = "gelap"
                met, kasar = 0.0, 0.4
            else:
                met, kasar = 0.0, 0.55
            set_in(b, ["Metallic"], met)
            set_in(b, ["Roughness"], kasar)
            if mode == "gelap":
                # dasar gelap + pantulan kuat: tekstur TETAP kelihatan, kilapnya lewat pernis (bukan lapisan cermin yang menutupi tekstur)
                set_in(b, ["Clearcoat", "Coat Weight"], max(0.0, min(1.0, r / 1.5)))
                set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.08)
        if tipe != "KACA":
            try:
                m.blend_method = "OPAQUE"
            except Exception:
                pass
        if DETAIL_MATERIAL and tipe != "KACA":
            try:
                kasar_now = b.inputs["Roughness"].default_value
                met_now = b.inputs["Metallic"].default_value
                if tipe == "RANGKA":
                    tambah_detail(m, kasar_now, 0.08, 25, 0.03, 400, 0.5, True)
                elif tipe == "MESIN":
                    tambah_detail(m, kasar_now, 0.16, 30, 0.08, 250, 1.0, True)
                elif tipe == "KARET":
                    tambah_detail(m, kasar_now, 0.10, 30, 0.12, 300, 0.45, False)
                elif tipe == "JOK":
                    tambah_detail(m, kasar_now, 0.10, 30, 0.18, 120, 0.3, False)
                elif tipe == "CAT":
                    tambah_detail(m, kasar_now, 0.04, 20, 0.015, 900, 0.2, True)
                elif mode == "chrome":
                    tambah_detail(m, kasar_now, 0.02, 30, 0.0, 200, 0.1, True)      # chrome: nyaris cermin
                elif mode == "logam":
                    tambah_detail(m, kasar_now, 0.05, 30, 0.0, 200, 0.25, True)     # baja poles (knalpot)
                elif mode == "gelap":
                    tambah_detail(m, kasar_now, 0.08, 30, 0.03, 300, 0.3, False)
                elif met_now >= 0.5:
                    tambah_detail(m, kasar_now, 0.10, 30, 0.03, 300, 0.4, True)     # logam
                else:
                    tambah_detail(m, kasar_now, 0.12, 30, 0.05, 300, 0.5, False)    # plastik/lainnya
            except Exception as e:
                log("detail material gagal (%s): %s" % (m.name, e))
        hitung[tipe] = hitung.get(tipe, 0) + 1
    log("MATERIAL: %s; %d tekstur hilang diganti warna dasar material (tekstur lain dipertahankan)" % (", ".join("%s %d" % (k, v) for k, v in sorted(hitung.items())), gambar_hilang_n))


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
    if PETA == "bengkel" and HDRI_STRENGTH is None:
        kuat = round(kuat * BENGKEL_TERANG, 3)
    target.inputs["Strength"].default_value = kuat
    log("DUNIA : HDRI %s, rotasi Z %d derajat, strength %s" % (env.image.name, math.degrees(rot_z) % 360, kuat))
    if EXPOSURE is not None:
        sc.view_settings.exposure = EXPOSURE


# ---------- 4. lantai, lampu, kamera ----------
def buat_lantai(info):
    for o in [o for o in bpy.data.objects if o.name == "TW_Lantai"]:
        bpy.data.objects.remove(o, do_unlink=True)
    if info is None or (not LANTAI and PETA != "bengkel"):
        return
    me = bpy.data.meshes.new("TW_Lantai")
    s = 60.0
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    me.update()
    o = bpy.data.objects.new("TW_Lantai", me)
    bpy.context.scene.collection.objects.link(o)
    mat = bpy.data.materials.get("TW_Lantai") or bpy.data.materials.new("TW_Lantai")
    mat.use_nodes = True
    b = principled(mat)
    if PETA == "bengkel":
        # 3 cm di bawah lantai bengkel: menahan cahaya dari bawah dan jadi beton di luar tepi lantai (tidak ada lubang gelap)
        o.location = (info["c"].x, info["c"].y, info["lantai"] - 0.03)
        if b is not None:
            b.inputs["Base Color"].default_value = (0.16, 0.155, 0.15, 1.0)
            set_in(b, ["Roughness"], 0.65)
            set_in(b, ["Metallic"], 0.0)
        log("LANTAI : beton di luar tepi lantai bengkel (supaya tidak ada lubang gelap di kamera)")
    else:
        o.location = (info["c"].x, info["c"].y, info["lantai"] - 0.002)
        if b is not None:
            b.inputs["Base Color"].default_value = (LANTAI_WARNA, LANTAI_WARNA, LANTAI_WARNA * 1.05, 1.0)
            set_in(b, ["Roughness"], LANTAI_ROUGHNESS)
            set_in(b, ["Metallic"], 0.0)
            set_in(b, ["Specular", "Specular IOR Level"], 0.6)
        log("LANTAI : lantai studio hitam mengkilap (roughness %.2f)" % LANTAI_ROUGHNESS)
    me.materials.clear()
    me.materials.append(mat)


def tambah_lampu(info):
    for o in [o for o in bpy.data.objects if o.name.startswith("TW_Softbox")]:
        bpy.data.objects.remove(o, do_unlink=True)
    if not STUDIO_LAMPU or info is None:
        return
    d = info["d"]
    s = Vector((-d.y, d.x, 0))
    c = info["c"]
    if PETA == "bengkel":
        cam = bpy.context.scene.camera
        if cam is not None:
            ke_cam = Vector((cam.location.x - c.x, cam.location.y - c.y, 0))
            if ke_cam.length > 0.1:
                ke_cam.normalize()
            else:
                ke_cam = -d
        else:
            ke_cam = -d
        sam = Vector((-ke_cam.y, ke_cam.x, 0))
        z0 = c.z
        daftar = [
            # cahaya hangat dari arah pintu depan (di sisi kamera, agak ke samping)
            ("TW_Softbox_pintu", c + ke_cam * 2.8 + sam * 1.6 + Vector((0, 0, 1.8)), (2.6, 1.8), 380.0, (1.0, 0.84, 0.66)),
            # dua lampu neon langit-langit, putih agak dingin
            ("TW_Softbox_neon1", c + d * 0.7 + Vector((0, 0, 2.75)), (1.4, 0.14), 90.0, (0.92, 0.96, 1.0)),
            ("TW_Softbox_neon2", c - d * 0.7 + Vector((0, 0, 2.75)), (1.4, 0.14), 90.0, (0.92, 0.96, 1.0)),
            # isi bayangan, lembut, dari sisi seberang
            ("TW_Softbox_isi", c - ke_cam * 1.5 - sam * 2.2 + Vector((0, 0, 1.0)), (2.0, 1.0), 110.0, (0.85, 0.92, 1.0)),
        ]
        for nama, pos, (lebar, tinggi), watt, warna in daftar:
            ld = bpy.data.lights.new(nama, "AREA")
            ld.shape = "RECTANGLE"
            ld.size = lebar
            ld.size_y = tinggi
            ld.energy = watt * STUDIO_KUAT
            ld.color = warna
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
        log("STUDIO : cahaya bengkel: 1 lampu hangat dari pintu, 2 neon langit-langit, 1 isi bayangan, kuat x%.2f" % STUDIO_KUAT)
        return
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
        d = info["d"]
        s = Vector((-d.y, d.x, 0))
        asal = Vector((info["c"].x, info["c"].y, info["lantai"] + KAMERA_TINGGI))
        jarak = KAMERA_JARAK
        sudut = KAMERA_SUDUT
        if PETA == "bengkel":
            # cari sudut pandang yang tidak ketabrak tembok/pilar: coba sudut pilihan dulu, lalu geser-geser
            _, b = bvh_peta()
            if b is not None:
                calon = [KAMERA_SUDUT]
                for k in (30, 60, 90, 120, 150, 180):
                    calon += [KAMERA_SUDUT + k, KAMERA_SUDUT - k]
                terbaik = None
                for a_deg in calon:
                    a2 = math.radians(a_deg)
                    ar = d * math.cos(a2) + s * math.sin(a2)
                    bebas = KAMERA_JARAK
                    for dz in (0.0, 0.8, 1.6):
                        r = sinar(b, asal + Vector((0, 0, dz - 0.0)), ar)
                        if r is not None:
                            bebas = min(bebas, r[1] - 0.35)
                    # latar di belakang motor harus tembok bengkel, bukan tepi lantai/ruang kosong
                    ada_latar = sinar(b, asal + Vector((0, 0, 0.8)), -ar) is not None
                    jj = max(1.5, min(KAMERA_JARAK, bebas))
                    skor = jj - (0.0 if ada_latar else 50.0)
                    if terbaik is None or skor > terbaik[2] + 0.01:
                        terbaik = (jj, a_deg, skor)
                    if jj >= KAMERA_JARAK - 0.01 and ada_latar:
                        break
                jarak = max(1.5, min(KAMERA_JARAK, terbaik[0]))
                sudut = terbaik[1]
                log("KAMERA : sudut dipilih %d derajat (bebas tembok %.1f m)" % (sudut, jarak))
        a = math.radians(sudut)
        arah = d * math.cos(a) + s * math.sin(a)
        cam.location = asal + arah * jarak
        lensa = KAMERA_LENSA
        if jarak < KAMERA_JARAK - 0.05:
            lensa = max(24, KAMERA_LENSA * jarak / KAMERA_JARAK)   # lebih dekat -> lensa lebih lebar supaya motor tetap muat
        target = Vector((info["c"].x, info["c"].y, info["lantai"] + info["tinggi"] * 0.42))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = lensa
        cam.data.clip_end = max(cam.data.clip_end, 500)
        log("KAMERA : %.1f m dari motor, sudut %d derajat, tinggi %.2f m, lensa %d mm" % (jarak, sudut, KAMERA_TINGGI, lensa))
    if RENDER_CYCLES:
        try:
            sc.render.engine = "CYCLES"
            if SAMPLES:
                sc.cycles.samples = SAMPLES
            cy = sc.cycles
            for atribut, nilai in (("max_bounces", PANTUL), ("diffuse_bounces", 5), ("glossy_bounces", 8),
                                   ("transmission_bounces", 8), ("transparent_max_bounces", 12), ("volume_bounces", 0),
                                   ("blur_glossy", 1.0), ("caustics_reflective", False), ("caustics_refractive", False),
                                   ("use_adaptive_sampling", True), ("adaptive_threshold", 0.01), ("adaptive_min_samples", 32),
                                   ("sample_clamp_direct", 0.0)):
                try:
                    setattr(cy, atribut, nilai)
                except Exception:
                    pass
            try:
                sc.cycles.film_exposure = 1.0
                sc.render.filter_size = 1.3
            except Exception:
                pass
            for tujuan in (sc.cycles, bpy.context.view_layer.cycles):
                try:
                    tujuan.use_denoising = True
                except Exception:
                    pass
            try:
                sc.cycles.sample_clamp_indirect = 6.0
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
        if GRADING > 0:
            try:
                cb = tambah("CompositorNodeColorBalance", "TW_Grade")
                cb.correction_method = "LIFT_GAMMA_GAIN"
                g = GRADING
                cb.lift = (1.0 - 0.015 * g, 1.0 - 0.005 * g, 1.0 + 0.02 * g)
                cb.gamma = (1.0, 1.0, 1.0)
                cb.gain = (1.0 + 0.05 * g, 1.0 + 0.01 * g, 1.0 - 0.06 * g)
                nt.links.new(arus, cb.inputs["Image"])
                arus = cb.outputs["Image"]
            except Exception as e:
                log("GRADING gagal: %s" % e)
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
    for fn in (atur_peta, tweak_material, tweak_peta_material):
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
