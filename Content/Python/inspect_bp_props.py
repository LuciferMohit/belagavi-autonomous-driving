import unreal
bp = unreal.load_asset("/Game/VehicleTemplate/Blueprints/Tools/BP_SplineMesh")
cdo = unreal.get_default_object(bp.generated_class())
for p in dir(cdo):
    if not p.startswith("_"):
        try:
            val = cdo.get_editor_property(p)
            unreal.log_warning(f"BP_SplineMesh Property: {p} = {val}")
        except:
            pass
