"""Remote control untuk Blender 4.0 (jalan DI DALAM GUI Blender).

Dijalankan lewat:
    blender --python blender_scripts/remote_control.py

Cara kerja:
- Bot menulis perintah JSON ke  $BL_IPC_DIR/cmd/<id>.json
- Timer Blender (main thread) membaca, menjalankan, lalu menulis hasil ke
  $BL_IPC_DIR/res/<id>.json
- Perintah yang dikenal ada di tabel COMMANDS di bawah. Perintah "exec"
  menjalankan kode Python bebas (dipakai /py dan /run dari bot).
"""

import contextlib
import io
import json
import os
import time
import traceback
from pathlib import Path

import bpy
from bpy.app.handlers import persistent

IPC = Path(os.environ.get("BL_IPC_DIR", "/tmp/bl_ipc"))
CMD_DIR = IPC / "cmd"
RES_DIR = IPC / "res"
READY_FILE = IPC / "ready.json"
RENDER_PNG = IPC / "last_render.png"
RENDER_DONE = IPC / "render_done.json"
POLL_SECONDS = 0.25

for _d in (CMD_DIR, RES_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Alias nama tab Properties editor -> identifier enum Blender
TAB_ALIASES = {
    "TOOL": "TOOL",
    "RENDER": "RENDER",
    "OUTPUT": "OUTPUT",
    "VIEW_LAYER": "VIEW_LAYER",
    "VIEWLAYER": "VIEW_LAYER",
    "SCENE": "SCENE",
    "WORLD": "WORLD",
    "COLLECTION": "COLLECTION",
    "OBJECT": "OBJECT",
    "MODIFIERS": "MODIFIERS",
    "MODIFIER": "MODIFIERS",
    "PARTICLES": "PARTICLES",
    "PHYSICS": "PHYSICS",
    "CONSTRAINTS": "CONSTRAINTS",
    "DATA": "DATA",
    "MATERIAL": "MATERIAL",
    "TEXTURE": "TEXTURE",
}

ENGINES = {
    "cycles": "CYCLES",
    "eevee": "BLENDER_EEVEE",  # Blender 4.0
    "workbench": "BLENDER_WORKBENCH",
}


# ---------------------------------------------------------------- helpers

def _window():
    wm = bpy.context.window_manager
    return wm.windows[0] if wm.windows else None


def _redraw_all():
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            area.tag_redraw()


def _find_ci(collection, name):
    """Cari item (berdasarkan .name) tanpa peduli huruf besar/kecil."""
    name = name.strip().lower()
    for item in collection:
        if item.name.lower() == name:
            return item
    return None


def _match_workspace(name):
    """Cocokkan nama workspace secara longgar: persis -> awalan -> mengandung (render -> Rendering)."""
    name = name.strip().lower()
    items = list(bpy.data.workspaces)
    for pred in (lambda n: n == name, lambda n: n.startswith(name), lambda n: name in n):
        hits = [w for w in items if pred(w.name.lower())]
        if hits:
            return hits[0]
    return None


def _force_solid_shading():
    """Tanpa GPU, viewport Material Preview/Rendered sangat lambat dan bikin UI macet: paksa Solid."""
    try:
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type == "VIEW_3D":
                    for space in area.spaces:
                        if space.type == "VIEW_3D":
                            space.shading.type = "SOLID"
    except Exception:
        traceback.print_exc()


def _ok(message="", **extra):
    out = {"ok": True, "message": message}
    out.update(extra)
    return out


def _err(message):
    return {"ok": False, "error": message}


# --------------------------------------------------------------- commands

def cmd_ping(args):
    return _ok("pong")


def cmd_info(args):
    scene = bpy.context.scene
    win = _window()
    r = scene.render
    lines = [
        f"Blender {bpy.app.version_string}",
        f"File: {bpy.data.filepath or '(belum disimpan / scene default)'}",
        f"Scene: {scene.name}",
        f"Workspace: {win.workspace.name if win else '-'}",
        f"Engine: {r.engine}",
        f"Resolusi: {r.resolution_x}x{r.resolution_y} @ {r.resolution_percentage}%",
        f"Frame: {scene.frame_current} (range {scene.frame_start}-{scene.frame_end})",
        f"Objek: {len(scene.objects)}",
        f"Render jalan: {'ya' if bpy.app.is_job_running('RENDER') else 'tidak'}",
    ]
    return _ok("\n".join(lines), noshot=True)


def cmd_context(args):
    """Ringkasan keadaan Blender sekarang; dipakai bot sebagai konteks untuk AI."""
    scene = bpy.context.scene
    win = _window()
    props = [a for a in win.screen.areas if a.type == "PROPERTIES"] if win else []
    objs = [f"{o.name} ({o.type})" for o in list(scene.objects)[:40]]
    active = bpy.context.view_layer.objects.active
    lines = [
        f"Blender {bpy.app.version_string}",
        f"Workspace sekarang: {win.workspace.name if win else '-'}",
        "Semua workspace: " + ", ".join(w.name for w in bpy.data.workspaces),
        "Editor di layar: " + ", ".join(a.type for a in win.screen.areas) if win else "",
        f"Tab Properties sekarang: {props[0].spaces.active.context if props else '(tidak ada Properties editor)'}",
        f"Engine: {scene.render.engine}",
        f"Resolusi: {scene.render.resolution_x}x{scene.render.resolution_y} @ {scene.render.resolution_percentage}%",
        f"Frame: {scene.frame_current} (range {scene.frame_start}-{scene.frame_end})",
        f"Objek aktif: {active.name if active else '-'}",
        "Objek: " + (", ".join(objs) or "-"),
        f"Render jalan: {'ya' if bpy.app.is_job_running('RENDER') else 'tidak'}",
    ]
    return _ok("\n".join(l for l in lines if l), noshot=True)


def cmd_workspace(args):
    name = str(args.get("name", "")).strip()
    names = [w.name for w in bpy.data.workspaces]
    if not name:
        return _ok("Workspace: " + ", ".join(names), noshot=True)
    ws = _match_workspace(name)
    if ws is None:
        return _err(f"Workspace '{name}' tidak ada. Pilihan: {', '.join(names)}")
    win = _window()
    if win is None:
        return _err("Tidak ada window Blender.")
    win.workspace = ws
    _redraw_all()
    return _ok(f"Workspace -> {ws.name}")


def cmd_tab(args):
    raw = str(args.get("name", "")).strip()
    if not raw:
        return _ok("Tab: " + ", ".join(sorted(k.lower() for k in TAB_ALIASES)), noshot=True)
    key = raw.upper().replace(" ", "_").replace("-", "_")
    ident = TAB_ALIASES.get(key, key)
    win = _window()
    if win is None:
        return _err("Tidak ada window Blender.")
    areas = [a for a in win.screen.areas if a.type == "PROPERTIES"]
    if not areas:
        return _err("Workspace ini nggak punya Properties editor. Coba /ws layout dulu.")
    area = areas[0]
    try:
        area.spaces.active.context = ident
    except TypeError as exc:
        return _err(f"Tab '{raw}' nggak valid/nggak tersedia sekarang. Detail: {exc}")
    area.tag_redraw()
    return _ok(f"Properties tab -> {ident}")


def cmd_render(args):
    if bpy.app.is_job_running("RENDER"):
        return _err("Render masih jalan.")
    win = _window()
    if win is None:
        return _err("Tidak ada window Blender.")
    for f in (RENDER_DONE, RENDER_PNG):
        try:
            f.unlink()
        except FileNotFoundError:
            pass
    with bpy.context.temp_override(window=win, screen=win.screen):
        bpy.ops.render.render("INVOKE_DEFAULT")
    return _ok("Render dimulai. Hasilnya otomatis dikirim kalau selesai.")


def cmd_engine(args):
    name = str(args.get("name", "")).strip().lower()
    if name not in ENGINES:
        return _err("Engine: " + ", ".join(ENGINES))
    scene = bpy.context.scene
    scene.render.engine = ENGINES[name]
    if name == "cycles":
        scene.cycles.device = "CPU"
    _redraw_all()
    return _ok(f"Engine -> {scene.render.engine}")


def cmd_samples(args):
    try:
        n = int(args.get("n"))
    except (TypeError, ValueError):
        return _err("Pakai: /samples <angka>")
    n = max(1, min(n, 4096))
    scene = bpy.context.scene
    if scene.render.engine == "CYCLES":
        scene.cycles.samples = n
    elif scene.render.engine == "BLENDER_EEVEE":
        scene.eevee.taa_render_samples = n
    else:
        return _err("Engine sekarang nggak punya setting samples.")
    _redraw_all()
    return _ok(f"Samples -> {n}")


def cmd_res(args):
    try:
        x = int(args.get("x"))
        y = int(args.get("y"))
        pct = int(args["pct"]) if args.get("pct") is not None else None
    except (TypeError, ValueError):
        return _err("Pakai: /res <lebar> <tinggi> [persen]")
    r = bpy.context.scene.render
    r.resolution_x = max(4, min(x, 16384))
    r.resolution_y = max(4, min(y, 16384))
    if pct is not None:
        r.resolution_percentage = max(1, min(pct, 100))
    _redraw_all()
    return _ok(f"Resolusi -> {r.resolution_x}x{r.resolution_y} @ {r.resolution_percentage}%")


def cmd_frame(args):
    try:
        n = int(args.get("n"))
    except (TypeError, ValueError):
        return _err("Pakai: /frame <angka>")
    bpy.context.scene.frame_set(n)
    _redraw_all()
    return _ok(f"Frame -> {n}")


def cmd_open(args):
    path = str(args.get("path", ""))
    if not path.lower().endswith(".blend") or not os.path.isfile(path):
        return _err("File .blend nggak ketemu.")
    bpy.ops.wm.open_mainfile(filepath=path)
    _force_solid_shading()
    return _ok(f"Dibuka: {path}")


def cmd_exec(args):
    """Jalankan kode Python bebas di main thread Blender.

    Variabel yang tersedia: bpy, win (window pertama), screen (screen-nya),
    open_workspace(nama), open_properties_tab(nama).
    Kalau kodenya satu ekspresi, nilainya ikut ditampilkan.
    """
    code = str(args.get("code", ""))
    if not code.strip():
        return _err("Kode kosong.")
    win = _window()

    def _helper(fn):
        def run(name):
            r = fn({"name": name})
            if not r["ok"]:
                raise ValueError(r["error"])
            print(r["message"])
        return run

    ns = {
        "__name__": "__telegram__",
        "bpy": bpy,
        "win": win,
        "screen": win.screen if win else None,
        # Helper siap pakai: open_workspace("render") -> workspace Rendering (tab di baris atas),
        # open_properties_tab("render") -> tab Render di panel Properties.
        "open_workspace": _helper(cmd_workspace),
        "open_properties_tab": _helper(cmd_tab),
    }
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                compiled = compile(code, "<telegram>", "eval")
            except SyntaxError:
                exec(compile(code, "<telegram>", "exec"), ns)
            else:
                value = eval(compiled, ns)
                if value is not None:
                    print(repr(value))
    except Exception:
        tb = "\n".join(traceback.format_exc().splitlines()[-6:])
        partial = buf.getvalue().strip()
        return _err((partial + "\n" if partial else "") + tb)
    _redraw_all()
    out = buf.getvalue().strip()
    return _ok(out[-3500:] if out else "Kode selesai jalan (tanpa output).")


# Importer per ekstensi: (modul operator, nama operator, addon yang harus aktif kalau operatornya belum ada).
# Dicoba berurutan; yang pertama tersedia di Blender ini yang dipakai.
IMPORTERS = {
    ".obj": [("wm", "obj_import", None), ("import_scene", "obj", "io_scene_obj")],
    ".fbx": [("import_scene", "fbx", "io_scene_fbx")],
    ".glb": [("import_scene", "gltf", "io_scene_gltf2")],
    ".gltf": [("import_scene", "gltf", "io_scene_gltf2")],
    ".stl": [("wm", "stl_import", None), ("import_mesh", "stl", "io_mesh_stl")],
    ".ply": [("wm", "ply_import", None), ("import_mesh", "ply", "io_mesh_ply")],
    ".dae": [("wm", "collada_import", None)],
    ".abc": [("wm", "alembic_import", None)],
    ".usd": [("wm", "usd_import", None)],
    ".usda": [("wm", "usd_import", None)],
    ".usdc": [("wm", "usd_import", None)],
    ".usdz": [("wm", "usd_import", None)],
}


def _import_roots():
    roots = [os.environ.get("BL_UPLOAD_DIR", "/tmp/bl_uploads")]
    if os.environ.get("GITHUB_WORKSPACE"):
        roots.append(os.environ["GITHUB_WORKSPACE"])
    return [os.path.realpath(r) for r in roots]


def _path_allowed(path):
    return any(path == r or path.startswith(r + os.sep) for r in _import_roots())


def _find_importer(mod, name, addon):
    cls = f"{mod.upper()}_OT_{name}"
    if getattr(bpy.types, cls, None) is None and addon:
        try:
            import addon_utils
            addon_utils.enable(addon, default_set=False, persistent=False)
        except Exception:
            traceback.print_exc()
    if getattr(bpy.types, cls, None) is None:
        return None
    return getattr(getattr(bpy.ops, mod), name)


def _view_selected_once():
    """Dipanggil timer satu kali: zoom 3D viewport ke objek yang baru di-import."""
    try:
        win = _window()
        area = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
        if area is None:
            return None
        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
            bpy.ops.view3d.view_selected()
    except Exception:
        traceback.print_exc()
    return None  # sekali saja


def cmd_import_model(args):
    path = os.path.realpath(str(args.get("path", "")))
    if not _path_allowed(path) or not os.path.isfile(path):
        return _err("File nggak ketemu atau lokasinya nggak diizinkan.")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".blend":
        return cmd_open({"path": path})
    candidates = IMPORTERS.get(ext)
    if not candidates:
        return _err(f"Format {ext} belum didukung. Yang bisa: .blend, " + ", ".join(sorted(IMPORTERS)))
    op = None
    for mod, name, addon in candidates:
        op = _find_importer(mod, name, addon)
        if op is not None:
            break
    if op is None:
        return _err(f"Importer untuk {ext} nggak tersedia di Blender ini.")
    win = _window()
    if win is None:
        return _err("Tidak ada window Blender.")
    scene = bpy.context.scene
    before = {o.name for o in scene.objects}
    try:
        with bpy.context.temp_override(window=win, screen=win.screen):
            result = op(filepath=path)
    except Exception as exc:
        return _err(f"Import {ext} gagal: {exc}")
    if "FINISHED" not in result:
        return _err(f"Import {ext} nggak selesai: {result}")
    new = [o for o in scene.objects if o.name not in before]
    for o in scene.objects:
        o.select_set(False)
    for o in new:
        o.select_set(True)
    if new:
        bpy.context.view_layer.objects.active = new[0]
    # Pastikan ada 3D viewport yang kelihatan, lalu zoom ke objek baru.
    if not any(a.type == "VIEW_3D" for a in win.screen.areas):
        layout = bpy.data.workspaces.get("Layout")
        if layout is not None:
            win.workspace = layout
    bpy.app.timers.register(_view_selected_once, first_interval=0.8)
    _redraw_all()
    names = ", ".join(o.name for o in new[:8]) + (" ..." if len(new) > 8 else "")
    biggest = max((max(o.dimensions) for o in new if hasattr(o, "dimensions")), default=0)
    msg = f"Import {ext} OK: {len(new)} objek baru" + (f" ({names})" if new else "")
    if new:
        msg += f"\nUkuran terbesar ~{biggest:.2f} unit (kalau kegedean/kekecilan, ubah scale)"
    return _ok(msg)


def cmd_quit(args):
    # Dijadwalkan supaya hasil sempat ditulis dulu.
    bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender(), first_interval=1.0)
    return _ok("Blender ditutup.", noshot=True)


COMMANDS = {
    "ping": cmd_ping,
    "info": cmd_info,
    "context": cmd_context,
    "workspace": cmd_workspace,
    "tab": cmd_tab,
    "render": cmd_render,
    "engine": cmd_engine,
    "samples": cmd_samples,
    "res": cmd_res,
    "frame": cmd_frame,
    "open": cmd_open,
    "exec": cmd_exec,
    "import_model": cmd_import_model,
    "quit": cmd_quit,
}


# ------------------------------------------------------------ render hooks

@persistent
def _on_render_complete(scene, *_):
    try:
        img = bpy.data.images.get("Render Result")
        if img is not None:
            img.save_render(str(RENDER_PNG))
        RENDER_DONE.write_text(json.dumps({"ok": True, "frame": scene.frame_current, "t": time.time()}))
    except Exception:
        traceback.print_exc()
        RENDER_DONE.write_text(json.dumps({"ok": False, "t": time.time()}))


@persistent
def _on_render_cancel(scene, *_):
    RENDER_DONE.write_text(json.dumps({"ok": False, "cancelled": True, "t": time.time()}))


# ------------------------------------------------------------- IPC polling

def _write_result(cid, result):
    tmp = RES_DIR / f"{cid}.tmp"
    tmp.write_text(json.dumps(result))
    tmp.replace(RES_DIR / f"{cid}.json")


def _dispatch(data):
    handler = COMMANDS.get(data.get("cmd"))
    if handler is None:
        return _err(f"Perintah nggak dikenal: {data.get('cmd')}")
    try:
        return handler(data.get("args") or {})
    except Exception as exc:  # jangan sampai timer mati
        traceback.print_exc()
        return _err(f"{type(exc).__name__}: {exc}")


def _poll():
    try:
        for f in sorted(CMD_DIR.glob("*.json")):
            try:
                data = json.loads(f.read_text())
            except Exception:
                f.unlink(missing_ok=True)
                continue
            f.unlink(missing_ok=True)
            _write_result(data.get("id", f.stem), _dispatch(data))
    except Exception:
        traceback.print_exc()
    return POLL_SECONDS


def register():
    try:
        bpy.context.preferences.view.show_splash = False  # jangan munculin splash lagi
    except Exception:
        pass
    _force_solid_shading()
    bpy.app.handlers.render_complete.append(_on_render_complete)
    bpy.app.handlers.render_cancel.append(_on_render_cancel)
    bpy.app.timers.register(_poll, first_interval=1.0, persistent=True)
    READY_FILE.write_text(json.dumps({"version": bpy.app.version_string, "t": time.time()}))
    print(f"[remote_control] siap, antrian di {IPC}")


register()
