import unreal

map_path = "/Game/VehicleTemplate/Maps/Lvl_VehicleBasic"
world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
unreal.log_warning(f"Loaded map: {world.get_name()}")

subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actors = subsystem.get_all_level_actors()

# Remove any existing CircuitTrack actor
for a in actors:
    if a.get_actor_label() == "CircuitTrack":
        unreal.log_warning("Removing existing CircuitTrack actor")
        subsystem.destroy_actor(a)

# Spawn an empty Actor to host the track
spawn_loc = unreal.Vector(0.0, 0.0, 0.0)
spawn_rot = unreal.Rotator(0.0, 0.0, 0.0)
track_actor = subsystem.spawn_actor_from_class(unreal.Actor, spawn_loc, spawn_rot)
track_actor.set_actor_label("CircuitTrack")

# Add RootComponent
root_comp = unreal.SceneComponent(track_actor)
track_actor.add_instance_component(root_comp)
track_actor.set_root_component(root_comp)
root_comp.register_component()

# Add SplineComponent
spline_comp = unreal.SplineComponent(track_actor)
track_actor.add_instance_component(spline_comp)
spline_comp.attach_to_component(root_comp, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
spline_comp.register_component()

# Track Points (X, Y, Z in cm)
# Start line is at (4450, 0, 102) facing East (+Y)
# The track goes forward (+Y) along the main straight, turns right (-X), navigates chicane and hairpin, and loops back.
circuit_points = [
    unreal.Vector(4450.0, 0.0, 102.0),       # P0: Start/Finish Line
    unreal.Vector(4450.0, 4000.0, 102.0),    # P1: Main Straight mid 1
    unreal.Vector(4450.0, 8000.0, 102.0),    # P2: Main Straight mid 2
    unreal.Vector(4450.0, 12000.0, 102.0),   # P3: Main Straight end (Braking Zone)
    unreal.Vector(3600.0, 14500.0, 102.0),   # P4: Turn 1 Entry (Right)
    unreal.Vector(1800.0, 15500.0, 102.0),   # P5: Turn 1 Apex
    unreal.Vector(-200.0, 14200.0, 102.0),   # P6: Turn 1 Exit
    unreal.Vector(-2000.0, 11500.0, 102.0),  # P7: Straight 2
    unreal.Vector(-3500.0, 8000.0, 102.0),   # P8: Chicane Entry (Left turn)
    unreal.Vector(-2500.0, 5000.0, 102.0),   # P9: Chicane Flick (Right snap)
    unreal.Vector(-2500.0, 1000.0, 102.0),   # P10: Straight 3
    unreal.Vector(-2500.0, -2500.0, 102.0),  # P11: Hairpin Entry (Braking Zone)
    unreal.Vector(-1000.0, -4200.0, 102.0),  # P12: Hairpin Apex (180 deg)
    unreal.Vector(1200.0, -3800.0, 102.0),   # P13: Hairpin Exit
    unreal.Vector(3200.0, -2200.0, 102.0),   # P14: Final Sweeper
]

spline_comp.clear_spline_points(False)
for pt in circuit_points:
    spline_comp.add_spline_point(pt, unreal.SplineCoordinateSpace.WORLD, False)

spline_comp.set_closed_loop(True, True)
spline_comp.update_spline()

num_pts = spline_comp.get_number_of_spline_points()
track_len = spline_comp.get_spline_length()
unreal.log_warning(f"Spline configured: {num_pts} points, total length = {track_len:.1f} cm ({track_len/100:.1f} m)")

# Load Road Static Mesh
mesh_asset = unreal.load_asset("/Game/VehicleTemplate/Meshes/SM_Track_10M")
unreal.log_warning(f"Loaded mesh asset: {mesh_asset.get_name() if mesh_asset else 'None'}")

# Generate Spline Mesh Components for each segment
for i in range(num_pts):
    smc = unreal.SplineMeshComponent(track_actor)
    track_actor.add_instance_component(smc)
    smc.attach_to_component(spline_comp, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
    smc.set_static_mesh(mesh_asset)
    smc.set_forward_axis(unreal.SplineMeshAxis.X, False)
    smc.set_collision_profile_name(unreal.Name("BlockAll"), False)

    start_pos, start_tangent = spline_comp.get_location_and_tangent_at_spline_point(i, unreal.SplineCoordinateSpace.LOCAL)
    next_idx = (i + 1) % num_pts
    end_pos, end_tangent = spline_comp.get_location_and_tangent_at_spline_point(next_idx, unreal.SplineCoordinateSpace.LOCAL)

    smc.set_start_and_end(start_pos, start_tangent, end_pos, end_tangent, True)
    smc.register_component()

# Update PlayerStart location to P0
for a in subsystem.get_all_level_actors():
    if a.get_class().get_name() == "PlayerStart":
        a.set_actor_location(unreal.Vector(4450.0, 0.0, 102.0), False, False)
        a.set_actor_rotation(unreal.Rotator(0.0, 90.0, 0.0), False)
        unreal.log_warning(f"Updated PlayerStart to (4450, 0, 102) facing Yaw 90")

# Save the map!
unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
unreal.log_warning("SUCCESS: Circuit Track generated and Level saved successfully!")
