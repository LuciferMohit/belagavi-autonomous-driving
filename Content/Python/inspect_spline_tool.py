import unreal

bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
unreal.log_warning(f"Loaded BP_SplineMesh: {bp}")
cdo = unreal.get_default_object(bp.generated_class())
unreal.log_warning(f"CDO: {cdo}")

for prop in dir(cdo):
    if any(k in prop.lower() for k in ["spline", "mesh", "track"]):
        try:
            val = cdo.get_editor_property(prop)
            unreal.log_warning(f"  Property: {prop} = {val}")
        except:
            pass
