import unreal

bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0))
root = actor.root_component
unreal.log_warning(f"Root component: {root}")

smc = unreal.SplineMeshComponent(actor)
smc.attach_to_component(root, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
smc.register_component()

unreal.log_warning(f"Attached SMC! Total comps: {[c.get_name() for c in actor.get_components_by_class(unreal.ActorComponent)]}")
actor.destroy_actor()
