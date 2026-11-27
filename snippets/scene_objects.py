# Daftar semua objek di scene beserta tipenya dan posisinya.
# Dijalankan lewat Telegram:  /run scene_objects

for ob in bpy.context.scene.objects:
    x, y, z = ob.location
    print(f"{ob.name:<24} {ob.type:<8} ({x:.2f}, {y:.2f}, {z:.2f})")
print(f"Total: {len(bpy.context.scene.objects)} objek")
