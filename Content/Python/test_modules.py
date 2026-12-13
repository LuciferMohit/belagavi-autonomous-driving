import unreal

try:
    mod = unreal.load_module("LearningAgents")
    unreal.log_warning(f"Loaded LearningAgents module: {mod}")
except Exception as e:
    unreal.log_warning(f"Failed to load LearningAgents module: {e}")

try:
    mod2 = unreal.load_module("LearningAgentsTraining")
    unreal.log_warning(f"Loaded LearningAgentsTraining module: {mod2}")
except Exception as e:
    unreal.log_warning(f"Failed to load LearningAgentsTraining module: {e}")

learning_classes = [c for c in dir(unreal) if "learning" in c.lower() or "agent" in c.lower()]
unreal.log_warning(f"=== LEARNING / AGENT CLASSES COUNT: {len(learning_classes)} ===")
for c in sorted(learning_classes)[:20]:
    unreal.log_warning(f"  {c}")
