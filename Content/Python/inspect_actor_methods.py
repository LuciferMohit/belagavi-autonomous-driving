import unreal
actor_methods = [m for m in dir(unreal.Actor) if "component" in m.lower()]
unreal.log_warning(f"Actor component methods: {actor_methods}")
editor_methods = [m for m in dir(unreal.EditorLevelLibrary) if "component" in m.lower()]
unreal.log_warning(f"EditorLevelLibrary component methods: {editor_methods}")
