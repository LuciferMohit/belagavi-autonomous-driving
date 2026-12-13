import unreal

bp_class = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh").generated_class()
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp_class, unreal.Vector(0,0,0))

funcs = [f for f in dir(actor) if not f.startswith("_")]
for f in funcs:
    if any(k in f.lower() for k in ["mesh", "update", "build", "generate", "spline"]):
        unreal.log_warning(f"Actor Func/Prop: {f}")

spline = actor.get_component_by_class(unreal.SplineComponent)
unreal.log_warning(f"Spline methods: {[m for m in dir(spline) if 'point' in m.lower()]}")

actor.destroy_actor()
