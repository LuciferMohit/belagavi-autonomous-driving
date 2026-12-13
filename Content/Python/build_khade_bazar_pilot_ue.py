"""Support the Khade Bazar pilot MCP build from Unreal's Python console."""

import json
import os
import traceback
from pathlib import Path

import unreal


ROOT = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))
NETWORK = ROOT / "SourceArt/KhadeBazarPilot/khade_bazar_network.json"
REPORT = ROOT / "Saved/khade_bazar_pilot_verification.json"
LEVEL = "/Game/KhadeBazarPilot/Maps/Lvl_KhadeBazarPilot"
MESHES = "/Game/KhadeBazarPilot/Streets"
MATERIALS = "/Game/KhadeBazarPilot/Materials"


def subsystem(cls):
    return unreal.get_editor_subsystem(cls)


def spawn(cls, name, location, rotation=None):
    actor = subsystem(unreal.EditorActorSubsystem).spawn_actor_from_class(
        cls, unreal.Vector(*location), rotation or unreal.Rotator())
    if actor is None:
        raise RuntimeError(f"Could not spawn {name}")
    actor.set_actor_label(name)
    actor.set_folder_path("Pilot setup")
    return actor


def load_network():
    return json.loads(NETWORK.read_text(encoding="utf-8"))


def world():
    return subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def assert_pilot():
    path = world().get_path_name().split(".")[0]
    if path != LEVEL:
        raise RuntimeError(f"Expected {LEVEL}; current level is {path}")


def prepare():
    """Create the isolated map, lighting, ground, and player start before MCP assembly."""
    if subsystem(unreal.UnrealEditorSubsystem).get_game_world() is not None:
        raise RuntimeError("Stop Play in Editor before building the pilot.")
    levels = subsystem(unreal.LevelEditorSubsystem)
    if unreal.EditorAssetLibrary.does_asset_exist(LEVEL):
        if world().get_path_name().split(".")[0] != LEVEL and not levels.load_level(LEVEL):
            raise RuntimeError(f"Could not load {LEVEL}")
    else:
        if unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages():
            raise RuntimeError("Save any open map edits before creating the pilot.")
        if not levels.new_level(LEVEL):
            raise RuntimeError(f"Could not create {LEVEL}")
    assert_pilot()
    existing = {actor.get_actor_label() for actor in subsystem(unreal.EditorActorSubsystem).get_all_level_actors()}
    network = load_network()
    if "Pilot Player Start" not in existing:
        spawn(unreal.PlayerStart, "Pilot Player Start", network["spawn_cm"],
              unreal.Rotator(yaw=network["spawn_yaw_deg"]))
    if "Pilot ground" not in existing:
        floor = spawn(unreal.StaticMeshActor, "Pilot ground", (-1600, 0, 40))
        mesh = floor.static_mesh_component
        mesh.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/Cube"))
        mesh.set_material(0, unreal.load_asset("/Game/Belagavi/Materials/MI_BelagaviGround"))
        floor.set_actor_scale3d(unreal.Vector(520, 335, 1))
    if "Pilot sun" not in existing:
        sun = spawn(unreal.DirectionalLight, "Pilot sun", (0, 0, 2500),
                    unreal.Rotator(pitch=-52, yaw=-42))
        light = sun.get_component_by_class(unreal.DirectionalLightComponent)
        light.set_intensity(4)
        light.set_editor_property("atmosphere_sun_light", True)
    if "Pilot sky" not in existing:
        spawn(unreal.SkyAtmosphere, "Pilot sky", (0, 0, 0))
    if "Pilot sky light" not in existing:
        sky = spawn(unreal.SkyLight, "Pilot sky light", (0, 0, 500))
        sky.get_component_by_class(unreal.SkyLightComponent).set_editor_property("real_time_capture", True)
    concrete_path = f"{MATERIALS}/MI_KhadePilot_Concrete"
    if not unreal.EditorAssetLibrary.does_asset_exist(concrete_path):
        concrete = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            "MI_KhadePilot_Concrete", MATERIALS, unreal.MaterialInstanceConstant,
            unreal.MaterialInstanceConstantFactoryNew())
        editor = unreal.MaterialEditingLibrary
        editor.set_material_instance_parent(concrete, unreal.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
        editor.set_material_instance_vector_parameter_value(
            concrete, "Color", unreal.LinearColor(0.23, 0.225, 0.21, 1.0))
        editor.set_material_instance_scalar_parameter_value(concrete, "Roughness", 0.92)
        editor.update_material_instance(concrete)
        unreal.EditorAssetLibrary.save_loaded_asset(concrete)
    levels.save_current_level()
    unreal.log_warning("[Khade Pilot] Map and scene setup are ready for MCP mesh placement.")


def trace(xy):
    x, y = xy
    hit = unreal.SystemLibrary.line_trace_single(
        world(), unreal.Vector(x, y, 300), unreal.Vector(x, y, 20),
        unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, False, [], unreal.DrawDebugTrace.NONE, True)
    if hit is None:
        return None, None
    fields = hit.to_tuple()
    point = next(value for value in fields if isinstance(value, unreal.Vector))
    actor = next((value for value in fields if isinstance(value, unreal.Actor)), None)
    return (actor.get_actor_label() if actor else None), round(point.z, 2)


def verify():
    """Validate the saved map using the simple traces used for vehicle collision."""
    assert_pilot()
    network = load_network()
    actors = {actor.get_actor_label(): actor for actor in subsystem(unreal.EditorActorSubsystem).get_all_level_actors()}
    report = {"level": LEVEL, "meshes": [], "lane_traces": len(network["trace_xy_cm"]),
              "spawn_traces": 1, "failures": [],
              "width_probes": []}
    try:
        for entry in network["meshes"]:
            actor = actors[entry["name"]]
            component = actor.static_mesh_component
            mesh = component.get_editor_property("static_mesh")
            if not mesh.get_path_name().startswith(f"{MESHES}/"):
                raise RuntimeError(f"Unexpected pilot mesh {mesh.get_path_name()}")
            origin, extent = actor.get_actor_bounds(False)
            actual = [[getattr(origin, axis) - getattr(extent, axis) for axis in "xyz"],
                      [getattr(origin, axis) + getattr(extent, axis) for axis in "xyz"]]
            expected = entry["bounds_cm"]
            error = max(abs(a - b) for actual_side, expected_side in zip(actual, expected)
                        for a, b in zip(actual_side, expected_side))
            if error > 1.0:
                raise RuntimeError(f"{entry['name']} bounds differ by {error:.2f} cm")
            report["meshes"].append({"actor": entry["name"], "max_bounds_error_cm": round(error, 3)})
        for xy in network["trace_xy_cm"] + [network["spawn_cm"][:2]]:
            label, z = trace(xy)
            if label != "SM_KhadePilot_Asphalt" or abs(z - network["road_z_cm"]) > 0.2:
                report["failures"].append({"xy_cm": xy, "actor": label, "z": z})
        for check in network["width_checks"]:
            inside = [trace(p) for p in check["inside_cm"]]
            outside = [trace(p) for p in check["outside_cm"]]
            ok = all(name == "SM_KhadePilot_Asphalt" for name, _ in inside) and all(
                name == "SM_KhadePilot_Curbs" for name, _ in outside)
            report["width_probes"].append({"street": check["street"], "inboard": inside, "outboard": outside})
            if not ok:
                report["failures"].append({"width_probe_failed": check["street"]})
        if report["failures"]:
            raise RuntimeError(f"{len(report['failures'])} failed pilot collision checks")
        report["ok"] = True
        unreal.log_warning("[Khade Pilot] All lane, junction, width and spawn traces passed.")
    except Exception:
        report["ok"] = False
        report["error"] = traceback.format_exc()
        raise
    finally:
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if os.environ.get("DRIVER_KHADE_PILOT_MODE") == "verify":
        if not subsystem(unreal.LevelEditorSubsystem).load_level(LEVEL):
            raise RuntimeError(f"Could not load {LEVEL}")
        verify()
    else:
        prepare()
