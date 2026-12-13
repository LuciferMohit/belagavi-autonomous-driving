import unreal

bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0))
root = actor.root_component
mesh_asset = unreal.load_asset("/Game/VehicleTemplate/Meshes/SM_Track_10M")

smc = unreal.SplineMeshComponent(actor)
smc.set_mobility(unreal.ComponentMobility.MOVABLE)
smc.attach_to_component(root, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
smc.set_static_mesh(mesh_asset)
smc.set_forward_axis(unreal.SplineMeshAxis.X, False)
smc.set_collision_profile_name(unreal.Name("BlockAll"), False)

unreal.log_warning(f"SUCCESS! Attached SMC with mesh: {smc.get_name()}")
actor.destroy_actor()
