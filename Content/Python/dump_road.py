import unreal, json

world = unreal.EditorLoadingAndSavingUtils.load_map("/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")
actors = unreal.EditorActorSubsystem().get_all_level_actors()

spline_actor = None
for a in actors:
    if "LandscapeSplineActor" in a.get_name():
        spline_actor = a
        break

if spline_actor:
    comps = spline_actor.get_components_by_class(unreal.SplineMeshComponent)
    unreal.log_warning(f"Found {len(comps)} SplineMeshComponents")
    segments = []
    for c in comps:
        start_pos = c.get_start_position()
        end_pos = c.get_end_position()
        start_tan = c.get_start_tangent()
        end_tan = c.get_end_tangent()
        segments.append({
            "name": c.get_name(),
            "start": [start_pos.x, start_pos.y, start_pos.z],
            "end": [end_pos.x, end_pos.y, end_pos.z],
            "start_tan": [start_tan.x, start_tan.y, start_tan.z],
            "end_tan": [end_tan.x, end_tan.y, end_tan.z]
        })
    with open("D:/UE Projects/Driver/Content/Python/road_segments.json", "w") as f:
        json.dump(segments, f, indent=2)
    unreal.log_warning(f"Successfully saved {len(segments)} road segments to road_segments.json")
else:
    unreal.log_warning("LandscapeSplineActor not found!")
