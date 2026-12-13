import unreal

map_path = "/Game/VehicleTemplate/Maps/Lvl_VehicleBasic"
world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actors = subsystem.get_all_level_actors()

track_actors = [a.get_actor_label() for a in actors if "track" in a.get_actor_label().lower() or "circuit" in a.get_actor_label().lower() or "spline" in a.get_actor_label().lower()]
unreal.log_warning(f"Found track-related actors in level: {track_actors}")

for a in actors:
    if a.get_actor_label() == "CircuitTrack":
        smcs = a.get_components_by_class(unreal.SplineMeshComponent)
        unreal.log_warning(f"CircuitTrack found on disk! It has {len(smcs)} SplineMeshComponents.")

