import unreal, json

world = unreal.EditorLoadingAndSavingUtils.load_map("/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()

spline_actor = None
for a in actors:
    if "LandscapeSplineActor" in a.get_name():
        spline_actor = a
        break

if spline_actor:
    comps = spline_actor.get_components_by_class(unreal.SplineMeshComponent)
    segments = []
    for c in comps:
        xform = c.get_world_transform()
        start_local = c.get_start_position()
        end_local = c.get_end_position()
        start_world = unreal.MathLibrary.transform_location(xform, start_local)
        end_world = unreal.MathLibrary.transform_location(xform, end_local)
        segments.append({
            "name": c.get_name(),
            "world_start": [start_world.x, start_world.y, start_world.z],
            "world_end": [end_world.x, end_world.y, end_world.z]
        })
    with open("D:/UE Projects/Driver/Content/Python/road_segments_world.json", "w") as f:
        json.dump(segments, f, indent=2)
    unreal.log_warning(f"Successfully saved {len(segments)} world segments to road_segments_world.json")
