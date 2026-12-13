import unreal

bp_class = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh").generated_class()
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp_class, unreal.Vector(0,0,0))

props = [p for p in dir(actor) if "update" in p.lower() or "mesh" in p.lower()]
unreal.log_warning(f"Properties: {props}")
for p in props:
    try:
        val = actor.get_editor_property(p)
        unreal.log_warning(f"  {p} = {val}")
    except Exception as e:
        pass

actor.destroy_actor()
