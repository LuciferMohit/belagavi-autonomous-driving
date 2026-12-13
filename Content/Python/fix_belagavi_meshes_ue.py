"""Disable Nanite on the Belagavi street/building meshes (collision must use full-res geometry) and re-verify the RL route."""
import json, os, time, traceback
import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
REPORT = os.path.join(PROJECT, "Saved/belagavi_meshfix_report.json")
report = {"meshes": [], "ok": False}
try:
    paths = unreal.EditorAssetLibrary.list_assets("/Game/Belagavi/Meshes", recursive=True, include_folder=False)
    for path in paths:
        mesh = unreal.load_asset(path)
        if not isinstance(mesh, unreal.StaticMesh):
            continue
        entry = {"path": path}
        settings = mesh.get_editor_property("nanite_settings")
        entry["nanite_before"] = bool(settings.get_editor_property("enabled"))
        if entry["nanite_before"]:
            settings.set_editor_property("enabled", False)
            mesh.set_editor_property("nanite_settings", settings)
        body = mesh.get_editor_property("body_setup")
        entry["trace_flag"] = str(body.get_editor_property("collision_trace_flag")) if body else None
        entry["lods"] = mesh.get_num_lods()
        entry["tris_lod0"] = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem).get_number_verts(mesh, 0)
        unreal.EditorAssetLibrary.save_loaded_asset(mesh)
        report["meshes"].append(entry)

    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    manifest = json.load(open(os.path.join(PROJECT, "Content/Python/belagavi_streets.json"), encoding="utf-8"))
    good, bad = 0, []
    for x, y in manifest["route_check_points_cm"]:
        hit = unreal.SystemLibrary.line_trace_single(world, unreal.Vector(x, y, 3000.0), unreal.Vector(x, y, -500.0),
                                                     unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, True, [], unreal.DrawDebugTrace.NONE, True)
        z, label = None, None
        if hit is not None:
            parts = hit.to_tuple()
            z = next(p for p in parts if isinstance(p, unreal.Vector)).z
            actor = next((p for p in parts if isinstance(p, unreal.Actor)), None)
            label = actor.get_actor_label() if actor else None
        if z is not None and abs(z - 102.0) < 1.5 and label and label.startswith("Belagavi_Streets"):
            good += 1
        elif len(bad) < 15:
            bad.append({"x": x, "y": y, "z": z, "actor": label})
    report["route_trace"] = {"points": len(manifest["route_check_points_cm"]), "on_street": good, "bad": bad}
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()
    report["ok"] = good == len(manifest["route_check_points_cm"])
except Exception:
    report["traceback"] = traceback.format_exc()
report["finished"] = time.strftime("%H:%M:%S")
json.dump(report, open(REPORT, "w", encoding="utf-8"), indent=1)
unreal.log_warning("[BelagaviMeshFix] done: " + REPORT)
