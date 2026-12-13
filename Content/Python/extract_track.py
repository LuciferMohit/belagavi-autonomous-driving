import unreal

# Load the map
world = unreal.EditorLoadingAndSavingUtils.load_map("/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")
unreal.log_warning(f"Loaded world: {world}")

# Get all actors
actors = unreal.EditorLevelLibrary.get_all_level_actors()
unreal.log_warning(f"Total level actors: {len(actors)}")

for a in actors:
    name = a.get_name()
    cls = a.get_class().get_name()
    if any(k in name.lower() or k in cls.lower() for k in ["spline", "landscape", "road", "playerstart"]):
        unreal.log_warning(f"Actor: {name} ({cls}) at {a.get_actor_location()}")
        # Check components
        for comp in a.get_components_by_class(unreal.ActorComponent):
            comp_cls = comp.get_class().get_name()
            if "spline" in comp_cls.lower():
                unreal.log_warning(f"   -> Component: {comp.get_name()} ({comp_cls})")
                if hasattr(comp, "get_number_of_spline_points"):
                    pts = comp.get_number_of_spline_points()
                    unreal.log_warning(f"   -> Spline Points: {pts}")
