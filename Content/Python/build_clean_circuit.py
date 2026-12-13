import unreal
import json
import math

map_path = "/Game/VehicleTemplate/Maps/Lvl_VehicleBasic"
world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actors = subsystem.get_all_level_actors()

# 1. Clean up existing CircuitTrack
for a in actors:
    if a.get_actor_label() == "CircuitTrack":
        subsystem.destroy_actor(a)

# 2. Hide or remove the old circular road
for a in actors:
    if a.get_actor_label() == "LandscapeSplineActor":
        a.set_is_temporarily_hidden_in_editor(True)
        # Also remove its spline mesh components if possible or hide
        for comp in a.get_components_by_class(unreal.SplineMeshComponent):
            comp.set_visibility(False)
            comp.set_hidden_in_game(True)
        unreal.log_warning("Hidden old circular LandscapeSplineActor!")

# 3. Hide center tunnel/ramp obstacle so track has clear run
for a in actors:
    if "tunnel" in a.get_actor_label().lower():
        a.set_actor_hidden_in_game(True)
        a.set_is_temporarily_hidden_in_editor(True)
        unreal.log_warning(f"Hidden obstacle: {a.get_actor_label()}")

# 4. Spawn new CircuitTrack actor
bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
track_actor = subsystem.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0), unreal.Rotator(0,0,0))
track_actor.set_actor_label("CircuitTrack")
root = track_actor.root_component

spline = track_actor.get_component_by_class(unreal.SplineComponent)
spline.clear_spline_points(False)

# Track points designed to fit cleanly inside the 116m x 116m arena [-5200, 5200]
circuit_points = [
    unreal.Vector(4450.0, -3500.0, 102.0),  # P0: Start / Finish Line
    unreal.Vector(4450.0, 0.0, 102.0),      # P1: Main Straight Mid 1
    unreal.Vector(4450.0, 3500.0, 102.0),   # P2: Main Straight End (Heavy Braking)
    unreal.Vector(3600.0, 4600.0, 102.0),   # P3: Turn 1 Entry (Right 90 deg)
    unreal.Vector(1800.0, 4600.0, 102.0),   # P4: Turn 1 Exit / Short Straight
    unreal.Vector(0.0, 3600.0, 102.0),      # P5: S-Chicane Left Turn
    unreal.Vector(-1200.0, 1800.0, 102.0),  # P6: S-Chicane Center Transition
    unreal.Vector(-2400.0, 500.0, 102.0),   # P7: S-Chicane Right Snap
    unreal.Vector(-4200.0, 0.0, 102.0),     # P8: Hairpin Braking Zone (West)
    unreal.Vector(-4600.0, -1800.0, 102.0), # P9: Hairpin Apex 1
    unreal.Vector(-3600.0, -3500.0, 102.0), # P10: Hairpin Apex 2 (Radius ~20m)
    unreal.Vector(-1800.0, -4500.0, 102.0), # P11: South Straight Entry
    unreal.Vector(1200.0, -4500.0, 102.0),  # P12: South Straight Mid
    unreal.Vector(3500.0, -4500.0, 102.0),  # P13: Final Turn Entry
]

for pt in circuit_points:
    spline.add_spline_point(pt, unreal.SplineCoordinateSpace.WORLD, False)

spline.set_closed_loop(True, True)
spline.update_spline()

num_pts = spline.get_number_of_spline_points()
track_len = spline.get_spline_length()
unreal.log_warning(f"Spline initialized: {num_pts} points, Total Length = {track_len/100:.2f} meters")

# 5. Generate SplineMeshComponents with UNIQUE NAMES
mesh_asset = unreal.load_asset("/Game/VehicleTemplate/Meshes/SM_Track_10M")

for i in range(num_pts):
    comp_name = unreal.Name(f"RoadMeshSegment_{i}")
    smc = unreal.SplineMeshComponent(track_actor, comp_name)
    smc.set_mobility(unreal.ComponentMobility.MOVABLE)
    smc.attach_to_component(root, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
    smc.set_static_mesh(mesh_asset)
    smc.set_forward_axis(unreal.SplineMeshAxis.X, False)
    smc.set_collision_profile_name(unreal.Name("BlockAll"), False)

    start_pos, start_tangent = spline.get_location_and_tangent_at_spline_point(i, unreal.SplineCoordinateSpace.LOCAL)
    next_idx = (i + 1) % num_pts
    end_pos, end_tangent = spline.get_location_and_tangent_at_spline_point(next_idx, unreal.SplineCoordinateSpace.LOCAL)

    smc.set_start_and_end(start_pos, start_tangent, end_pos, end_tangent, True)

# Verify all SMCs were created
created_smcs = track_actor.get_components_by_class(unreal.SplineMeshComponent)
unreal.log_warning(f"Successfully generated {len(created_smcs)} SplineMeshComponent road segments on CircuitTrack!")

# 6. Update PlayerStart position to P0 facing +Y (North / East straight)
for a in subsystem.get_all_level_actors():
    if a.get_class().get_name() == "PlayerStart":
        a.set_actor_location(unreal.Vector(4450.0, -3500.0, 102.0), False, False)
        a.set_actor_rotation(unreal.Rotator(0.0, 90.0, 0.0), False)
        unreal.log_warning("Positioned PlayerStart at (4450, -3500, 102) facing Yaw 90 deg")

# 7. Sample and export dense track points for Python RL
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

for i in range(len(sampled_points)):
    prev_pt = sampled_points[i - 1]
    next_pt = sampled_points[(i + 1) % len(sampled_points)]
    dyaw = (next_pt["yaw"] - prev_pt["yaw"] + 180.0) % 360.0 - 180.0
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

# 8. Save dirty packages
unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
unreal.log_warning("SUCCESS: Clean circuit track built and level saved!")
