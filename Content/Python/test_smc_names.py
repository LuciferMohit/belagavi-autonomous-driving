import unreal

bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
actor = unreal.EditorLevelLibrary.spawn_actor_from_class(bp.generated_class(), unreal.Vector(0,0,0))
root = actor.root_component
mesh_asset = unreal.load_asset("/Game/VehicleTemplate/Meshes/SM_Track_10M")

for i in range(5):
    smc = unreal.SplineMeshComponent(actor, unreal.Name(f"RoadSegment_{i}"))
    smc.set_mobility(unreal.ComponentMobility.MOVABLE)
    smc.attach_to_component(root, unreal.Name("None"), unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, unreal.AttachmentRule.KEEP_RELATIVE, False)
    smc.set_static_mesh(mesh_asset)

comps = [c.get_name() for c in actor.get_components_by_class(unreal.SplineMeshComponent)]
unreal.log_warning(f"Created SMC components count: {len(comps)} -> {comps}")
actor.destroy_actor()
