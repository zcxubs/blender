# tweak_scene.py - bikin scene mobil lebih real (Blender 2.80 sampai 4.x)
# Cara pakai: tab Scripting > Text > New > tempel ini > Run Script.
# Aman dijalankan berulang (hasil sama). Mau batal: Ctrl+Z, atau jangan di-Save.
import bpy
import math

# ===== PENGATURAN (ubah angka di sini, lalu Run lagi) =====
CAT_ROUGHNESS = 0.30        # makin kecil makin mengkilap
CAT_CLEARCOAT = 1.0         # lapisan pernis cat
KACA_PUCAT = 0.6            # 0 = warna asli, 1 = bening putih (khusus kaca jendela)
EXPOSURE = 0.4              # terang/gelap keseluruhan (None = jangan diubah)
LOOK = "Medium Contrast"    # None = jangan diubah
HDRI_ROTASI_Z = None        # derajat, misal 90 / 180 / 270 buat muter arah matahari
HDRI_STRENGTH = None        # misal 1.5; None = jangan diubah
TANAH_TILE = 6.0            # makin besar butiran aspal makin halus/kecil
TANAH_ROUGHNESS = 0.85      # dipakai kalau roughness tanah bukan dari tekstur
DOF_FSTOP = None            # misal 2.8 buat latar blur; None = mati/tidak diubah

CAT_KEYS = ("paint", "carpaint", "body", "exterior")
CAT_EXCLUDE = ("interior", "inner", "seat", "belt", "trim", "glass", "black", "metal", "rim")
KACA_KEYS = ("glass", "window", "windshield", "windscreen", "kaca", "glas")
JENDELA_KEYS = ("window", "windshield", "windscreen", "kaca")
KACA_EXCLUDE = ("frame", "trim", "rubber", "seal", "chrome", "black", "molding",
               "edge", "dot")
TANAH_KEYS = ("asphalt", "aspal", "road", "street", "ground", "tarmac",
              "pavement", "floor", "concrete", "gravel", "sidewalk",
              "cobble", "parking", "asfalto", "calada")
TANAH_EXTRA = []            # tambah nama material tanah di sini, misal ["Material.012"]
TANAH_AUTO = False          # True = material berpermukaan terbesar di collection street dianggap tanah
STREET_KEYS = ("street", "road", "ground")   # kata di nama collection tanah/jalan

LAPORAN = []


def log(s):
    LAPORAN.append(s)
    print(s)


def has(name, keys):
    n = name.lower()
    return any(k in n for k in keys)


def principled(mat):
    if not mat or not mat.use_nodes or not mat.node_tree:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    return None


def set_in(bsdf, names, value):
    for nm in names:
        s = bsdf.inputs.get(nm)
        if s is not None:
            if not s.is_linked:
                s.default_value = value
            return True
    return False


def get_in(bsdf, names):
    for nm in names:
        s = bsdf.inputs.get(nm)
        if s is not None and not s.is_linked:
            return s.default_value
    return None


def tweak_cat(mat, b):
    r = get_in(b, ["Roughness"])
    if r is not None and r > CAT_ROUGHNESS:
        set_in(b, ["Roughness"], CAT_ROUGHNESS)
    set_in(b, ["Clearcoat", "Coat Weight"], CAT_CLEARCOAT)
    set_in(b, ["Clearcoat Roughness", "Coat Roughness"], 0.03)
    log("CAT   : " + mat.name)


def tweak_kaca(mat, b):
    set_in(b, ["Transmission", "Transmission Weight"], 1.0)
    set_in(b, ["Roughness"], 0.0)
    set_in(b, ["IOR"], 1.45)
    set_in(b, ["Alpha"], 1.0)
    if has(mat.name, JENDELA_KEYS):
        c = b.inputs["Base Color"]
        if not c.is_linked:
            v = c.default_value
            c.default_value = tuple(x + (1.0 - x) * KACA_PUCAT for x in v[:3]) + (1.0,)
    log("KACA  : " + mat.name)


def mapping_scale(node, val):
    s = node.inputs.get("Scale")
    if s is not None:          # Blender 2.81+
        s.default_value = (val, val, val)
    else:                      # Blender 2.80
        node.scale = (val, val, val)


def tweak_tanah(mat, b):
    nt = mat.node_tree
    n_img = 0
    for n in list(nt.nodes):
        if n.type != "TEX_IMAGE":
            continue
        n_img += 1
        n.extension = "REPEAT"
        vec = n.inputs["Vector"]
        mp = vec.links[0].from_node if vec.is_linked else None
        if mp is not None and mp.name.startswith("TW_Mapping"):
            mapping_scale(mp, TANAH_TILE)
            continue
        src = vec.links[0].from_socket if vec.is_linked else None
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.name = mp.label = "TW_Mapping_" + n.name
        mp.location = (n.location.x - 220, n.location.y)
        if src is None:
            tc = nt.nodes.new("ShaderNodeTexCoord")
            tc.name = "TW_TexCoord_" + n.name
            tc.location = (mp.location.x - 220, mp.location.y)
            src = tc.outputs["UV"]
        mapping_scale(mp, TANAH_TILE)
        nt.links.new(src, mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], vec)
    if b is not None:
        r = get_in(b, ["Roughness"])
        if r is not None and r < TANAH_ROUGHNESS:
            set_in(b, ["Roughness"], TANAH_ROUGHNESS)
    log("TANAH : %s (%d tekstur gambar, tile x%s%s)" % (
        mat.name, n_img, TANAH_TILE, "" if b is not None else ", tanpa Principled"))


def area_street():
    """Luas permukaan per material, hanya objek di collection 'street'."""
    acc = {}
    for o in bpy.context.scene.objects:
        if o.type != "MESH":
            continue
        if not any(has(c.name, STREET_KEYS) for c in o.users_collection):
            continue
        sc = o.matrix_world.to_scale()
        f = (sc.x * sc.y + sc.y * sc.z + sc.x * sc.z) / 3.0
        mats = [sl.material for sl in o.material_slots]
        for p in o.data.polygons:
            if p.material_index < len(mats) and mats[p.material_index]:
                nm = mats[p.material_index].name
                acc[nm] = acc.get(nm, 0.0) + p.area * f
    return sorted(acc.items(), key=lambda kv: -kv[1])


def tweak_materials():
    pilih = set()
    for o in bpy.context.selected_objects:
        for s in o.material_slots:
            if s.material:
                pilih.add(s.material.name)
    lain = []
    ranking = area_street()
    if ranking:
        log("LUAS PERMUKAAN di collection street (terbesar dulu):")
        for nm, a in ranking[:8]:
            m = bpy.data.materials.get(nm)
            tipe = "tanpa nodes"
            if m is not None and m.use_nodes and m.node_tree:
                tipe = ",".join(sorted({n.type for n in m.node_tree.nodes
                                        if n.type not in ("OUTPUT_MATERIAL",)}))
            log("   %-22s %9.1f  [%s]" % (nm, a, tipe))
        if TANAH_AUTO:
            pilih.add(ranking[0][0])
    for mat in bpy.data.materials:
        if not (mat.use_nodes and mat.node_tree):
            continue
        b = principled(mat)
        n = mat.name
        tanah = has(n, TANAH_KEYS) or n in TANAH_EXTRA or n in pilih
        if b is not None and has(n, KACA_KEYS) and not has(n, KACA_EXCLUDE):
            tweak_kaca(mat, b)
        elif b is not None and has(n, CAT_KEYS) and not has(n, CAT_EXCLUDE):
            tweak_cat(mat, b)
        elif tanah:
            tweak_tanah(mat, b)
        else:
            lain.append(n)
    if lain:
        log("TIDAK DIKENALI (%d), tidak disentuh:" % len(lain))
        for nm in lain:
            log("   - " + nm)
        log("  -> kalau ada yang cat/tanah, klik objeknya di Outliner lalu Run lagi,"
            " atau tulis namanya di TANAH_EXTRA / CAT_KEYS.")


def tweak_render():
    sc = bpy.context.scene
    vs = sc.view_settings
    if EXPOSURE is not None:
        vs.exposure = EXPOSURE
        log("EXPOSURE: %s" % EXPOSURE)
    if LOOK:
        try:
            items = [i.identifier for i in vs.bl_rna.properties["look"].enum_items]
            pick = [i for i in items if LOOK.lower() in i.lower()]
            pick.sort(key=len)
            if pick:
                vs.look = pick[0]
                log("LOOK  : " + pick[0])
            else:
                log("LOOK '%s' tidak ada. Pilihan di Blender ini: %s" % (LOOK, ", ".join(items)))
        except Exception as e:
            log("LOOK gagal: %s" % e)


def tweak_hdri():
    w = bpy.context.scene.world
    if not w or not w.use_nodes:
        return
    nt = w.node_tree
    for env in [n for n in nt.nodes if n.type == "TEX_ENVIRONMENT"]:
        if HDRI_ROTASI_Z is not None:
            vec = env.inputs["Vector"]
            mp = vec.links[0].from_node if vec.is_linked else None
            if mp is None or mp.type != "MAPPING":
                mp = nt.nodes.new("ShaderNodeMapping")
                mp.name = "TW_HDRI_Mapping"
                mp.location = (env.location.x - 220, env.location.y)
                tc = nt.nodes.new("ShaderNodeTexCoord")
                tc.name = "TW_HDRI_TexCoord"
                tc.location = (mp.location.x - 220, mp.location.y)
                nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
                nt.links.new(mp.outputs["Vector"], vec)
            rot = (0.0, 0.0, math.radians(HDRI_ROTASI_Z))
            r = mp.inputs.get("Rotation")
            if r is not None:
                r.default_value = rot
            else:
                mp.rotation = rot
            log("HDRI rotasi Z: %s derajat" % HDRI_ROTASI_Z)
        if HDRI_STRENGTH is not None:
            for l in env.outputs["Color"].links:
                if l.to_node.type == "BACKGROUND":
                    l.to_node.inputs["Strength"].default_value = HDRI_STRENGTH
                    log("HDRI strength: %s" % HDRI_STRENGTH)


def tweak_dof():
    cam = bpy.context.scene.camera
    if DOF_FSTOP is None or cam is None:
        return
    cam_d = cam.data
    mobil = [o for o in bpy.context.scene.objects
             if o.type == "MESH" and has(o.name + " " + " ".join(c.name for c in o.users_collection),
                                         ("porsche", "911"))]
    if not mobil:
        log("DOF dilewati: objek 'porsche/911' tidak ketemu")
        return
    from mathutils import Vector
    pts = [o.matrix_world @ Vector(c) for o in mobil for c in o.bound_box]
    pusat = sum(pts, Vector()) / len(pts)
    jarak = (cam.matrix_world.translation - pusat).length
    cam_d.dof.use_dof = True
    cam_d.dof.focus_object = None
    cam_d.dof.focus_distance = jarak
    cam_d.dof.aperture_fstop = DOF_FSTOP
    log("DOF: f/%s fokus %.1f m" % (DOF_FSTOP, jarak))


def main():
    del LAPORAN[:]
    tweak_materials()
    tweak_render()
    try:
        tweak_hdri()
    except Exception as e:
        log("HDRI gagal: %s" % e)
    try:
        tweak_dof()
    except Exception as e:
        log("DOF gagal: %s" % e)
    t = bpy.data.texts.get("hasil_tweak") or bpy.data.texts.new("hasil_tweak")
    t.clear()
    t.write("\n".join(LAPORAN) + "\n")
    log("Selesai. Detail ada di Text 'hasil_tweak' dan System Console.")


main()
