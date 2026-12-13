import unreal
bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
gen_class = bp.generated_class()
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(gen_class, unreal.Vector(0,0,0))

unreal.log_warning(f"Class: {gen_class.get_name()}")
# Check components already present on spawned actor
comps = actor.get_components_by_class(unreal.ActorComponent)
unreal.log_warning(f"Spawned actor components ({len(comps)}): {[c.get_name() for c in comps]}")

spline = actor.get_component_by_class(unreal.SplineComponent)
unreal.log_warning(f"Spline component: {spline}")
if spline:
    unreal.log_warning(f"Spline points default count: {spline.get_number_of_spline_points()}")

actor.destroy_actor()
