"""Ubah model 3D (glb/fbx/obj/dae/...) menjadi satu file .blend. Jalan DI DALAM Blender (background):

    blender -b --python render/convert_job.py -- --plan work/plan.json --out out

plan.json dibuat oleh render/fetch_model.py. Hasil: <out>/<name>.blend dan <out>/info.json.
Kompatibel Blender 2.80 (Python 3.7) sampai versi baru: operator impor dicoba berurutan sesuai yang tersedia.
"""
import json
import os
import sys
import traceback

import bpy

# Operator impor per ekstensi, dicoba berurutan; yang pertama tersedia di versi Blender ini dipakai.
IMPORTERS = {
    ".glb": [("import_scene", "gltf")],
    ".gltf": [("import_scene", "gltf")],
    ".fbx": [("import_scene", "fbx"), ("wm", "fbx_import")],
    ".obj": [("wm", "obj_import"), ("import_scene", "obj")],
    ".dae": [("wm", "collada_import")],
    ".3ds": [("import_scene", "autodesk_3ds"), ("import_scene", "max3ds")],
    ".ply": [("wm", "ply_import"), ("import_mesh", "ply")],
    ".stl": [("wm", "stl_import"), ("import_mesh", "stl")],
    ".x3d": [("import_scene", "x3d")],
    ".wrl": [("import_scene", "x3d")],
    ".abc": [("wm", "alembic_import")],
    ".usd": [("wm", "usd_import")],
    ".usda": [("wm", "usd_import")],
    ".usdc": [("wm", "usd_import")],
    ".usdz": [("wm", "usd_import")],
}
# Add-on bawaan yang perlu dinyalakan (id berbeda antar versi; yang tidak ada diabaikan).
BUILTIN_ADDONS = ("io_scene_gltf2", "io_scene_fbx", "io_scene_obj", "io_scene_3ds", "io_scene_x3d",
                  "io_mesh_ply", "io_mesh_stl")


def log(*args):
    print("[convert]", *args, flush=True)


def get_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {"plan": None, "out": None}
    for i, a in enumerate(argv):
        if a in ("--plan", "--out") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
    if not opts["plan"] or not opts["out"]:
        raise SystemExit("pakai: --plan plan.json --out folder")
    return opts


def enable_addon(name):
    import addon_utils
    try:
        addon_utils.enable(name, default_set=False)
        return True
    except Exception as exc:
        log("add-on %s tidak bisa dinyalakan: %s" % (name, exc))
        return False


def find_op(module, name):
    """Operator bpy.ops.<module>.<name> kalau ada di versi ini, kalau tidak None."""
    try:
        fn = getattr(getattr(bpy.ops, module), name)
        fn.get_rna_type()
        return fn
    except Exception:
        return None


EXTRA_WARNINGS = []


_PATCHED = []


def patch_gltf_alpha():
    """Blender 2.80: importer glTF bawaan error ("'NoneType' object has no attribute 'nodes'") pada material
    yang node_tree-nya belum ada (mis. normal map / alpha dipasang sebelum node dibuat). Sebelum tiap langkah
    material, pastikan use_nodes menyala; kalau langkah alpha tetap gagal, lewati supaya model tetap masuk."""
    if _PATCHED:        # sudah dipasang (konversi banyak model)
        return
    try:
        import importlib
        import inspect
        import pkgutil
        pkg = importlib.import_module("io_scene_gltf2.blender.imp")
    except Exception:
        return

    def ensure(gltf, material_idx, vertex_color):
        try:
            pym = gltf.data.materials[material_idx]
            mat = bpy.data.materials.get(pym.blender_material.get(vertex_color))
            if mat is not None and mat.node_tree is None:
                mat.use_nodes = True
        except Exception:
            pass

    def wrap(func, tolerant, sig):
        def inner(*args, **kwargs):
            try:
                bound = sig.bind(*args, **kwargs)
                bound.apply_defaults()
                ensure(bound.arguments["gltf"], bound.arguments["material_idx"], bound.arguments.get("vertex_color"))
            except Exception:
                pass
            try:
                result = func(*args, **kwargs)
            except Exception as exc:
                if not tolerant:
                    raise
                msg = "Langkah material %s dilewati (%s)" % (func.__name__, exc)
                if msg not in EXTRA_WARNINGS and len(EXTRA_WARNINGS) < 10:
                    EXTRA_WARNINGS.append(msg)
                return None
            try:        # setelah langkah selesai: material harus punya node_tree untuk langkah berikutnya
                ensure(bound.arguments["gltf"], bound.arguments["material_idx"], bound.arguments.get("vertex_color"))
            except Exception:
                pass
            return result
        inner.__name__ = func.__name__
        return inner

    wrapped = 0
    for info in pkgutil.iter_modules(pkg.__path__):
        if not info.name.startswith("gltf2_blender_") or not any(
                k in info.name for k in ("material", "map_", "pbr", "KHR_materials")):
            continue
        try:
            mod = importlib.import_module("%s.%s" % (pkg.__name__, info.name))
        except Exception:
            continue
        for cls in [v for v in vars(mod).values() if inspect.isclass(v) and v.__module__ == mod.__name__]:
            for name, raw in list(vars(cls).items()):
                if not isinstance(raw, staticmethod):
                    continue
                func = raw.__func__
                try:
                    sig = inspect.signature(func)
                except (TypeError, ValueError):
                    continue
                if "gltf" in sig.parameters and "material_idx" in sig.parameters:
                    # semua langkah material toleran: lebih baik model masuk dengan material sederhana
                    # daripada seluruh konversi gagal
                    setattr(cls, name, staticmethod(wrap(func, True, sig)))
                    wrapped += 1
    _PATCHED.append(True)
    log("patch material glTF dipasang pada %d fungsi" % wrapped)


def log_gltf_materials(path):
    """Diagnostik: ringkasan material di file glTF/GLB (ekstensi yang dipakai, key pbr) ke log."""
    try:
        import struct
        with open(path, "rb") as fh:
            head = fh.read(12)
            if head[:4] == b"glTF":
                length, kind = struct.unpack("<II", fh.read(8))
                doc = json.loads(fh.read(length).decode("utf-8"))
            else:
                fh.seek(0)
                doc = json.loads(fh.read().decode("utf-8"))
        log("glTF extensionsUsed:", doc.get("extensionsUsed"), "| extensionsRequired:", doc.get("extensionsRequired"))
        for i, m in enumerate(doc.get("materials", [])[:60]):
            pbr = m.get("pbrMetallicRoughness")
            log("  mat[%d] %s pbr=%s ext=%s alpha=%s extra=%s" % (
                i, m.get("name"), (sorted(pbr) if pbr is not None else None),
                {k: sorted(v) if isinstance(v, dict) else v for k, v in (m.get("extensions") or {}).items()},
                m.get("alphaMode"), [k for k in m if k not in ("name", "pbrMetallicRoughness", "extensions", "alphaMode", "doubleSided")]))
    except Exception as exc:
        log("ringkasan glTF gagal:", exc)


def strip_gltf_material_extensions(path, out_dir):
    """Importer glTF Blender 2.80 salah jalur untuk material yang punya ekstensi apa pun (clearcoat, transmission,
    specular...): warna dan tekstur dasar nggak terpasang. Buat salinan glTF tanpa ekstensi material dan kembalikan
    nilai ekstensinya supaya bisa dipasang manual ke Principled BSDF setelah impor.
    Return (path_baru, {nama_material: {ekstensi: nilai}})."""
    import struct
    with open(path, "rb") as fh:
        raw = fh.read()
    glb = raw[:4] == b"glTF"
    if glb:
        total = struct.unpack("<I", raw[8:12])[0]
        jlen, jtype = struct.unpack("<II", raw[12:20])
        doc = json.loads(raw[20:20 + jlen].decode("utf-8"))
        rest = raw[20 + jlen:total]
    else:
        doc = json.loads(raw.decode("utf-8"))
    removed = {}
    for m in doc.get("materials", []):
        exts = m.get("extensions")
        if not exts:
            continue
        keep = {k: v for k, v in exts.items() if k == "KHR_materials_pbrSpecularGlossiness"}
        drop = {k: v for k, v in exts.items() if k not in keep}
        if drop:
            removed[m.get("name", "")] = drop
            if keep:
                m["extensions"] = keep
            else:
                del m["extensions"]
    if not removed:
        return path, {}
    # tulis di folder yang sama supaya .bin/gambar relatif (uri) tetap ketemu
    out = os.path.join(os.path.dirname(path), "_fixed_" + os.path.basename(path))
    body = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    if glb:
        body += b" " * ((4 - len(body) % 4) % 4)
        data = struct.pack("<II", len(body), jtype) + body + rest
        data = b"glTF" + struct.pack("<II", 2, 12 + len(data)) + data
    else:
        data = body
    with open(out, "wb") as fh:
        fh.write(data)
    log("ekstensi material dilepas dari %d material (dipasang manual setelah impor)" % len(removed))
    return out, removed


def apply_gltf_extension_values(removed):
    """Pasang nilai clearcoat / transmission / specular ke Principled BSDF Blender 2.80."""
    done = 0
    for name, exts in removed.items():
        mat = bpy.data.materials.get(name)
        if mat is None or mat.node_tree is None:
            continue
        pr = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if pr is None:
            continue

        def put(socket, value):
            try:
                pr.inputs[socket].default_value = float(value)
            except Exception:
                pass
        cc = exts.get("KHR_materials_clearcoat")
        if cc:
            put("Clearcoat", cc.get("clearcoatFactor", 0.0))
            put("Clearcoat Roughness", cc.get("clearcoatRoughnessFactor", 0.0))
        tr = exts.get("KHR_materials_transmission")
        if tr:
            put("Transmission", tr.get("transmissionFactor", 0.0))
        sp = exts.get("KHR_materials_specular")
        if sp and "specularFactor" in sp:
            put("Specular", 0.5 * float(sp["specularFactor"]))
        done += 1
    if done:
        log("nilai ekstensi material dipasang pada %d material" % done)


def import_single(path, ext, work_dir=None):
    removed = {}
    if ext in (".glb", ".gltf"):
        log_gltf_materials(path)
        if bpy.app.version < (3, 0, 0) or os.environ.get("CONVERT_FORCE_STRIP"):
            try:
                path, removed = strip_gltf_material_extensions(path, None)
            except Exception as exc:
                log("gagal melepas ekstensi material, impor apa adanya:", exc)
        patch_gltf_alpha()
    for module, name in IMPORTERS.get(ext, []):
        fn = find_op(module, name)
        if fn is not None:
            log("impor %s dengan bpy.ops.%s.%s" % (os.path.basename(path), module, name))
            result = fn(filepath=path)
            if "FINISHED" not in result:
                raise RuntimeError("impor gagal (%s)" % ",".join(result))
            if removed:
                apply_gltf_extension_values(removed)
            return "%s.%s" % (module, name)
    raise RuntimeError("Blender %s tidak punya importer untuk %s" % (bpy.app.version_string, ext))


def import_dff(plan, root):
    """GTA RenderWare lewat add-on DragonFF: semua .txd dan .dff dalam satu folder, txd dulu."""
    if not enable_addon("DragonFF"):
        raise RuntimeError("add-on DragonFF nggak bisa dinyalakan di Blender %s (lihat log)" % bpy.app.version_string)
    fn = find_op("import_scene", "dff")
    if fn is None:
        raise RuntimeError("DragonFF aktif tapi operator import_scene.dff tidak ditemukan")
    folder = os.path.join(root, plan["dff_dir"])
    names = sorted(plan["txd"]) + sorted(plan["dff"])
    log("impor DFF: %d dff, %d txd" % (len(plan["dff"]), len(plan["txd"])))
    result = fn(filepath=os.path.join(folder, names[0]), directory=folder + os.sep,
                files=[{"name": n} for n in names], txd_pack=True, txd_apply_to_objects=True)
    if "FINISHED" not in result:
        raise RuntimeError("impor DFF gagal (%s)" % ",".join(result))
    link_loose_images(folder)
    return "DragonFF import_scene.dff"


def link_loose_images(folder):
    """Gambar tekstur lepas (tanpa .txd): cocokkan nama tanpa peduli huruf besar/kecil atau ekstensi."""
    files = {}
    for n in os.listdir(folder):
        if n.lower().endswith((".png", ".jpg", ".jpeg", ".tga", ".bmp", ".dds")):
            files.setdefault(n.lower(), n)
            files.setdefault(os.path.splitext(n)[0].lower(), n)
    fixed = 0
    for img in bpy.data.images:
        if img.source != "FILE" or img.packed_file:
            continue
        cur = bpy.path.abspath(img.filepath) if img.filepath else ""
        if cur and os.path.isfile(cur):
            continue
        key = os.path.basename((img.filepath or img.name).replace("\\", "/")).lower()
        hit = files.get(key) or files.get(os.path.splitext(key)[0])
        if hit:
            img.filepath = os.path.join(folder, hit)
            try:
                img.reload()
                fixed += 1
            except Exception:
                pass
    if fixed:
        log("tekstur lepas dicocokkan: %d" % fixed)


def pack_everything():
    try:
        bpy.ops.file.pack_all()
    except Exception:
        for img in bpy.data.images:     # cadangan: bungkus satu per satu, yang gagal dilewati
            if img.source == "FILE" and not img.packed_file:
                try:
                    img.pack()
                except Exception:
                    pass


def unpacked_images():
    out = []
    for img in bpy.data.images:
        if img.name in ("Render Result", "Viewer Node") or img.source == "GENERATED":
            continue
        if img.source == "FILE" and not img.packed_file:
            out.append(img.filepath or img.name)
    return out


def import_item(plan, root):
    if plan["kind"] == "dff":
        return import_dff(plan, root)
    return import_single(os.path.join(root, plan["main"]), plan["ext"])


def import_multi(plan, root, info):
    """Beberapa model dalam satu scene: tiap model masuk collection sendiri (nama = nama model)."""
    ok, importers = 0, []
    for item in plan["items"]:
        sub_path = os.path.join(root, item["plan"])
        with open(sub_path) as fh:
            sub = json.load(fh)
        sub_root = os.path.dirname(os.path.abspath(sub_path))
        before = set(o.name for o in bpy.data.objects)
        cols_before = set(c.name for c in bpy.data.collections)
        col = bpy.data.collections.new(item["label"])
        bpy.context.scene.collection.children.link(col)
        bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection.children[col.name]
        try:
            importers.append(import_item(sub, sub_root))
            added = [o for o in bpy.data.objects if o.name not in before]
            for o in added:     # importer tertentu menaruh objek di collection lain: pindahkan ke collection model ini
                if o.name not in col.objects:
                    for c in list(o.users_collection):
                        c.objects.unlink(o)
                    col.objects.link(o)
            for c in [c for c in bpy.data.collections if c.name not in cols_before and c != col]:
                if not c.objects and not c.children:     # collection kosong bawaan importer
                    bpy.data.collections.remove(c)
            if not added:
                raise RuntimeError("tidak ada objek yang masuk")
            ok += 1
            log("model '%s': %d objek" % (item["label"], len(added)))
        except Exception as exc:
            traceback.print_exc()
            info["warnings"].append("Model '%s' gagal diimpor dan dilewati: %s" % (item["label"], exc))
            bpy.data.collections.remove(col)
        finally:
            bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection
    if not ok:
        raise RuntimeError("semua model gagal diimpor")
    return ", ".join(sorted(set(importers)))


def pasang_hdri(path):
    """Environment Texture -> Background -> World Output; gambar HDRI dibungkus ke .blend supaya ikut terbawa ke HP."""
    sc = bpy.context.scene
    world = sc.world or bpy.data.worlds.new("World")
    sc.world = world
    world.use_nodes = True
    nt = world.node_tree
    out = next((n for n in nt.nodes if n.type == "OUTPUT_WORLD"), None) or nt.nodes.new("ShaderNodeOutputWorld")
    bg = next((n for n in nt.nodes if n.type == "BACKGROUND"), None) or nt.nodes.new("ShaderNodeBackground")
    for n in [n for n in nt.nodes if n.type == "TEX_ENVIRONMENT"]:
        nt.nodes.remove(n)
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.name = "HDRI"
    env.image = bpy.data.images.load(path)
    env.image.pack()
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    log("HDRI terpasang di World:", os.path.basename(path), "%dx%d" % tuple(env.image.size))


def main():
    opts = get_args()
    with open(opts["plan"]) as fh:
        plan = json.load(fh)
    root = os.path.dirname(os.path.abspath(opts["plan"]))
    os.makedirs(opts["out"], exist_ok=True)
    out_name = plan["name"] + ".blend"
    out_path = os.path.join(opts["out"], out_name)
    info = {"ok": False, "name": out_name, "blender": bpy.app.version_string, "main": plan.get("main", ""),
            "importer": "", "warnings": list(plan.get("warnings", []))}
    try:
        bpy.ops.wm.read_factory_settings(use_empty=False)   # scene bawaan Blender (Cube, Light, Camera) + model baru
        default_objs = set(o.name for o in bpy.data.objects)
        default_mats = set(m.name for m in bpy.data.materials)
        for addon in BUILTIN_ADDONS:
            enable_addon(addon)
        if plan["kind"] == "multi":
            info["importer"] = import_multi(plan, root, info)
        else:
            info["importer"] = import_item(plan, root)

        if plan.get("hdri"):
            try:
                pasang_hdri(os.path.join(root, plan["hdri"]))
            except Exception as exc:
                info["warnings"].append("HDRI gagal dipasang: %s" % exc)
        pack_everything()
        info["warnings"] += EXTRA_WARNINGS
        info["warnings"] += ["Tekstur tidak ikut terbungkus: %s" % p for p in unpacked_images()[:10]]
        new_objs = [o for o in bpy.data.objects if o.name not in default_objs]
        meshes = [o for o in new_objs if o.type == "MESH"]
        info.update(objects=len(new_objs), meshes=len(meshes),
                    polys=sum(len(o.data.polygons) for o in meshes),
                    materials=len([m for m in bpy.data.materials if m.name not in default_mats]),
                    images=len([i for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")]))
        if not new_objs:
            raise RuntimeError("impor selesai tapi tidak ada objek yang masuk")
        bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True)
        info["size"] = os.path.getsize(out_path)
        info["ok"] = True
    except Exception as exc:
        info["error"] = "%s: %s" % (type(exc).__name__, exc)
        traceback.print_exc()
    finally:
        with open(os.path.join(opts["out"], "info.json"), "w") as fh:
            json.dump(info, fh, indent=1)
    log("selesai:", json.dumps({k: v for k, v in info.items() if k != "warnings"}))
    sys.exit(0 if info["ok"] else 1)


main()
