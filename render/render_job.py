"""Dijalankan DI DALAM Blender (headless) oleh workflow render. Kompatibel Blender 2.80 sampai 4.x.

    blender -b scene.blend --python-exit-code 1 --python render/render_job.py -- \
        --out DIR --mode still|animation --frames "" --samples 32 --percent 50 --engine keep|cycles|eevee

Semua setting render dibaca dari file .blend; hanya hal berikut yang kita timpa:
- device Cycles dipaksa CPU (runner tanpa GPU), tile kecil untuk Blender < 3.0
- lokasi output dan format (PNG), karena path di file milik HP/Windows
- opsional: engine, samples, persen resolusi, rentang frame
Hasil ringkasan ditulis ke DIR/info.json (dibaca post_process.py).
"""
import json
import os
import re
import sys
import time
import traceback

import bpy

ENGINES = {"cycles": "CYCLES", "eevee": "BLENDER_EEVEE"}


def parse_args(argv=None):
    argv = list(sys.argv if argv is None else argv)
    argv = argv[argv.index("--") + 1:] if "--" in argv else []
    opts = {"out": "/tmp/render_out", "mode": "still", "frames": "", "samples": "", "percent": "", "engine": "keep"}
    it = iter(argv)
    for key in it:
        if key.startswith("--") and key[2:] in opts:
            opts[key[2:]] = next(it, "")
    return opts


def parse_frames(spec, scene, mode):
    spec = (spec or "").strip()
    if mode == "still":
        n = int(spec) if spec.isdigit() else scene.frame_current
        return n, n
    m = re.match(r"^(\d+)-(\d+)$", spec)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return min(a, b), max(a, b)
    if spec.isdigit():
        return int(spec), int(spec)
    return scene.frame_start, scene.frame_end


def preflight():
    """Peringatan untuk file yang hilang / tidak bisa dibungkus ke dalam .blend."""
    warnings = []
    for img in bpy.data.images:
        if img.name in ("Render Result", "Viewer Node") or img.source == "GENERATED":
            continue
        if getattr(img, "packed_file", None):
            continue
        path = img.filepath
        if not path:
            continue
        if img.source in ("MOVIE", "SEQUENCE") or not os.path.exists(bpy.path.abspath(path)):
            warnings.append("Gambar/video tidak ditemukan: %s" % path)
    for lib in bpy.data.libraries:
        if not os.path.exists(bpy.path.abspath(lib.filepath)):
            warnings.append("File link (library) hilang: %s" % lib.filepath)
    for clip in bpy.data.movieclips:
        if not os.path.exists(bpy.path.abspath(clip.filepath)):
            warnings.append("Movie clip hilang: %s" % clip.filepath)
    return warnings[:20]


def apply_overrides(scene, opts):
    notes = []
    if opts["engine"] in ENGINES:
        scene.render.engine = ENGINES[opts["engine"]]
        notes.append("engine -> %s" % scene.render.engine)
    engine = scene.render.engine

    if engine == "CYCLES":
        scene.cycles.device = "CPU"
        if bpy.app.version < (3, 0, 0) and hasattr(scene.render, "tile_x"):
            scene.render.tile_x = 32
            scene.render.tile_y = 32
            notes.append("tile 32 (CPU)")

    if opts["samples"].isdigit() and int(opts["samples"]) > 0:
        n = int(opts["samples"])
        if engine == "CYCLES":
            scene.cycles.samples = n
        elif engine == "BLENDER_EEVEE":
            scene.eevee.taa_render_samples = n
        else:
            n = None
        if n:
            notes.append("samples -> %d" % n)

    if opts["percent"].isdigit() and 1 <= int(opts["percent"]) <= 1000:
        scene.render.resolution_percentage = int(opts["percent"])
        notes.append("resolusi -> %s%%" % opts["percent"])

    img = scene.render.image_settings
    img.file_format = "PNG"
    img.color_mode = "RGBA" if scene.render.film_transparent else "RGB"
    img.color_depth = "8"
    return notes


def current_samples(scene):
    if scene.render.engine == "CYCLES":
        return scene.cycles.samples
    if scene.render.engine == "BLENDER_EEVEE":
        return scene.eevee.taa_render_samples
    return None


def main():
    opts = parse_args()
    out = opts["out"]
    os.makedirs(out, exist_ok=True)
    info = {"ok": False, "mode": opts["mode"], "warnings": [], "blender": bpy.app.version_string}
    started = time.time()
    try:
        scene = bpy.context.scene
        if scene.camera is None:
            raise RuntimeError("Scene nggak punya kamera aktif (Scene Properties -> Camera).")
        info["warnings"] = preflight()
        info["notes"] = apply_overrides(scene, opts)
        first, last = parse_frames(opts["frames"], scene, opts["mode"])

        if opts["mode"] == "animation":
            scene.frame_start, scene.frame_end = first, last
            scene.render.filepath = os.path.join(out, "frame_")
            bpy.ops.render.render(animation=True)
        else:
            scene.frame_set(first)
            scene.render.filepath = os.path.join(out, "still")
            bpy.ops.render.render(write_still=True)

        r = scene.render
        info.update(
            ok=True,
            engine=r.engine,
            samples=current_samples(scene),
            percent=r.resolution_percentage,
            width=int(r.resolution_x * r.resolution_percentage / 100),
            height=int(r.resolution_y * r.resolution_percentage / 100),
            frame_start=first,
            frame_end=last,
            fps=round(r.fps / (r.fps_base or 1.0), 3),
        )
    except Exception as exc:
        traceback.print_exc()
        info["error"] = "%s: %s" % (type(exc).__name__, exc)
    info["elapsed"] = round(time.time() - started, 1)
    with open(os.path.join(out, "info.json"), "w") as fh:
        json.dump(info, fh)
    if not info["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
