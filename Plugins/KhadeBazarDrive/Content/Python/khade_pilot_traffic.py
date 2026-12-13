"""Repeatable signal and three left-lane traffic actors in the Khade Bazar PIE world."""
import math
import unreal

from khade_pilot_route import START_INSET_CM

EAST = "Khade Bazar East"
WEST = "Khade Bazar West"
RED_SECONDS = 25
GREEN_SECONDS = 38
AMBER_SECONDS = 3
EGO_NOSE = 235.0
FOLLOW_GAP = 235.0

BLACK = (0.025, 0.027, 0.029)
GLASS = (0.16, 0.36, 0.43)
YELLOW = (0.94, 0.57, 0.025)
GREEN = (0.035, 0.35, 0.12)
WHITE = (0.83, 0.85, 0.79)
RED = (0.75, 0.055, 0.035)


class Traffic:
    def __init__(self, world, network, build=False):
        self.build = build
        self.part_index = 0
        self.world = world
        self.actors = {a.get_actor_label(): a for a in
                       unreal.GameplayStatics.get_all_actors_of_class(world, unreal.StaticMeshActor)
                       if a.get_actor_label().startswith("KB Traffic ")}
        self.z = network.data["road_z_cm"]
        self.path, _ = network.route(EAST, WEST)
        self.line = network.paths[network.departures[EAST]].length - START_INSET_CM - 95
        self.meshes = {shape: unreal.load_asset("/Engine/BasicShapes/" + shape)
                       for shape in ("Cube", "Sphere", "Cylinder")}
        self.material = unreal.load_asset("/Engine/BasicShapes/BasicShapeMaterial")
        self.cars = []
        self.elapsed = 0.0
        self.active_approach = False
        self.reason = ""
        self.gap = None
        self.leader_speed = None
        self.passed = False
        self.last_light = None
        self.lamps = {}
        self.spawn_signal()
        self.set_lights()

    def part(self, name, xyz, dimensions, color, shape="Cube", yaw=0, roll=0, parent=None):
        self.part_index += 1
        label = f"KB Traffic {self.part_index:02d} {name}"
        actor = self.actors.get(label)
        if actor is None:
            if not self.build:
                raise RuntimeError("Missing pilot traffic actor: " + label)
            actor = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).spawn_actor_from_class(
                unreal.StaticMeshActor, unreal.Vector(*xyz), unreal.Rotator(yaw=yaw, roll=roll))
            actor.set_actor_label(label)
            actor.set_folder_path("Pilot Traffic")
            self.actors[label] = actor
        if not parent:
            actor.set_actor_location_and_rotation(unreal.Vector(*xyz), unreal.Rotator(yaw=yaw, roll=roll), False, True)
        actor.set_actor_hidden_in_game(False)
        mesh = actor.static_mesh_component
        mesh.set_mobility(unreal.ComponentMobility.MOVABLE)
        mesh.set_static_mesh(self.meshes[shape])
        mesh.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        if parent:
            keep = unreal.AttachmentRule.KEEP_RELATIVE
            actor.attach_to_actor(parent, "None", keep, keep, keep, False)
            actor.set_actor_relative_location(unreal.Vector(*xyz), False, True)
            actor.set_actor_relative_rotation(unreal.Rotator(roll=roll, yaw=yaw), False, True)
        actor.set_actor_scale3d(unreal.Vector(*(d / 100 for d in dimensions)))
        if self.build:
            folder = "/Game/KhadeBazarPilot/Traffic"
            if name == "Signal Red":
                color = (1, 0.008, 0.002)
            key = "MI_Traffic_" + "".join(f"{int(v*255):02x}" for v in color)
            path = folder + "/" + key
            mat = unreal.load_asset(path) if unreal.EditorAssetLibrary.does_asset_exist(path) else None
            if mat is None:
                mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
                    key, folder, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
                unreal.MaterialEditingLibrary.set_material_instance_parent(mat, self.material)
                unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(mat, "Color", unreal.LinearColor(*color, 1))
                unreal.MaterialEditingLibrary.update_material_instance(mat)
                unreal.EditorAssetLibrary.save_loaded_asset(mat)
            mesh.set_material(0, mat)
            return actor, mat
        mat = mesh.create_dynamic_material_instance(0, self.material)
        mat.set_vector_parameter_value("Color", unreal.LinearColor(*color, 1))
        return actor, mat

    def spawn_signal(self):
        x, y = self.path.sample(self.line)
        yaw = self.path.yaw(self.line)
        rad = math.radians(yaw)
        left = math.sin(rad), -math.cos(rad)
        self.part("Khade east approach stop line", (x, y, self.z + 2), (40, 320, 3), WHITE, yaw=yaw)
        setback = 255 if self.world.get_name().endswith("Lvl_VehicleBasic") else 235
        sx, sy = x + setback * left[0], y + setback * left[1]
        self.part("Signal pole", (sx, sy, self.z + 160), (15, 15, 320), BLACK, "Cylinder")
        self.part("Signal housing", (sx, sy, self.z + 330), (37, 56, 142), BLACK, yaw=yaw)
        for name, dz in (("Red", 374), ("Amber", 330), ("Green", 286)):
            _, self.lamps[name] = self.part("Signal " + name,
                (sx - 22 * math.cos(rad), sy - 22 * math.sin(rad), self.z + dz),
                (16, 35, 35), BLACK, "Sphere", yaw=yaw)

    def set_lights(self):
        t = self.elapsed % (RED_SECONDS + GREEN_SECONDS + AMBER_SECONDS)
        self.light = "Red" if t < RED_SECONDS else "Green" if t < RED_SECONDS + GREEN_SECONDS else "Amber"
        if not self.build and self.last_light != self.light:
            for name, color in (("Red", (1, 0.008, 0.002)), ("Amber", (1, 0.55, 0.003)),
                                ("Green", (0.01, 1, 0.055))):
                self.lamps[name].set_vector_parameter_value("Color", unreal.LinearColor(
                    *(color if name == self.light else BLACK), 1))
            self.last_light = self.light

    def vehicle(self, name, distance, half, lag):
        # An unscaled movable root keeps all body dimensions in centimetres.
        root, _ = self.part(name, (*self.path.sample(distance), self.z), (100, 100, 100), BLACK)
        root.static_mesh_component.set_visibility(False)
        parts = []
        def body(label, xyz, size, color, shape="Cube", roll=0):
            actor, _ = self.part(name + " " + label, xyz, size, color, shape, roll=roll, parent=root)
            parts.append(actor)
        if name == "Auto-rickshaw":
            body("lower body", (-16, 0, 62), (204, 122, 56), GREEN)
            body("rear bench", (-62, 0, 102), (34, 108, 45), BLACK)
            body("windscreen", (68, 0, 122), (9, 110, 65), GLASS)
            body("canopy", (-8, 0, 161), (196, 139, 20), YELLOW)
            for side in (-60, 60):
                body("canopy pillar", (-94, side, 122), (8, 8, 70), YELLOW)
            wheels = [(102, 0), (-79, -65), (-79, 65)]
        elif name == "City scooter":
            body("footboard", (3, 0, 32), (122, 39, 12), BLACK)
            body("rear fairing", (-39, 0, 53), (83, 50, 44), RED, "Sphere")
            body("saddle", (-31, 0, 76), (80, 44, 14), BLACK)
            body("front apron", (53, 0, 67), (22, 46, 76), RED)
            body("handlebars", (52, 0, 107), (13, 65, 8), BLACK)
            body("rider", (-10, 0, 108), (36, 42, 61), GREEN, "Sphere")
            body("helmet", (-2, 0, 149), (32, 32, 35), BLACK, "Sphere")
            wheels = [(65, 0), (-65, 0)]
        else:
            body("body", (0, 0, 64), (342, 151, 65), WHITE)
            body("glazing", (-16, 0, 110), (204, 131, 58), GLASS)
            body("roof", (-20, 0, 141), (189, 135, 10), WHITE)
            for side in (-66, 66):
                body("door pillar", (-14, side, 110), (12, 5, 53), BLACK)
                body("tail lamp", (-172, side * 0.8, 73), (5, 26, 17), RED)
            wheels = [(x, y) for x in (-108, 104) for y in (-73, 73)]
        for x, y in wheels:
            body("wheel", (x, y, 26), (52, 52, 16), BLACK, "Cylinder", roll=90)
        root.set_actor_rotation(unreal.Rotator(yaw=self.path.yaw(distance)), True)
        return dict(name=name, root=root, parts=parts, distance=distance, speed=0.0, half=half, lag=lag)

    def reset(self, start, populated):
        for car in self.cars:
            for actor in [*car["parts"], car["root"]]:
                actor.set_actor_hidden_in_game(True)
        self.cars.clear()
        self.part_index = 6
        for label, actor in self.actors.items():
            if int(label.split()[2]) > self.part_index:
                actor.set_actor_hidden_in_game(True)
        self.elapsed = 0
        self.passed = False
        self.reason = ""
        self.gap = None
        self.leader_speed = None
        self.active_approach = start == EAST
        self.set_lights()
        if self.active_approach and populated:
            rear = self.line - 70
            for name, half, lag in (("Auto-rickshaw", 135, 1), ("City scooter", 92, 2.5),
                                    ("Compact hatchback", 173, 4)):
                self.cars.append(self.vehicle(name, rear - half, half, lag))
                rear -= 2 * half + 210

    def tick(self, dt):
        self.elapsed += dt
        self.set_lights()
        for car in self.cars:
            if self.elapsed < RED_SECONDS + car["lag"]:
                continue
            car["speed"] = min(540, car["speed"] + 95 * dt)
            car["distance"] = min(self.path.length, car["distance"] + car["speed"] * dt)
            root = car["root"]
            d = car["distance"]
            root.set_actor_location_and_rotation(unreal.Vector(*self.path.sample(d), self.z),
                                                 unreal.Rotator(yaw=self.path.yaw(d)), False, True)
            if d >= self.path.length - 500:
                root.set_actor_hidden_in_game(True)
                for actor in car["parts"]:
                    actor.set_actor_hidden_in_game(True)

    def constraint(self, progress, route):
        self.reason, self.gap, self.leader_speed = "", None, None
        if not self.active_approach:
            return None
        if progress + EGO_NOSE >= self.line:
            self.passed = True
        limit = None
        if not self.passed and self.light != "Green":
            limit = self.line - EGO_NOSE - 65
            self.reason = self.light + " light"
        for car in self.cars:
            if car["distance"] >= self.path.length - 500:
                continue
            loc = car["root"].get_actor_location()
            # Both paths share the same east approach. Reject actors on a different exit.
            d, lateral = route.project((loc.x, loc.y), min(route.length, car["distance"]))
            if lateral > 135 or d <= progress:
                continue
            gap = d - progress - EGO_NOSE - car["half"]
            if self.gap is None or gap < self.gap:
                self.gap = gap
                self.leader_speed = car["speed"]
                stop = progress + gap - FOLLOW_GAP
                if limit is None or stop < limit:
                    limit = stop
                    self.reason = "Behind " + car["name"]
        return limit

    def state(self, progress):
        return dict(light=self.light, time_s=round(self.elapsed, 2), reason=self.reason,
                    stop_line_clearance_m=round((self.line-progress-EGO_NOSE)/100, 3)
                    if self.active_approach else None,
                    gap_m=round(self.gap/100, 3) if self.gap is not None else None,
                    leader_speed_kmh=round(self.leader_speed * 0.036, 3) if self.leader_speed is not None else None,
                    vehicles=[car["name"] for car in self.cars])
