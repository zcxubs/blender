# Setting render cepat buat runner tanpa GPU: Cycles CPU, 32 samples, 960x540.
# Dijalankan lewat Telegram:  /run fast_cycles

scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 32
scene.render.resolution_x = 960
scene.render.resolution_y = 540
scene.render.resolution_percentage = 100

props = [a for a in win.screen.areas if a.type == "PROPERTIES"]
if props:
    props[0].spaces.active.context = "RENDER"

print("Cycles CPU, 32 samples, 960x540")
