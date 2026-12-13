import json
import math

CITY_PATH = "Content/Python/belagavi_city.json"
CUBE = "/Engine/BasicShapes/Cube"
MATERIAL = {"refPath": "/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"}


def call(name, arguments):
    return execute_tool(name, json.dumps(arguments))


def load_city():
    with open(CITY_PATH, "r", encoding="utf-8") as source:
        return json.load(source)


def road_boxes(city):
    boxes = []
    for road in city["roads"]:
        for segment, (a, b) in enumerate(zip(road["points_m"], road["points_m"][1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length < 0.01:
                continue
            boxes.append({
                "name": "Belagavi_Road_%s_%03d" % (road["id"], segment),
                "x": (a[0] + b[0]) * 50.0,
                "y": (a[1] + b[1]) * 50.0,
                "z": (city["road_top_m"] - 0.06) * 100.0,
                "width": (length + 0.2) * 100.0,
                "depth": road["width_m"] * 100.0,
                "height": 12.0,
                "yaw": math.degrees(math.atan2(dy, dx)),
                "folder": "BelagaviCity/Roads",
            })
    return boxes


def building_boxes(city):
    boxes = []
    for index, building in enumerate(city["buildings"]):
        width, depth, height = building["size_m"]
        boxes.append({
            "name": "Belagavi_Building_%03d_%s" % (index, building["id"]),
            "x": building["center_m"][0] * 100.0,
            "y": building["center_m"][1] * 100.0,
            "z": (city["ground_top_m"] + height * 0.5) * 100.0,
            "width": width * 100.0,
            "depth": depth * 100.0,
            "height": height * 100.0,
            "yaw": building["yaw_deg"],
            "folder": "BelagaviCity/Buildings",
        })
    return boxes


def add_box(box):
    actor = call("editor_toolset.toolsets.scene.SceneTools.add_to_scene_from_asset", {
        "asset_path": CUBE,
        "name": box["name"],
        "xform": {
            "location": {"x": box["x"], "y": box["y"], "z": box["z"]},
            "rotation": {"pitch": 0.0, "yaw": box["yaw"], "roll": 0.0},
            "scale": {"x": box["width"] / 100.0, "y": box["depth"] / 100.0, "z": box["height"] / 100.0},
        },
    })
    actor = actor["returnValue"]
    if actor.get("refPath") is None:
        raise RuntimeError("Failed to create " + box["name"])
    root = call("editor_toolset.toolsets.actor.ActorTools.get_root_component", {"actor": actor})["returnValue"]
    material_name = "MI_Belagavi" + ("Ground" if box["folder"].endswith("/Ground") else box["folder"].rsplit("/", 1)[-1][:-1])
    material = {"refPath": "/Game/Belagavi/Materials/%s.%s" % (material_name, material_name)}
    call("editor_toolset.toolsets.object.ObjectTools.set_properties", {
        "instance": root,
        "values": json.dumps({
            "OverrideMaterials": [material],
            "Mobility": "Static",
            "BodyInstance": {"CollisionEnabled": "QueryAndPhysics"},
        }),
    })
    call("editor_toolset.toolsets.scene.SceneTools.set_actor_folder", {
        "actor": actor, "folder_path": box["folder"],
    })
    return actor


def move_player_start(city):
    starts = call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
        "name": "PlayerStart", "tag": "", "collision_channels": [],
    })["returnValue"]
    if len(starts) != 1:
        raise RuntimeError("Expected one Player Start, found %d" % len(starts))
    position = city["spawn"]["location_cm"]
    call("editor_toolset.toolsets.actor.ActorTools.set_actor_transform", {
        "actor": starts[0],
        "xform": {
            "location": {"x": position[0], "y": position[1], "z": position[2]},
            "rotation": {"pitch": 0.0, "yaw": city["spawn"]["yaw_deg"], "roll": 0.0},
        },
        "worldspace": True,
    })
    return starts[0]


def run(kind="ground", start=0, count=100):
    city = load_city()
    if kind == "ground":
        probes = call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
            "name": "Belagavi_CollisionProbe", "tag": "", "collision_channels": [],
        })["returnValue"]
        for probe in probes:
            call("editor_toolset.toolsets.scene.SceneTools.remove_from_scene", {"actor": probe})
        extent = city["half_extent_m"] * 100.0 + 5000.0
        add_box({
            "name": "Belagavi_Ground", "x": 0.0, "y": 0.0,
            "z": city["ground_top_m"] * 50.0,
            "width": extent * 2.0, "depth": extent * 2.0, "height": city["ground_top_m"] * 100.0,
            "yaw": 0.0, "folder": "BelagaviCity/Ground",
        })
        player = move_player_start(city)
        return {"ground": 1, "player_start": player, "road_boxes": len(road_boxes(city)), "building_boxes": len(building_boxes(city))}
    if kind not in ("roads", "buildings"):
        raise ValueError("kind must be ground, roads, or buildings")
    boxes = road_boxes(city) if kind == "roads" else building_boxes(city)
    if start < 0 or count < 1 or start >= len(boxes):
        raise ValueError("Invalid batch range")
    batch = boxes[start:start + count]
    created = [add_box(box) for box in batch]
    return {"kind": kind, "start": start, "created": len(created), "next": start + len(created), "total": len(boxes), "first": created[0], "last": created[-1]}
