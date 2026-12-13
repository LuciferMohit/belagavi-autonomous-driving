import unreal
bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0))
unreal.log_warning("--- BP_SplineMesh Variables and Methods ---")
for attr in dir(actor):
    if not attr.startswith("_"):
        val = getattr(actor, attr)
        if callable(val):
            if any(k in attr.lower() for k in ["spline", "mesh", "build", "generate", "update", "construct", "call"]):
                unreal.log_warning(f"Callable: {attr}")
        else:
            if any(k in attr.lower() for k in ["spline", "mesh", "track", "close", "loop"]):
                unreal.log_warning(f"Property: {attr} = {val}")

actor.destroy_actor()
