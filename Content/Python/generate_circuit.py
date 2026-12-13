import unreal

world = unreal.EditorLoadingAndSavingUtils.load_map("/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()

# Check if an existing BP_CircuitTrack is in the level
for a in actors:
    if "BP_CircuitTrack" in a.get_name():
        unreal.log_warning(f"Destroying old track: {a.get_name()}")
        a.destroy_actor()

bp_class = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh").generated_class()
track_actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp_class, unreal.Vector(0,0,0))
track_actor.set_actor_label("BP_CircuitTrack")

spline = track_actor.get_component_by_class(unreal.SplineComponent)
spline.clear_spline_points(False)

# Circuit Points (cm)
points = [
    unreal.Vector(4450.0, 0.0, 102.0),       # 0: Start / Finish line
    unreal.Vector(4450.0, 6000.0, 102.0),    # 1: Main Straight mid
    unreal.Vector(4450.0, 12000.0, 102.0),   # 2: Main Straight end (Braking zone)
    unreal.Vector(3500.0, 15000.0, 102.0),   # 3: Turn 1 Entry (Right)
    unreal.Vector(1500.0, 16500.0, 102.0),   # 4: Turn 1 Apex
    unreal.Vector(-1000.0, 15500.0, 102.0),  # 5: Turn 1 Exit
    unreal.Vector(-3500.0, 12000.0, 102.0),  # 6: Short Straight
    unreal.Vector(-4500.0, 8000.0, 102.0),   # 7: S-Chicane Left
    unreal.Vector(-3000.0, 5000.0, 102.0),   # 8: S-Chicane Right snap
    unreal.Vector(-3000.0, 0.0, 102.0),      # 9: Straight 3
    unreal.Vector(-3000.0, -4000.0, 102.0),  # 10: Hairpin Entry (Braking zone)
    unreal.Vector(-1000.0, -6000.0, 102.0),  # 11: Hairpin Apex
    unreal.Vector(1500.0, -5500.0, 102.0),   # 12: Hairpin Exit
    unreal.Vector(3500.0, -3500.0, 102.0),   # 13: Final Sweeper
    unreal.Vector(4450.0, -1000.0, 102.0),   # 14: On to Start Line
]

for pt in points:
    spline.add_spline_point(pt, unreal.SplineCoordinateSpace.WORLD, False)

spline.set_closed_loop(True, True)
track_actor.rerun_construction_scripts()

mesh_comps = track_actor.get_components_by_class(unreal.SplineMeshComponent)
unreal.log_warning(f"Successfully generated circuit track with {len(points)} spline points and {len(mesh_comps)} SplineMeshComponents!")
