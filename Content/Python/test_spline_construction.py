import unreal

bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0))
spline = actor.get_component_by_class(unreal.SplineComponent)

spline.clear_spline_points(False)
# Add 5 points
pts = [
    unreal.Vector(0, 0, 0),
    unreal.Vector(2000, 0, 0),
    unreal.Vector(4000, 2000, 0),
    unreal.Vector(2000, 4000, 0),
    unreal.Vector(0, 2000, 0)
]
for p in pts:
    spline.add_spline_point(p, unreal.SplineCoordinateSpace.WORLD, False)
spline.set_closed_loop(True, True)
spline.update_spline()

# Check how many SplineMeshComponents exist now
smcs = actor.get_components_by_class(unreal.SplineMeshComponent)
unreal.log_warning(f"Number of SplineMeshComponents after update_spline: {len(smcs)}")

actor.destroy_actor()
