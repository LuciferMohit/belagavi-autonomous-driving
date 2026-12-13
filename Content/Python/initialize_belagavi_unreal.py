import json


def call(name, arguments):
    return execute_tool(name, json.dumps(arguments))


def make_materials():
    colors = {"Road": (0.075, 0.085, 0.095), "Building": (0.42, 0.32, 0.22), "Ground": (0.17, 0.22, 0.13)}
    materials = {}
    for name, rgb in colors.items():
        path = "/Game/Belagavi/Materials/MI_Belagavi" + name
        instance = {"refPath": path + ".MI_Belagavi" + name}
        if not call("editor_toolset.toolsets.asset.AssetTools.exists", {"path": path})["returnValue"]:
            call("editor_toolset.toolsets.material_instance.MaterialInstanceTools.create", {
                "folder_path": "/Game/Belagavi/Materials", "asset_name": "MI_Belagavi" + name,
                "parent": {"refPath": "/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"},
            })
            call("editor_toolset.toolsets.material_instance.MaterialInstanceTools.set_vector_parameter", {
                "instance": instance, "name": "Color",
                "value": {"r": rgb[0], "g": rgb[1], "b": rgb[2], "a": 1.0},
            })
            call("editor_toolset.toolsets.material_instance.MaterialInstanceTools.set_scalar_parameter", {
                "instance": instance, "name": "Roughness", "value": 0.9,
            })
        materials[name] = instance
    return materials


def run():
    level = call("editor_toolset.toolsets.scene.SceneTools.get_current_level", {})["returnValue"]
    if level != "/Game/VehicleTemplate/Maps/Lvl_VehicleBasic":
        raise RuntimeError("Expected the main Lvl_VehicleBasic level, got " + level)
    actors = call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
        "name": "", "tag": "", "collision_channels": [],
    })["returnValue"]
    removed = []
    player_start = None
    for actor in actors:
        path = actor["refPath"]
        if path.split(".")[-1].startswith("PersistentLevel.Belagavi_") and "CollisionProbe" not in path:
            raise RuntimeError("City actors already exist; refusing to duplicate them")
        label = call("editor_toolset.toolsets.actor.ActorTools.get_label", {"actor": actor})["returnValue"]
        old_track_object = (
            label in ("CircuitTrack", "LandscapeSplineActor", "SM_Tunnel")
            or label.startswith("SM_Cone")
            or label in ("Cube", "Cube3", "Cube4", "Cube5")
        )
        if old_track_object:
            call("editor_toolset.toolsets.scene.SceneTools.remove_from_scene", {"actor": actor})
            removed.append(label)
        elif label == "PlayerStart":
            player_start = actor
    if player_start is None:
        raise RuntimeError("Existing Player Start was not found")
    materials = make_materials()
    return {"level": level, "removed": removed, "materials": materials, "player_start": player_start}
