"""
Run INSIDE the Unreal Editor (Python console / Output Log "Python" box):

    py "D:/UE Projects/Driver/Content/Python/build_belagavi_streets_ue.py"

What it does (idempotent - safe to run again):
  1. Checks the main level is open and Play-In-Editor is stopped.
  2. Creates/updates materials (asphalt, white road paint, 5 building colours, dusty ground).
  3. Imports the tiled OBJ meshes from SourceArt/Belagavi (made by build_belagavi_streets.py).
  4. Road + building meshes use complex-as-simple collision; markings have no collision.
  5. Removes the old cube roads / cube buildings and any previous street-pass actors.
  6. Places the new meshes, auto-correcting whatever axis/unit conversion the OBJ importer applied.
  7. Line-traces the RL route to confirm the car will drive on the new road surface.
  8. Saves the level and assets, and writes Saved/belagavi_streets_report.json.
"""

import json
import os
import time
import traceback

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
MANIFEST = os.path.join(PROJECT, "Content/Python/belagavi_streets.json")
REPORT = os.path.join(PROJECT, "Saved/belagavi_streets_report.json")
MESH_FOLDER = "/Game/Belagavi/Meshes"
MAT_FOLDER = "/Game/Belagavi/Materials"
BASE_MATERIAL = "/Engine/BasicShapes/BasicShapeMaterial"
LEVEL_NAME = "Lvl_VehicleBasic"
OLD_PREFIXES = ("Belagavi_Road_", "Belagavi_Building_", "Belagavi_Street", "Belagavi_Marking", "Belagavi_Buildings")
OLD_FOLDERS = ("BelagaviCity/Roads", "BelagaviCity/Buildings", "BelagaviCity/Streets", "BelagaviCity/Markings")

COLOURS = {
    "MI_BelagaviRoad": ((0.055, 0.058, 0.062), 0.85),
    "MI_BelagaviMarking": ((0.80, 0.80, 0.76), 0.55),
    "MI_BelagaviGround": ((0.20, 0.165, 0.115), 0.95),
    "MI_BelagaviBuilding_0": ((0.62, 0.55, 0.42), 0.9),   # sand
    "MI_BelagaviBuilding_1": ((0.55, 0.36, 0.22), 0.9),   # ochre / terracotta
    "MI_BelagaviBuilding_2": ((0.45, 0.52, 0.58), 0.9),   # washed blue
    "MI_BelagaviBuilding_3": ((0.70, 0.67, 0.60), 0.9),   # whitewash
    "MI_BelagaviBuilding_4": ((0.52, 0.45, 0.36), 0.9),   # weathered beige
}

report = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "steps": [], "warnings": [], "ok": False}


def log(message):
    unreal.log_warning("[BelagaviStreets] " + message)
    report["steps"].append(message)


def warn(message):
    unreal.log_error("[BelagaviStreets] " + message)
    report["warnings"].append(message)


def save_report():
    with open(REPORT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1, default=str)


def editor_world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def ensure_material(name, rgb, roughness):
    path = MAT_FOLDER + "/" + name
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        mi = unreal.EditorAssetLibrary.load_asset(path)
    else:
        mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, MAT_FOLDER, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        unreal.MaterialEditingLibrary.set_material_instance_parent(mi, unreal.load_asset(BASE_MATERIAL))
    unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(mi, "Color", unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1.0))
    try:
        unreal.MaterialEditingLibrary.set_material_instance_scalar_parameter_value(mi, "Roughness", roughness)
    except Exception:
        pass
    unreal.MaterialEditingLibrary.update_material_instance(mi)
    unreal.EditorAssetLibrary.save_loaded_asset(mi)
    return mi


def import_meshes(manifest):
    tasks = []
    for entry in manifest["meshes"]:
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", os.path.join(PROJECT, entry["file"]).replace("\\", "/"))
        task.set_editor_property("destination_path", MESH_FOLDER)
        task.set_editor_property("destination_name", entry["asset_name"])
        task.set_editor_property("automated", True)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("save", True)
        tasks.append(task)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    all_assets = unreal.EditorAssetLibrary.list_assets(MESH_FOLDER, recursive=True, include_folder=False)
    meshes = {}
    for entry, task in zip(manifest["meshes"], tasks):
        found = None
        for path in list(task.get_editor_property("imported_object_paths") or []):
            obj = unreal.load_asset(path)
            if isinstance(obj, unreal.StaticMesh):
                found = obj
                break
        if found is None:
            base = entry["asset_name"].lower()
            for path in all_assets:
                leaf = path.split("/")[-1].split(".")[0].lower()
                if leaf in (base, "sm_" + base) or leaf.startswith(base):
                    obj = unreal.load_asset(path)
                    if isinstance(obj, unreal.StaticMesh):
                        found = obj
                        break
        if found is None:
            raise RuntimeError("Import failed for " + entry["file"])
        meshes[entry["asset_name"]] = found
    return meshes


def configure_collision(mesh, collide):
    subsystem = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    try:
        subsystem.remove_collisions(mesh)
    except Exception as exc:
        warn("remove_collisions failed on %s: %s" % (mesh.get_name(), exc))
    body = mesh.get_editor_property("body_setup")
    if body is not None:
        body.set_editor_property("collision_trace_flag",
                                 unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE if collide
                                 else unreal.CollisionTraceFlag.CTF_USE_DEFAULT)
    else:
        warn("No body setup on " + mesh.get_name())
    unreal.EditorAssetLibrary.save_loaded_asset(mesh)


def bounds_error(actor, lo, hi):
    origin, extent = actor.get_actor_bounds(False)
    err = 0.0
    for axis, a, b in (("x", 0, 0), ("y", 1, 1), ("z", 2, 2)):
        exp_origin = (lo[a] + hi[a]) * 0.5
        exp_extent = (hi[a] - lo[a]) * 0.5
        err += abs(getattr(origin, axis) - exp_origin) + abs(getattr(extent, axis) - exp_extent)
    return err, origin, extent


def solve_transform(actor, lo, hi):
    """Find the rotation / mirror / unit scale that maps the imported mesh back to UE coordinates."""
    best = None
    angles = (0.0, 90.0, 180.0, 270.0)
    for unit in (1.0, 100.0, 0.01):
        for mirror in (1.0, -1.0):
            for roll in angles:
                for pitch in angles:
                    for yaw in angles:
                        actor.set_actor_location(unreal.Vector(0, 0, 0), False, False)
                        actor.set_actor_rotation(unreal.Rotator(roll=roll, pitch=pitch, yaw=yaw), False)
                        actor.set_actor_scale3d(unreal.Vector(unit, unit * mirror, unit))
                        err, origin, extent = bounds_error(actor, lo, hi)
                        if best is None or err < best[0]:
                            best = (err, unit, mirror, roll, pitch, yaw)
                        if err < 2.0:
                            return best
    return best


def apply_transform(actor, solution, lo, hi):
    _, unit, mirror, roll, pitch, yaw = solution
    actor.set_actor_location(unreal.Vector(0, 0, 0), False, False)
    actor.set_actor_rotation(unreal.Rotator(roll=roll, pitch=pitch, yaw=yaw), False)
    actor.set_actor_scale3d(unreal.Vector(unit, unit * mirror, unit))
    err, origin, extent = bounds_error(actor, lo, hi)
    if err > 5.0:
        # importer re-centred the pivot: shift so the bounds land where they should
        shift = unreal.Vector((lo[0] + hi[0]) * 0.5 - origin.x, (lo[1] + hi[1]) * 0.5 - origin.y, (lo[2] + hi[2]) * 0.5 - origin.z)
        actor.set_actor_location(shift, False, False)
        err, origin, extent = bounds_error(actor, lo, hi)
    return err


def hit_info(hit):
    if hit is None:
        return None, None
    try:
        parts = unreal.GameplayStatics.break_hit_result(hit)
    except Exception:
        parts = hit.to_tuple()
    blocking = parts[0] if isinstance(parts[0], bool) else True
    if not blocking:
        return None, None
    location = next((p for p in parts if isinstance(p, unreal.Vector)), None)
    actor = next((p for p in parts if isinstance(p, unreal.Actor)), None)
    if actor is None:
        comp = next((p for p in parts if isinstance(p, unreal.PrimitiveComponent)), None)
        actor = comp.get_owner() if comp else None
    return location, actor


def main():
    if unreal.EditorLevelLibrary.get_game_world() is not None:
        raise RuntimeError("Stop Play-In-Editor before running this script")
    world = editor_world()
    if LEVEL_NAME not in world.get_path_name():
        raise RuntimeError("Open /Game/VehicleTemplate/Maps/Lvl_VehicleBasic first (current: %s)" % world.get_path_name())
    with open(MANIFEST, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    report["manifest_stats"] = manifest["stats"]

    materials = {name: ensure_material(name, rgb, rough) for name, (rgb, rough) in COLOURS.items()}
    log("Materials ready: %d" % len(materials))

    t0 = time.time()
    meshes = import_meshes(manifest)
    log("Imported %d meshes in %.1fs" % (len(meshes), time.time() - t0))
    for entry in manifest["meshes"]:
        configure_collision(meshes[entry["asset_name"]], entry["kind"] != "Markings")
    log("Collision configured (complex-as-simple on streets and buildings, none on markings)")

    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    old = []
    for actor in actors.get_all_level_actors():
        label = actor.get_actor_label()
        folder = str(actor.get_folder_path())
        if label.startswith(OLD_PREFIXES) or folder in OLD_FOLDERS:
            old.append(actor)
    if old:
        actors.destroy_actors(old)
    log("Removed %d old road/building actors" % len(old))
    report["removed_actors"] = len(old)

    solution = None
    placed = []
    errors = []
    with unreal.ScopedSlowTask(len(manifest["meshes"]), "Placing Belagavi street meshes") as task:
        task.make_dialog(False)
        for entry in manifest["meshes"]:
            task.enter_progress_frame(1, entry["asset_name"])
            mesh = meshes[entry["asset_name"]]
            actor = actors.spawn_actor_from_object(mesh, unreal.Vector(0, 0, 0), unreal.Rotator(0, 0, 0))
            kind = entry["kind"]
            folder = "BelagaviCity/" + ("Buildings" if kind.startswith("Buildings") else kind)
            actor.set_actor_label("Belagavi_%s_%d%d" % (kind, entry["tile"][0], entry["tile"][1]))
            actor.set_folder_path(folder)
            comp = actor.static_mesh_component
            comp.set_mobility(unreal.ComponentMobility.STATIC)
            if kind == "Streets":
                material = materials["MI_BelagaviRoad"]
            elif kind == "Markings":
                material = materials["MI_BelagaviMarking"]
            else:
                material = materials["MI_BelagaviBuilding_" + kind[len("Buildings"):]]
            for slot in range(max(1, comp.get_num_materials())):
                comp.set_material(slot, material)
            if kind == "Markings":
                comp.set_collision_profile_name("NoCollision")
                comp.set_editor_property("cast_shadow", False)
            else:
                comp.set_collision_profile_name("BlockAll")
            lo, hi = entry["bounds_min_cm"], entry["bounds_max_cm"]
            if solution is None:
                solution = solve_transform(actor, lo, hi)
                report["import_transform"] = {"error_cm": solution[0], "unit_scale": solution[1], "mirror_y": solution[2],
                                              "roll": solution[3], "pitch": solution[4], "yaw": solution[5]}
                log("Import transform: %s" % report["import_transform"])
            err = apply_transform(actor, solution, lo, hi)
            errors.append(err)
            if err > 5.0:
                warn("%s bounds off by %.1f cm" % (entry["asset_name"], err))
            placed.append(actor)
    report["placed_actors"] = len(placed)
    report["max_bounds_error_cm"] = max(errors) if errors else None
    log("Placed %d mesh actors (max bounds error %.2f cm)" % (len(placed), max(errors)))

    # Ground colour
    for actor in actors.get_all_level_actors():
        if actor.get_actor_label() == "Belagavi_Ground":
            actor.static_mesh_component.set_material(0, materials["MI_BelagaviGround"])

    # Verify the RL route lies on the new street surface
    road_top = manifest["road_top_cm"]
    checks = {"points": 0, "on_street": 0, "bad": []}
    for x, y in manifest["route_check_points_cm"]:
        hit = unreal.SystemLibrary.line_trace_single(world, unreal.Vector(x, y, 3000.0), unreal.Vector(x, y, -500.0),
                                                     unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, True, [],
                                                     unreal.DrawDebugTrace.NONE, True)
        location, actor = hit_info(hit)
        checks["points"] += 1
        label = actor.get_actor_label() if actor else None
        if location is not None and abs(location.z - road_top) < 2.0 and label and label.startswith("Belagavi_Streets"):
            checks["on_street"] += 1
        elif len(checks["bad"]) < 20:
            checks["bad"].append({"x": x, "y": y, "z": None if location is None else location.z, "actor": label})
    report["route_trace"] = checks
    log("Route trace: %d/%d samples hit the street surface at Z=%.0f" % (checks["on_street"], checks["points"], road_top))

    # Viewport camera behind the spawn so the result is visible immediately
    spawn = manifest["route_spawn"]
    sx, sy, _ = spawn["location_cm"]
    import math
    yaw = math.radians(spawn["yaw_deg"])
    cam = unreal.Vector(sx - math.cos(yaw) * 1800.0, sy - math.sin(yaw) * 1800.0, 900.0)
    unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).set_level_viewport_camera_info(
        cam, unreal.Rotator(roll=0.0, pitch=-18.0, yaw=spawn["yaw_deg"]))

    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()
    unreal.EditorAssetLibrary.save_directory("/Game/Belagavi", only_if_is_dirty=True, recursive=True)
    log("Level and assets saved")
    report["ok"] = checks["on_street"] == checks["points"]


try:
    main()
except Exception as exc:
    report["error"] = str(exc)
    report["traceback"] = traceback.format_exc()
    unreal.log_error("[BelagaviStreets] FAILED: " + str(exc))
finally:
    report["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_report()
    unreal.log_warning("[BelagaviStreets] Report: " + REPORT)
