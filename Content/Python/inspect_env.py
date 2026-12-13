import unreal

learning_classes = [c for c in dir(unreal) if "learning" in c.lower()]
unreal.log_warning(f"=== LEARNING CLASSES COUNT: {len(learning_classes)} ===")
for c in sorted(learning_classes)[:30]:
    unreal.log_warning(f"  {c}")

with open(r"D:\UE Projects\Driver\Content\Python\learning_classes.txt", "w") as f:
    f.write("\n".join(learning_classes))

unreal.log_warning("Wrote learning_classes.txt successfully")
