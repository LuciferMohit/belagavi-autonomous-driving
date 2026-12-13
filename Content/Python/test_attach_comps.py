import unreal

subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
actor = subsystem.spawn_actor_from_class(unreal.Actor, unreal.Vector(0,0,0), unreal.Rotator(0,0,0))
root = unreal.SceneComponent(actor)
actor.set_root_component(root)
root.register_component()

spline = unreal.SplineComponent(actor)
spline.attach_to_component(root, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
spline.register_component()

unreal.log_warning(f"Actor components: {[c.get_name() for c in actor.get_components_by_class(unreal.ActorComponent)]}")
subsystem.destroy_actor(actor)
