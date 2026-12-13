import json
import math


def call(name, arguments):
    return execute_tool(name, json.dumps(arguments))


def trace(x, y, top=20000.0):
    return call("editor_toolset.toolsets.scene.SceneTools.trace_world", {
        "start": {"x": x, "y": y, "z": top},
        "end": {"x": x, "y": y, "z": 0.0},
    })["returnValue"]


def run():
    with open("Content/Python/belagavi_city.json", "r", encoding="utf-8") as source:
        city = json.load(source)
    counts = {}
    for name in ("Roads", "Buildings", "Ground"):
        actors = call("editor_toolset.toolsets.scene.SceneTools.get_actors_in_folder", {
            "folder_path": "BelagaviCity/" + name, "recursive": False,
        })["returnValue"]
        counts[name] = len(actors)
        if name == "Roads":
            first_road = actors[0]
        elif name == "Buildings":
            first_building = actors[0]
    old = {}
    for label in ("CircuitTrack", "LandscapeSplineActor", "SM_Cone", "SM_Tunnel"):
        old[label] = len(call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
            "name": label, "tag": "", "collision_channels": [],
        })["returnValue"])
    collision = {}
    for name, actor in (("road", first_road), ("building", first_building)):
        root = call("editor_toolset.toolsets.actor.ActorTools.get_root_component", {"actor": actor})["returnValue"]
        values = call("editor_toolset.toolsets.object.ObjectTools.get_properties", {
            "instance": root, "properties": ["BodyInstance", "OverrideMaterials", "Mobility"],
        })["returnValue"]
        collision[name] = json.loads(values)
    road_checks = []
    for road in city["roads"]:
        if road["name"] not in ("Khade Bazar", "Ramdev Galli", "Maruti Galli", "Kaktives Road", "Fort Road", "Kalmath Road", "Ramling Khind Galli"):
            continue
        for segment, (a, b) in enumerate(zip(road["points_m"], road["points_m"][1:])):
            x, y = (a[0] + b[0]) * 50.0, (a[1] + b[1]) * 50.0
            distance = trace(x, y)
            road_checks.append({
                "name": road["name"], "segment": segment,
                "hit_z_cm": None if distance is None else 20000.0 - distance,
                "expected_z_cm": city["road_top_m"] * 100.0,
            })
    building_checks = []
    for index in (0, 80, 160, 320, 480, 649):
        building = city["buildings"][index]
        x, y = building["center_m"][0] * 100.0, building["center_m"][1] * 100.0
        distance = trace(x, y)
        building_checks.append({
            "id": building["id"],
            "hit_z_cm": None if distance is None else 20000.0 - distance,
            "expected_z_cm": (city["ground_top_m"] + building["size_m"][2]) * 100.0,
        })
    starts = call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
        "name": "PlayerStart", "tag": "", "collision_channels": [],
    })["returnValue"]
    spawn_transform = call("editor_toolset.toolsets.actor.ActorTools.get_actor_transform", {
        "actor": starts[0],
    })["returnValue"]
    with open("RL/circuit_track_points.json", "r", encoding="utf-8") as source:
        expected_spawn = json.load(source)["spawn"]
    spawn = expected_spawn["location_cm"]
    spawn_clearance = call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
        "name": "Belagavi_Building", "tag": "", "collision_channels": ["ObjectTypeQuery1"],
        "bounds": {
            "min": {"x": spawn[0] - 250.0, "y": spawn[1] - 400.0, "z": spawn[2]},
            "max": {"x": spawn[0] + 250.0, "y": spawn[1] + 400.0, "z": spawn[2] + 300.0},
            "isValid": True,
        },
    })["returnValue"]
    return {
        "counts": counts, "old_circuit": old, "collision": collision,
        "road_checks": road_checks, "building_checks": building_checks,
        "spawn_transform": spawn_transform, "spawn_expected": expected_spawn,
        "building_overlaps_at_spawn": len(spawn_clearance),
    }
