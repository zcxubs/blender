# Buka tab Render: pindah ke workspace "Rendering" lalu tampilkan tab Render di panel Properties.
# Dijalankan lewat Telegram:  /run open_render_tab
# Variabel yang tersedia: bpy, win (window Blender), screen

ws = bpy.data.workspaces.get("Rendering")
if ws is not None:
    win.workspace = ws
    print("Workspace -> Rendering")
else:
    print("Workspace 'Rendering' nggak ada, tetap di", win.workspace.name)

props = [a for a in win.screen.areas if a.type == "PROPERTIES"]
if props:
    props[0].spaces.active.context = "RENDER"
    props[0].tag_redraw()
    print("Properties tab -> RENDER")
else:
    print("Nggak ada Properties editor di workspace ini")
