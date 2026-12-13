import unreal

bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
gen_class = bp.generated_class()
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(gen_class, unreal.Vector(0,0,0))

unreal.log_warning(f"All components on actor:")
for comp in actor.get_components_by_class(unreal.ActorComponent):
    unreal.log_warning(f"  Component: {comp.get_name()} ({comp.get_class().get_name()})")

actor.destroy_actor()
