import unreal

map_path = "/Game/VehicleTemplate/Maps/Lvl_VehicleBasic"
world = unreal.EditorLoadingAndSavingUtils.load_map(map_path)
subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actors = subsystem.get_all_level_actors()

for a in actors:
    label = a.get_actor_label()
    if any(k in label.lower() for k in ["border", "wall", "floor", "landscape", "circuittrack"]):
        loc = a.get_actor_location()
        bounds = a.get_actor_bounds(False)
        unreal.log_warning(f"Actor '{label}' ({a.get_class().get_name()}): Origin={bounds[0]}, Extent={bounds[1]}")

