import unreal
import json
import math

map_path = "/Game/VehicleTemplate/Maps/Lvl_VehicleBasic"
world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
unreal.log_warning(f"Loaded map: {world.get_name()}")

subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actors = subsystem.get_all_level_actors()

# 1. Clean up any existing CircuitTrack
for a in actors:
    if a.get_actor_label() == "CircuitTrack":
        unreal.log_warning("Removing existing CircuitTrack actor")
        subsystem.destroy_actor(a)

# 2. Spawn BP_SplineMesh
bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
track_actor = subsystem.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0), unreal.Rotator(0,0,0))
track_actor.set_actor_label("CircuitTrack")
root = track_actor.root_component

spline = track_actor.get_component_by_class(unreal.SplineComponent)
spline.clear_spline_points(False)

# 3. Define Circuit Spline Points (cm)
circuit_points = [
    unreal.Vector(4450.0, 0.0, 102.0),       # P0: Start / Finish Line
    unreal.Vector(4450.0, 4500.0, 102.0),    # P1: Main Straight Mid 1
    unreal.Vector(4450.0, 9000.0, 102.0),    # P2: Main Straight Mid 2
    unreal.Vector(4450.0, 13000.0, 102.0),   # P3: Main Straight End (Heavy Braking Zone)
    unreal.Vector(3600.0, 16000.0, 102.0),   # P4: Turn 1 Entry (Right)
    unreal.Vector(1800.0, 17500.0, 102.0),   # P5: Turn 1 Apex (Radius ~35m)
    unreal.Vector(-200.0, 16000.0, 102.0),   # P6: Turn 1 Exit
    unreal.Vector(-2500.0, 13000.0, 102.0),  # P7: Straight 2
    unreal.Vector(-4500.0, 9500.0, 102.0),   # P8: S-Chicane Entry (Left Turn)
    unreal.Vector(-3500.0, 6000.0, 102.0),   # P9: S-Chicane Flick (Right Snap)
    unreal.Vector(-2800.0, 2500.0, 102.0),   # P10: S-Chicane Exit
    unreal.Vector(-2800.0, -1000.0, 102.0),  # P11: Back Straight Mid
    unreal.Vector(-2800.0, -4500.0, 102.0),  # P12: Hairpin Entry (Heavy Braking Zone)
    unreal.Vector(-1200.0, -6800.0, 102.0),  # P13: Hairpin Apex 1
    unreal.Vector(800.0, -6800.0, 102.0),    # P14: Hairpin Apex 2 (Radius ~20m)
    unreal.Vector(2600.0, -4800.0, 102.0),   # P15: Hairpin Exit
    unreal.Vector(3800.0, -2500.0, 102.0),   # P16: Final Sweeper onto Straight
]

for pt in circuit_points:
    spline.add_spline_point(pt, unreal.SplineCoordinateSpace.WORLD, False)

spline.set_closed_loop(True, True)
spline.update_spline()

num_pts = spline.get_number_of_spline_points()
track_len = spline.get_spline_length()
unreal.log_warning(f"Spline initialized: {num_pts} control points, Total Circuit Length = {track_len/100:.2f} meters")

# 4. Spawn SplineMeshComponents along each segment
mesh_asset = unreal.load_asset("/Game/VehicleTemplate/Meshes/SM_Track_10M")

for i in range(num_pts):
    smc = unreal.SplineMeshComponent(track_actor)
    smc.set_mobility(unreal.ComponentMobility.MOVABLE)
    smc.attach_to_component(root, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
    smc.set_static_mesh(mesh_asset)
    smc.set_forward_axis(unreal.SplineMeshAxis.X, False)
    smc.set_collision_profile_name(unreal.Name("BlockAll"), False)

    start_pos, start_tangent = spline.get_location_and_tangent_at_spline_point(i, unreal.SplineCoordinateSpace.LOCAL)
    next_idx = (i + 1) % num_pts
    end_pos, end_tangent = spline.get_location_and_tangent_at_spline_point(next_idx, unreal.SplineCoordinateSpace.LOCAL)

    smc.set_start_and_end(start_pos, start_tangent, end_pos, end_tangent, True)

unreal.log_warning(f"Created {num_pts} SplineMeshComponent road segments.")

# 5. Position PlayerStart at P0 facing +Y (Yaw = 90 deg)
for a in subsystem.get_all_level_actors():
    if a.get_class().get_name() == "PlayerStart":
        a.set_actor_location(unreal.Vector(4450.0, 0.0, 102.0), False, False)
        a.set_actor_rotation(unreal.Rotator(0.0, 90.0, 0.0), False)
        unreal.log_warning("Positioned PlayerStart at (4450, 0, 102) facing East (+Y, 90 deg)")

# 6. Sample dense track points for Python RL Environment (every 100 cm = 1 meter)
num_samples = int(track_len / 100.0)
sampled_points = []
step_dist = track_len / float(num_samples)

for s in range(num_samples):
    d = s * step_dist
    loc = spline.get_location_at_distance_along_spline(d, unreal.SplineCoordinateSpace.WORLD)
    tangent = spline.get_tangent_at_distance_along_spline(d, unreal.SplineCoordinateSpace.WORLD)
    
    t_len = math.sqrt(tangent.x**2 + tangent.y**2)
    tx = tangent.x / t_len if t_len > 1e-4 else 0.0
    ty = tangent.y / t_len if t_len > 1e-4 else 1.0

    # Heading angle in degrees (Unreal yaw: 0 is +X, 90 is +Y)
    yaw_deg = math.degrees(math.atan2(ty, tx))

    sampled_points.append({
        "dist": d,
        "x": loc.x,
        "y": loc.y,
        "z": loc.z,
        "tx": tx,
        "ty": ty,
        "yaw": yaw_deg
    })

# Compute curvature for each sampled point
for i in range(len(sampled_points)):
    prev_pt = sampled_points[i - 1]
    next_pt = sampled_points[(i + 1) % len(sampled_points)]
    # heading change over 2 * step_dist
    dyaw = (next_pt["yaw"] - prev_pt["yaw"] + 180.0) % 360.0 - 180.0
    # Curvature kappa in rad / cm
    curvature = math.radians(dyaw) / (2.0 * step_dist)
    sampled_points[i]["curvature"] = curvature

json_path = "D:/UE Projects/Driver/RL/circuit_track_points.json"
with open(json_path, "w", encoding="utf-8") as f:
    json.dump({
        "total_length": track_len,
        "points": sampled_points,
        "control_points": [[p.x, p.y, p.z] for p in circuit_points]
    }, f, indent=2)

unreal.log_warning(f"Exported {len(sampled_points)} sampled track points to {json_path}")

# 7. Save Map
unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
unreal.log_warning("SUCCESS: Circuit Track successfully built and map saved!")
