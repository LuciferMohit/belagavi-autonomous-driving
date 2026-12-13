"""Editor installation and physical surface checks for Lvl_VehicleBasic."""
import json
from pathlib import Path
import unreal


def apply_layout(world, network):
    from belagavi_traffic import CityTraffic
    root = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
    data = json.loads((root/"SourceArt/BelagaviCity/layout.json").read_text(encoding="utf8"))
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    existing = {a.get_actor_label(): a for a in actors.get_all_level_actors()}
    materials = {"Streets":"/Game/Belagavi/Materials/MI_BelagaviRoad",
                 "Sidewalk":"/Game/KhadeBazarPilot/Materials/MI_KhadePilot_Concrete",
                 "Potholes":"/Game/KhadeBazarPilot/Traffic/MI_Traffic_060607",
                 "Markings":"/Game/Belagavi/Materials/MI_BelagaviMarking"}
    for i in range(5):
        materials[f"Buildings{i}"] = f"/Game/Belagavi/Materials/MI_BelagaviBuilding_{i}"
    meshes = {kind: unreal.load_asset("/Game/Belagavi/CityStreets/SM_City_"+kind) for kind in data["meshes"]}
    for kind, mesh in meshes.items():
        material = unreal.load_asset(materials[kind])
        if not mesh or not material:
            raise RuntimeError("Missing city mesh or material " + kind)
        label = "BelagaviCity_" + kind
        actor = existing.get(label) or actors.spawn_actor_from_object(mesh, unreal.Vector())
        actor.set_actor_label(label)
        actor.set_folder_path("BelagaviCity/Layout")
        actor.set_actor_scale3d(unreal.Vector(1,-1,1))
        if kind == "Sidewalk":
            # The source mesh now ends at road height. Clear any legacy Z offset.
            actor.set_actor_location(unreal.Vector(0,0,0),False,True)
        comp = actor.static_mesh_component
        comp.set_static_mesh(mesh)
        comp.set_material(0,material)
        comp.set_collision_profile_name("NoCollision" if kind=="Markings" else "BlockAll")
        if kind=="Markings":
            comp.set_editor_property("cast_shadow",False)
    old = [a for label,a in existing.items() if label.startswith(("Belagavi_Streets_", "Belagavi_Markings_", "Belagavi_Buildings"))]
    if len(old) not in (0,63):
        raise RuntimeError(f"Unexpected number of legacy street tiles: {len(old)}")
    for actor in old:
        actor.set_actor_hidden_in_game(True)
        actor.set_actor_enable_collision(False)
        actor.static_mesh_component.set_visibility(False)
        actor.set_folder_path("BelagaviCity/Original tiles")
    traffic = CityTraffic(world,network,build=True)
    traffic.reset("Khade Bazar East", True)
    def trace(x,y):
        hit = unreal.SystemLibrary.line_trace_single(world, unreal.Vector(x,y,3000), unreal.Vector(x,y,0),
              unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, [], unreal.DrawDebugTrace.NONE, True)
        if not hit:
            return None
        return next(v.z for v in hit.to_tuple() if isinstance(v,unreal.Vector))
    result = {"stats":data["stats"], "road_samples":0,"off_surface":[],"potholes":[]}
    for path in [*network.paths.values(), *(turn for links in network.turns.values() for turn in links.values())]:
        for x,y in path.points[::3]:
            z = trace(x,y)
            result["road_samples"] += 1
            if z is None or not 94 <= z <= 103:
                result["off_surface"].append([x,y,z])
    for hole in data["potholes"]:
        z = trace(hole["x"],hole["y"])
        result["potholes"].append([hole["road"],hole["depth_cm"],102-z if z else None])
    (root/"Saved/belagavi_layout_checks.json").write_text(json.dumps(result,indent=2))
    if result["off_surface"] or any(c is None or abs(b-c)>0.5 for a,b,c in result["potholes"]):
        raise RuntimeError("Check Saved/belagavi_layout_checks.json before saving")
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level():
        raise RuntimeError("Level save failed")
    return result
