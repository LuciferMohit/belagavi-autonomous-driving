import unreal

world = unreal.EditorLoadingAndSavingUtils.load_map("/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")
bp_class = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh").generated_class()

# Spawn an instance
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp_class, unreal.Vector(0,0,0))
unreal.log_warning(f"Spawned actor: {actor.get_name()}")

spline_comp = actor.get_component_by_class(unreal.SplineComponent)
unreal.log_warning(f"Spline component: {spline_comp}")
if spline_comp:
    unreal.log_warning(f"Current spline points: {spline_comp.get_number_of_spline_points()}")

# Clean up test actor
actor.destroy_actor()
