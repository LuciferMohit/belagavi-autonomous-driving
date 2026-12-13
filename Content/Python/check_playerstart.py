import unreal

world = unreal.EditorLoadingAndSavingUtils.load_map("/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()

for a in actors:
    if "PlayerStart" in a.get_name():
        loc = a.get_actor_location()
        rot = a.get_actor_rotation()
        fwd = a.get_actor_forward_vector()
        unreal.log_warning(f"PlayerStart: Loc=({loc.x}, {loc.y}, {loc.z}) | Rot=({rot.pitch}, {rot.yaw}, {rot.roll}) | Fwd=({fwd.x}, {fwd.y}, {fwd.z})")
