"""Native Unreal route panel and Chaos vehicle control for the Khade Bazar PIE map."""

import gc
import json
import math
from pathlib import Path
import traceback

import unreal
import toolset_registry

from khade_pilot_traffic import Traffic
from khade_pilot_route import CITY_CRUISE_CM_S, PILOT_CRUISE_CM_S, LOCATIONS, RoadNetwork, RouteFollower


PILOT_MAP = "Lvl_KhadeBazarPilot"
CITY_MAP = "Lvl_VehicleBasic"
WIDGET_ASSET = "/Game/KhadeBazarPilot/UI/WBP_KhadeRouteMenu"
DATA = Path(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())) / (
    "SourceArt/KhadeBazarPilot/khade_bazar_network.json"
)
DARK = (0.018, 0.031, 0.052, 0.97)
MAP_BG = (0.009, 0.016, 0.027, 1.0)
TEXT = (0.82, 0.91, 1.0, 1.0)
MUTED = (0.44, 0.60, 0.76, 1.0)
TEAL = (0.03, 0.70, 0.61, 1.0)
AMBER = (0.88, 0.43, 0.10, 1.0)
WINDOW = None
TICK = None
FAILED_WORLD = None


def rgba(color):
    return unreal.LinearColor(*color)


def place(canvas, child, x, y, width, height):
    slot = canvas.add_child_to_canvas(child)
    slot.set_position(unreal.Vector2D(x, y))
    slot.set_size(unreal.Vector2D(width, height))


def road_network(world):
    data = json.loads(DATA.read_text(encoding="utf-8"))
    if world.get_name().endswith(CITY_MAP):
        # City coordinates of OSM node 2106705832, the pilot layout's local origin.
        # The city convention has north along +Y. Reverse paired paths after reflecting
        # so the car still drives on its left in the Unreal world.
        def city_points(points):
            return [(9552.776605 + x, 5697.878220 - y) for x, y in points]

        for street in data["streets"]:
            street["centerline_cm"] = city_points(street["centerline_cm"])
        opposite = {(lane["section"], lane["from"], lane["to"]): lane["id"] for lane in data["lanes"]}
        lanes = {lane["id"]: lane for lane in data["lanes"]}
        reverse = {key: opposite[lane["section"], lane["to"], lane["from"]] for key, lane in lanes.items()}
        paths = {key: city_points(lane["points_cm"][::-1]) for key, lane in lanes.items()}
        for key, lane in lanes.items():
            lane["points_cm"] = paths[reverse[key]]
        for turn in data["turns"]:
            turn["from_lane"], turn["to_lane"] = reverse[turn["to_lane"]], reverse[turn["from_lane"]]
            turn["points_cm"] = city_points(turn["points_cm"][::-1])
    return RoadNetwork(data)


class RoutePanel:
    def __init__(self, widget, world, player, pawn, movement):
        self.widget = widget
        self.world = world
        self.player = player
        self.pawn = pawn
        self.movement = movement
        self.skeletal_mesh = pawn.get_component_by_class(unreal.SkeletalMeshComponent)
        self.network = road_network(world)
        if world.get_name().endswith(CITY_MAP):
            from belagavi_traffic import CityTraffic
            self.traffic = CityTraffic(world, self.network)
        else:
            self.traffic = Traffic(world, self.network)
        self.last_game_time = unreal.GameplayStatics.get_time_seconds(world)
        self.physics_step_limit = unreal.get_default_object(unreal.PhysicsSettings).get_editor_property(
            "max_physics_delta_time")
        self.populated = True
        self.path = None
        self.lane_ids = []
        self.follower = None
        self.phase = "Preview"
        self.selected = None
        self.previous_line_draw = 0.0
        self.sim_time = 0.0
        self.settle_time = 0.0
        self.navigation_speed = 0.0
        self.baseline_bridge = None

        tree = next((item for item in unreal.ObjectIterator(unreal.WidgetTree)
                     if item.get_outer() == widget), None)
        root = unreal.find_object(tree, "CanvasPanel_0") if tree else None
        if not isinstance(root, unreal.CanvasPanel):
            raise RuntimeError("The pilot menu is missing its CanvasPanel_0 root.")
        self.outer = tree
        card = self.make(unreal.Border)
        card.set_brush_color(rgba(DARK))
        place(root, card, 23, 27, 358, 468)
        layout = self.make(unreal.CanvasPanel)
        card.set_content(layout)
        self.label(layout, "Belagavi Route" if world.get_name().endswith(CITY_MAP) else "Khade Bazar Route", 18, 12, 320, 32, 20, TEXT)
        self.label(layout, "Start", 18, 53, 120, 20, 12, MUTED)
        self.label(layout, "Destination", 185, 53, 138, 20, 12, MUTED)
        self.start = self.dropdown(layout, 18, 76, "Khade Bazar East")
        self.destination = self.dropdown(layout, 185, 76, "Khade Bazar West")
        self.summary = self.label(layout, "", 18, 123, 322, 24, 12, TEXT)
        backdrop = self.make(unreal.Border)
        backdrop.set_brush_color(rgba(MAP_BG))
        place(layout, backdrop, 18, 154, 322, 163)
        self.map = self.make(unreal.CanvasPanel)
        backdrop.set_content(self.map)
        self.map.set_visibility(unreal.SlateVisibility.HIT_TEST_INVISIBLE)
        self.drive_button = self.button(layout, "Drive", 18, 333, 158, 37, TEAL, self.drive)
        self.reset_button = self.button(layout, "Reset", 185, 333, 155, 37,
                                        (0.12, 0.21, 0.35, 1.0), self.reset)
        self.status_label = self.label(layout, "Preview ready", 18, 383, 322, 24, 12, MUTED)
        self.traffic_button = self.button(layout, "Traffic on / off", 18, 416, 155, 31, TEAL, self.toggle_traffic)
        self.traffic_label = self.label(layout, "Traffic on", 185, 418, 155, 26, 12, TEXT)
        self.picker = None
        self.card = card
        self.pin_start = self.label(layout, "", 18, 76, 155, 35, 12, TEAL)
        self.pin_end = self.label(layout, "", 185, 76, 155, 35, 12, AMBER)
        self.status_text = "Preview ready"
        self.refresh()
        if world.get_name().endswith(CITY_MAP):
            import importlib, city_picker
            self.picker = importlib.reload(city_picker).Picker(self,root)
        player.set_editor_property("show_mouse_cursor", True)
        unreal.WidgetLibrary.set_input_mode_ui_only_ex(player, None)
        pawn.disable_input(player)
        if world.get_name().endswith(PILOT_MAP):
            self.take_control()

    def take_control(self):
        self.apply_controls(0, 0, 0, True)
        # The fixed-loop trainer and the pilot must never drive the same pawn.
        # Pause only the already loaded baseline bridge and resume it when this PIE world closes.
        owner = getattr(unreal, "_belagavi_bridge_owner", None)
        if owner:
            bridges = [candidate for candidate in gc.get_objects() if id(candidate) == owner]
            if bridges and getattr(bridges[0], "tick_handle", None):
                self.baseline_bridge = bridges[0]
                self.baseline_bridge.stop()

    def make(self, cls):
        return unreal.new_object(cls, outer=self.outer)

    def text(self, value, size, color):
        label = self.make(unreal.TextBlock)
        label.set_text(value)
        font = label.get_editor_property("font")
        font.set_editor_property("size", size)
        label.set_font(font)
        label.set_color_and_opacity(unreal.SlateColor(specified_color=rgba(color)))
        label.set_visibility(unreal.SlateVisibility.HIT_TEST_INVISIBLE)
        return label

    def label(self, canvas, value, x, y, w, h, size, color):
        label = self.text(value, size, color)
        place(canvas, label, x, y, w, h)
        return label

    def dropdown(self, canvas, x, y, selected):
        control = self.make(unreal.ComboBoxString)
        font = control.get_editor_property("font")
        font.set_editor_property("size", 13)
        control.set_editor_property("font", font)
        for name in LOCATIONS:
            control.add_option(name)
        control.set_selected_option(selected)
        place(canvas, control, x, y, 155, 35)
        return control

    def button(self, canvas, title, x, y, w, h, color, callback):
        button = self.make(unreal.Button)
        button.set_background_color(rgba(color))
        label = self.text(title, 13, (0.98, 1.0, 1.0, 1.0))
        slot = button.add_child(label)
        slot.set_horizontal_alignment(unreal.HorizontalAlignment.H_ALIGN_CENTER)
        slot.set_vertical_alignment(unreal.VerticalAlignment.V_ALIGN_CENTER)
        button.on_clicked.add_callable(callback)
        place(canvas, button, x, y, w, h)
        return button

    def set_status(self, text):
        if self.status_text != text:
            self.status_text = text
            self.status_label.set_text(text)

    def line(self, a, b, width, color):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if math.hypot(dx, dy) < 0.15:
            return
        segment = self.make(unreal.Border)
        segment.set_brush_color(rgba(color))
        segment.set_render_transform_pivot(unreal.Vector2D(0, 0.5))
        segment.set_render_transform_angle(math.degrees(math.atan2(dy, dx)))
        place(self.map, segment, a[0], a[1] - width / 2, math.hypot(dx, dy) + 0.5, width)

    def draw_map(self):
        if self.picker and self.picker.custom:
            return self.picker.paint(self.map,322,163,True)
        self.map.clear_children()
        streets = [street["centerline_cm"] for street in self.network.data["streets"]]
        xs, ys = zip(*(point for street in streets for point in street))
        scale = min(284.0 / (max(xs) - min(xs)), 136.0 / (max(ys) - min(ys)))
        mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

        def map_point(point):
            return 161.0 + (point[0] - mx) * scale, 81.5 + (point[1] - my) * scale

        for street in streets:
            for a, b in zip(street, street[1:]):
                self.line(map_point(a), map_point(b), 3.2, (0.12, 0.21, 0.32, 1.0))
        if self.path:
            samples = max(2, math.ceil(self.path.length / 320.0))
            path = [map_point(self.path.sample(self.path.length * i / samples)) for i in range(samples + 1)]
            for a, b in zip(path, path[1:]):
                self.line(a, b, 2.8, TEAL)
            for point, color in ((path[0], TEAL), (path[-1], AMBER)):
                mark = self.make(unreal.Border)
                mark.set_brush_color(rgba(color))
                place(self.map, mark, point[0] - 4, point[1] - 4, 8, 8)

    def refresh(self):
        if self.picker and self.picker.custom:
            return
        choice = self.start.get_selected_option(), self.destination.get_selected_option()
        if self.selected == choice:
            return
        self.selected = choice
        self.traffic.reset(choice[0], self.populated and choice[0] != choice[1])
        self.follower = None
        self.phase = "Preview"
        try:
            self.path, self.lane_ids = self.network.route(*choice)
        except ValueError as exc:
            self.path = None
            self.lane_ids = []
            self.summary.set_text(str(exc))
            self.set_status("Select two different locations.")
        else:
            names = [self.network.lanes[lane]["street"] for lane in self.lane_ids]
            count = len({name for name in names})
            self.summary.set_text(f"{self.path.length / 100.0:.0f} m  •  {count} street{'s' if count != 1 else ''}")
            self.set_status("Preview ready")
        self.drive_button.set_is_enabled(self.path is not None)
        self.draw_map()

    def apply_controls(self, steer, throttle, brake, hold):
        self.movement.set_steering_input(float(steer))
        self.movement.set_throttle_input(float(throttle))
        self.movement.set_brake_input(float(brake))
        self.movement.set_handbrake_input(bool(hold))

    def place_at_start(self):
        x, y = self.path.points[0]
        road_z = self.network.data["road_z_cm"]
        self.apply_controls(0, 0, 0, True)
        self.pawn.set_actor_location_and_rotation(unreal.Vector(x, y, road_z + 65.0),
                                                  unreal.Rotator(yaw=self.path.yaw(0)), False, True)
        self.skeletal_mesh.set_physics_linear_velocity(unreal.Vector())
        self.skeletal_mesh.set_physics_angular_velocity_in_degrees(unreal.Vector())

    def toggle_traffic(self):
        if self.phase in ("Settling", "Driving"):
            return
        self.populated = not self.populated
        self.traffic.reset(self.selected[0], self.populated and self.path is not None)
        self.traffic_label.set_text("Traffic on" if self.populated else "Signal only")

    def drive(self):
        if self.phase in ("Driving", "Settling"):
            return
        self.refresh()
        if self.path is None:
            return
        if self.picker:
            self.picker.close()
        self.take_control()
        self.place_at_start()
        self.traffic.reset(self.selected[0], self.populated)
        self.traffic_button.set_is_enabled(False)
        cruise = CITY_CRUISE_CM_S if self.world.get_name().endswith(CITY_MAP) else PILOT_CRUISE_CM_S
        self.follower = RouteFollower(self.path, cruise)
        if self.picker and self.picker.custom:
            self.follower.timeout_s=max(240,self.path.length/150+120)
        self.live_ai = None
        if self.world.get_name().endswith(CITY_MAP) and "-BelagaviAI" in unreal.SystemLibrary.get_command_line().split():
            import belagavi_live
            import importlib
            self.live_ai = importlib.reload(belagavi_live).Driver(self)
            self.summary.set_text(f"RLAIF  #{self.live_ai.update}   /   Live Chaos drive")
        self.phase = "Settling"
        self.settle_time = 0.0
        self.navigation_speed = 0.0
        self.start.set_is_enabled(False)
        self.destination.set_is_enabled(False)
        self.drive_button.set_is_enabled(False)
        self.set_status("At the selected start")

    def reset(self):
        self.traffic.reset(self.selected[0], self.populated and self.path is not None)
        self.traffic_button.set_is_enabled(True)
        self.apply_controls(0, 0, 0, True)
        if self.path:
            self.place_at_start()
        self.phase = "Preview"
        self.follower = None
        self.start.set_is_enabled(True)
        self.destination.set_is_enabled(True)
        self.drive_button.set_is_enabled(self.path is not None)
        self.set_status("Preview ready" if self.path else "Select two different locations.")

    def finish(self):
        self.traffic_button.set_is_enabled(True)
        self.phase = self.follower.status
        self.apply_controls(0, 0, 0, True)
        self.start.set_is_enabled(True)
        self.destination.set_is_enabled(True)
        self.drive_button.set_is_enabled(True)
        if self.phase == "Arrived":
            self.set_status(f"Arrived at {self.selected[1]}")
        else:
            self.set_status("Stopped before arrival. Reset to retry.")

    def draw_route_world(self):
        if self.path is None:
            return
        z = self.network.data["road_z_cm"] + 3.0
        samples = max(1, math.ceil(self.path.length / 500.0))
        points = [unreal.Vector(*self.path.sample(self.path.length * i / samples), z) for i in range(samples + 1)]
        for a, b in zip(points, points[1:]):
            unreal.SystemLibrary.draw_debug_line(self.world, a, b, rgba(TEAL), 0.19, 7.0)
        goal = unreal.Vector(*self.path.points[-1], z)
        unreal.SystemLibrary.draw_debug_line(self.world, goal, goal + unreal.Vector(0, 0, 145), rgba(AMBER), 0.19, 12)

    def tick(self):
        # Chaos caps each physics step when the editor is throttled in the background.
        # Keep the signal, the queue and the driver's timers on the same simulation clock.
        now = unreal.GameplayStatics.get_time_seconds(self.world)
        dt = max(0.0, now - self.last_game_time)
        self.last_game_time = now
        if self.physics_step_limit > 0:
            dt = min(dt, self.physics_step_limit)
        if dt == 0:
            return
        self.traffic.tick(dt)
        self.sim_time += dt
        if self.sim_time - self.previous_line_draw > 0.13:
            self.draw_route_world()
            self.previous_line_draw = self.sim_time
        if self.phase not in ("Settling", "Driving"):
            self.refresh()
            return
        velocity = self.pawn.get_velocity()
        speed = math.hypot(velocity.x, velocity.y)
        self.navigation_speed = speed
        if self.phase == "Settling":
            self.settle_time += dt
            if self.settle_time >= 1.2:
                self.phase = "Driving"
            else:
                return
        location = self.pawn.get_actor_location()
        yaw = self.pawn.get_actor_rotation().yaw
        stop = self.traffic.constraint(self.follower.progress, self.path)
        if self.live_ai:
            self.live_ai.decide(self, (location.x, location.y), speed, dt)
        controls = self.follower.update((location.x, location.y), yaw, speed, dt, stop)
        self.apply_controls(*controls)
        if self.follower.status != "Driving":
            self.finish()
            if self.live_ai:
                self.live_ai.finish(self)
        else:
            remaining = max(0, self.path.length - self.follower.progress) / 100.0
            title = self.live_ai.action if self.live_ai else "Driving"
            self.set_status(f"{title}  •  {speed * 0.036:.0f} km/h  •  {remaining:.0f} m left")

    def close(self):
        if self.baseline_bridge is not None:
            self.baseline_bridge.start()

    def state(self):
        position = self.pawn.get_actor_location()
        velocity = self.pawn.get_velocity()
        path = self.path
        follower = self.follower
        return {
            "model": self.live_ai.info if getattr(self,"live_ai",None) and self.follower else None,
            "city_pins":self.picker.pins if self.picker and self.picker.custom else [],
            "world": self.world.get_name(),
            "phase": self.phase,
            "traffic_enabled": self.populated,
            "traffic": self.traffic.state(follower.progress if follower else 0),
            "message": self.status_text,
            "start": self.selected[0],
            "destination": self.selected[1],
            "distance_m": round(path.length / 100, 2) if path else None,
            "route_lanes": self.lane_ids,
            "preview_points": len(path.points) if path else 0,
            "speed_kmh": round(math.hypot(velocity.x, velocity.y) * 0.036, 3),
            "progress_m": round(follower.progress / 100.0, 2) if follower else None,
            "destination_error_m": round(math.dist((position.x, position.y), path.points[-1]) / 100, 3) if path else None,
            "max_offset_m": round(follower.worst_offset / 100, 3) if follower else None,
            "drive_time_s": round(follower.running_s, 2) if follower else None,
        }


def is_driving_map(world):
    return world is not None and world.get_name().endswith((PILOT_MAP, CITY_MAP))


def on_tick(dt):
    global WINDOW, FAILED_WORLD
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()
    if not is_driving_map(world):
        if WINDOW is not None:
            WINDOW.close()
            WINDOW = None
        FAILED_WORLD = None
        return
    if world == FAILED_WORLD:
        return
    try:
        if WINDOW is None:
            player = unreal.GameplayStatics.get_player_controller(world, 0)
            pawn = unreal.GameplayStatics.get_player_pawn(world, 0)
            if player is None or pawn is None:
                return
            movement = pawn.get_component_by_class(unreal.ChaosWheeledVehicleMovementComponent)
            blueprint = unreal.load_asset(WIDGET_ASSET)
            if movement is None or blueprint is None:
                return
            widgets = unreal.WidgetLibrary.get_all_widgets_of_class(world, blueprint.generated_class(), True)
            if not widgets:
                return
            WINDOW = RoutePanel(widgets[0], world, player, pawn, movement)
            unreal.log("[Khade Pilot] Native route panel ready")
        WINDOW.tick()
    except Exception:
        unreal.log_error("[Khade Pilot] " + traceback.format_exc())
        if WINDOW is not None:
            WINDOW.apply_controls(0, 0, 0, True)
        FAILED_WORLD = world


def active_panel():
    if WINDOW is None or not is_driving_map(unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()):
        raise RuntimeError("Play the Belagavi city or Khade Bazar pilot level and wait for its route menu.")
    return WINDOW


@unreal.uclass()
class KhadePilotTools(unreal.ToolsetDefinition):
    """Query and operate the route menu of the Khade Bazar pilot in Play in Editor."""

    @toolset_registry.tool_call
    @staticmethod
    def install_city_layout() -> str:
        """Fit imported street meshes and traffic to the open main Belagavi level."""
        from belagavi_layout import apply_layout
        editor = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        world = editor.get_editor_world()
        if editor.get_game_world() or world.get_name() != CITY_MAP:
            raise RuntimeError("Open Belagavi and stop Play first.")
        return json.dumps(apply_layout(world, road_network(world)))

    @toolset_registry.tool_call
    @staticmethod
    def build_traffic() -> str:
        """Build the Khade Bazar east approach traffic in the active driving level."""
        editor = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        world = editor.get_editor_world()
        if editor.get_game_world() or not is_driving_map(world):
            raise RuntimeError("Open the Belagavi city or pilot level and stop Play before building traffic.")
        if world.get_name() == CITY_MAP:
            host = unreal.load_class(None, "/Game/KhadeBazarPilot/UI/BP_KhadeRouteMenuHost.BP_KhadeRouteMenuHost_C")
            if not unreal.GameplayStatics.get_all_actors_of_class(world, host):
                actor = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).spawn_actor_from_class(host, unreal.Vector())
                actor.set_actor_label("Belagavi Route Menu")
        traffic = Traffic(world, road_network(world), build=True)
        traffic.reset("Khade Bazar East", True)
        if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level():
            raise RuntimeError("Could not save the active driving level.")
        return str(len(traffic.actors))

    @toolset_registry.tool_call
    @staticmethod
    def route_status() -> str:
        """Return the displayed pilot trip and its vehicle telemetry as JSON."""
        return json.dumps(active_panel().state())

    @toolset_registry.tool_call
    @staticmethod
    def select_trip(start: str, destination: str) -> str:
        """Choose named locations in the pilot's visible route menu and refresh the preview.

        Args:
            start: A named departure from the pilot menu.
            destination: A named arrival from the pilot menu.
        """
        panel = active_panel()
        if panel.phase in ("Settling", "Driving"):
            raise RuntimeError("Reset the current trip before selecting another.")
        if start not in LOCATIONS or destination not in LOCATIONS:
            raise ValueError(f"Available locations: {', '.join(LOCATIONS)}")
        if panel.picker:
            panel.picker.named()
        panel.start.set_selected_option(start)
        panel.destination.set_selected_option(destination)
        panel.refresh()
        return json.dumps(panel.state())

    @toolset_registry.tool_call
    @staticmethod
    def city_pin(x: float, y: float, first: bool) -> str:
        """Place a city pin on the full north-up map in normalized coordinates.

        Args:
            x: West to east from zero to one.
            y: North to south from zero to one.
            first: Begin a new selection at this point.
        """
        panel=active_panel()
        if not panel.picker or panel.phase in ("Driving","Settling"):
            raise RuntimeError("Open the main city map and finish the current trip.")
        view=panel.picker
        view.open()
        if first:view.clear()
        view.zoom_out()
        view.pick(x,y)
        return json.dumps(panel.state())

    @toolset_registry.tool_call
    @staticmethod
    def toggle_traffic() -> str:
        """Toggle the pilot menu between queued traffic and signal-only drives."""
        panel = active_panel()
        if panel.traffic_button.get_is_enabled():
            panel.traffic_button.on_clicked.broadcast()
        return json.dumps(panel.state())

    @toolset_registry.tool_call
    @staticmethod
    def drive_trip() -> str:
        """Click Drive on the pilot's current preview and return the resulting status."""
        panel = active_panel()
        if panel.drive_button.get_is_enabled():
            panel.drive_button.on_clicked.broadcast()
        return json.dumps(panel.state())

    @toolset_registry.tool_call
    @staticmethod
    def reset_trip() -> str:
        """Click Reset to brake the car and return it to the selected start."""
        panel = active_panel()
        panel.reset_button.on_clicked.broadcast()
        return json.dumps(panel.state())


def install():
    global TICK
    if TICK is None:
        TICK = unreal.register_slate_post_tick_callback(on_tick)
        registry = unreal.ToolsetRegistry
        if registry.is_available() and not registry.is_toolset_class_registered(KhadePilotTools):
            registry.register_toolset_class(KhadePilotTools)
        unreal.log("[Khade Pilot] Route controls registered for Play in Editor")
