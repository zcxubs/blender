bl_info = {
    "name": "Render Bridge (Termux)",
    "author": "zcxubs",
    "version": (1, 0, 0),
    "blender": (2, 80, 0),
    "description": "Simpan salinan .blend (resource dibungkus) atas permintaan agent Termux lewat folder bersama",
    "category": "Import-Export",
}

import json
import os
import time

import bpy

# Folder bersama dengan Termux. Di Mobox, drive Z: = folder files Termux (isinya home dan usr).
DEFAULT_DIR = r"Z:\home\bridge"
POLL = 1.0

_last_req = None
_last_status = 0.0


def bridge_dir():
    d = os.environ.get("BRIDGE_DIR") or DEFAULT_DIR
    os.makedirs(d, exist_ok=True)
    return d


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def scene_summary():
    sc = bpy.context.scene
    r = sc.render
    info = {
        "blender": bpy.app.version_string,
        "file": os.path.basename(bpy.data.filepath) or "untitled.blend",
        "scene": sc.name,
        "engine": r.engine,
        "width": int(r.resolution_x * r.resolution_percentage / 100),
        "height": int(r.resolution_y * r.resolution_percentage / 100),
        "frame_start": sc.frame_start,
        "frame_end": sc.frame_end,
        "frame_current": sc.frame_current,
        "camera": bool(sc.camera),
    }
    if r.engine == "CYCLES":
        info["samples"] = sc.cycles.samples
    elif r.engine == "BLENDER_EEVEE":
        info["samples"] = sc.eevee.taa_render_samples
    return info


def preflight():
    warnings = []
    for img in bpy.data.images:
        if img.name in ("Render Result", "Viewer Node") or img.source == "GENERATED":
            continue
        if img.source in ("MOVIE", "SEQUENCE"):
            warnings.append("Video/sequence nggak bisa dibungkus: %s" % img.filepath)
        elif not img.packed_file:
            warnings.append("Gambar belum terbungkus/hilang: %s" % (img.filepath or img.name))
    for lib in bpy.data.libraries:
        warnings.append("File link (library) nggak ikut: %s" % lib.filepath)
    return warnings[:20]


def pack_everything():
    try:
        bpy.ops.file.pack_all()
    except Exception:
        pass    # satu file hilang bikin pack_all berhenti; lanjut satu per satu di bawah
    for img in bpy.data.images:     # yang bisa dibungkus dibungkus, yang hilang dilewati (jadi peringatan)
        if img.source == "FILE" and not img.packed_file:
            try:
                img.pack()
            except Exception:
                pass


def export_copy():
    out = os.path.join(bridge_dir(), "scene.blend")
    tmp = out + ".part"
    prev_autopack = bpy.data.use_autopack
    try:
        bpy.data.use_autopack = False   # autopack saat simpan melempar error kalau ada gambar hilang
        pack_everything()
        warnings = preflight()
        bpy.ops.wm.save_as_mainfile(filepath=tmp, copy=True, compress=True)
    finally:
        bpy.data.use_autopack = prev_autopack
    os.replace(tmp, out)
    result = {"ok": True, "path": out, "size": os.path.getsize(out), "warnings": warnings}
    result.update(scene_summary())
    return result


def handle_request(req):
    action = req.get("action")
    if action == "export":
        return export_copy()
    if action == "ping":
        return dict(ok=True, **scene_summary())
    return {"ok": False, "error": "aksi tidak dikenal: %s" % action}


def tick():
    global _last_req, _last_status
    try:
        d = bridge_dir()
        now = time.time()
        if now - _last_status >= 2.0:
            write_json(os.path.join(d, "status.json"), dict(ts=now, **scene_summary()))
            _last_status = now
        req_path = os.path.join(d, "request.json")
        if os.path.exists(req_path):
            with open(req_path) as fh:
                req = json.load(fh)
            if req.get("id") != _last_req:
                _last_req = req.get("id")
                try:
                    res = handle_request(req)
                except Exception as exc:
                    res = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
                res["id"] = req.get("id")
                write_json(os.path.join(d, "response.json"), res)
    except Exception:
        pass   # jangan sampai timer mati karena file setengah tertulis
    return POLL


def register():
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)


if __name__ == "__main__":
    register()
