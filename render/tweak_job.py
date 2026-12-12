"""Pasang script tweak (.py) ke file .blend yang sudah jadi. Jalan DI DALAM Blender (background):

    blender -b --factory-startup --python render/tweak_job.py -- --blend src.blend --script tweaks/x.py --out out
        [--set "KEY=VAL;KEY=VAL"]

Urutan: buka .blend -> timpa nilai parameter di script (--set, opsional) -> jalankan script -> simpan
<nama>_tweak.blend dan info.json di folder --out. (HDRI dipasang saat konversi, lewat link .hdr/.exr.)
Kompatibel Blender 2.80 (Python 3.7) sampai versi baru.
"""
import json
import os
import re
import sys
import traceback

import bpy


def log(*args):
    print("[tweak]", *args, flush=True)


def get_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {"blend": None, "script": None, "out": None, "set": ""}
    for i, a in enumerate(argv):
        if a.startswith("--") and a[2:] in opts and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
    if not opts["blend"] or not opts["script"] or not opts["out"]:
        raise SystemExit("pakai: --blend x.blend --script x.py --out folder [--set K=V;K=V]")
    return opts


def timpa_parameter(src, pairs):
    """Ganti baris 'KEY = ...' di bagian atas script. Mengembalikan (src baru, daftar peringatan)."""
    warn = []
    for pair in [p for p in pairs.split(";") if p.strip()]:
        key, _, val = pair.partition("=")
        key, val = key.strip(), val.strip()
        new, n = re.subn(r"^%s[ \t]*=.*$" % re.escape(key), lambda m: "%s = %s" % (key, val), src, count=1, flags=re.M)
        if n:
            src = new
            log("parameter %s = %s" % (key, val))
        else:
            warn.append("Parameter %s tidak ada di script, dilewati" % key)
    return src, warn


def main():
    opts = get_args()
    os.makedirs(opts["out"], exist_ok=True)
    stem = os.path.splitext(os.path.basename(opts["blend"]))[0]
    out_name = (stem if stem.endswith("_tweak") else stem + "_tweak") + ".blend"
    out_path = os.path.join(opts["out"], out_name)
    info = {"ok": False, "name": out_name, "blender": bpy.app.version_string, "importer": "tweak",
            "main": os.path.basename(opts["script"]), "warnings": []}
    try:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(opts["blend"]))
        log("dibuka:", os.path.basename(opts["blend"]))
        with open(opts["script"], encoding="utf-8") as fh:
            src = fh.read()
        src, warn = timpa_parameter(src, opts["set"])
        info["warnings"] += warn
        exec(compile(src, opts["script"], "exec"), {"__name__": "__main__", "__file__": os.path.abspath(opts["script"])})

        txt = bpy.data.texts.get("hasil_tweak")
        if txt:
            lines = txt.as_string().splitlines()
            print("\n".join("[hasil_tweak] " + l for l in lines), flush=True)
            for l in lines:
                if re.search(r"gagal|tidak ketemu|tidak ada tempat|tidak terdeteksi", l, re.I):
                    info["warnings"].append(l.strip()[:180])
        else:
            info["warnings"].append("Script selesai tapi tidak menulis laporan 'hasil_tweak'")

        meshes = [o for o in bpy.data.objects if o.type == "MESH"]
        info.update(objects=len(bpy.data.objects), meshes=len(meshes),
                    polys=sum(len(o.data.polygons) for o in meshes), materials=len(bpy.data.materials),
                    images=len([i for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")]))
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
