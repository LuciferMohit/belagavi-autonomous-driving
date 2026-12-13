"""
Unreal Engine In-Editor Vehicle RL Controller Bridge.
Runs inside Unreal Editor (PIE) to stream telemetry to the PPO Agent and apply driving actions.
"""

import unreal
import socket
import json
import math
import time
from pathlib import Path

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 9876
CONTROL_PERIOD = 0.05
BRIDGE_VERSION = 3   # the trainer only accepts bridges that report this version

with (Path(__file__).resolve().parents[2] / "RL/circuit_track_points.json").open("r", encoding="utf-8") as track_file:
    TRACK_DATA = json.load(track_file)
START_LOCATION = unreal.Vector(*TRACK_DATA["spawn"]["location_cm"])
START_ROTATION = unreal.Rotator(pitch=0.0, yaw=TRACK_DATA["spawn"]["yaw_deg"], roll=0.0)

def is_object_valid(obj):
    if obj is None:
        return False
    try:
        return unreal.SystemLibrary.is_valid(obj)
    except:
        return False

class VehicleRLBridge:
    def __init__(self):
        self.sock = None
        self.rfile = None
        self.vehicle = None
        self.movement = None
        self.mesh = None
        self.tick_handle = None
        self.last_connect_try = 0.0
        self.is_connected = False
        self.step_count = 0
        self.control_elapsed = CONTROL_PERIOD
        self.was_in_pie = False

    def disconnect(self):
        self.is_connected = False
        if self.rfile:
            self.rfile.close()
            self.rfile = None
        if self.sock:
            self.sock.close()
            self.sock = None

    def try_connect(self):
        now = time.time()
        if now - self.last_connect_try < 2.0:
            return False
        self.last_connect_try = now

        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(0.5)
            self.sock.connect((SERVER_HOST, SERVER_PORT))
            # The trainer pauses for several seconds during each PPO update; a short timeout
            # would drop the link permanently (the trainer only accepts one connection).
            self.sock.settimeout(60.0)
            self.rfile = self.sock.makefile("r", encoding="utf-8")
            self.is_connected = True
            unreal.log_warning(f"[RL Agent] Connected to PPO Driver Server on {SERVER_HOST}:{SERVER_PORT}")
            return True
        except Exception:
            self.disconnect()
            return False

    def find_vehicle(self):
        world = unreal.EditorLevelLibrary.get_game_world()
        if not world:
            return False

        pawn = unreal.GameplayStatics.get_player_pawn(world, 0)
        if not is_object_valid(pawn):
            return False

        self.vehicle = pawn
        self.movement = pawn.get_component_by_class(unreal.ChaosWheeledVehicleMovementComponent)
        self.mesh = pawn.get_component_by_class(unreal.SkeletalMeshComponent)
        if self.movement:
            # Chaos default: brake on a stopped car engages reverse. Training/reset must never reverse.
            for prop in ("reverse_as_brake", "b_reverse_as_brake"):
                try:
                    self.movement.set_editor_property(prop, False)
                    break
                except Exception:
                    pass
        unreal.log_warning(f"[RL Agent] Attached to active car: {self.vehicle.get_name()}")
        return True

    def reset_vehicle(self):
        if not is_object_valid(self.vehicle):
            return

        if self.movement:
            self.movement.set_throttle_input(0.0)
            self.movement.set_steering_input(0.0)
            self.movement.set_brake_input(0.0)
            self.movement.set_handbrake_input(True)

        # teleport=True moves the simulated physics body with the actor; without it the Chaos body
        # stays where it crashed and every following episode starts off-track.
        self.vehicle.set_actor_location_and_rotation(START_LOCATION, START_ROTATION, False, True)
        if self.mesh:
            self.mesh.set_physics_linear_velocity(unreal.Vector(0.0, 0.0, 0.0))
            self.mesh.set_physics_angular_velocity_in_degrees(unreal.Vector(0.0, 0.0, 0.0))
            try:
                self.mesh.set_all_physics_linear_velocity(unreal.Vector(0.0, 0.0, 0.0))
            except Exception:
                pass
        if self.movement:
            try:
                self.movement.stop_movement_immediately()
            except Exception:
                pass
        self.step_count = 0
        self.control_elapsed = CONTROL_PERIOD

    def tick(self, delta_time):
        # Only the most recently started bridge may act (stopping old ones does not always unregister them).
        if getattr(unreal, "_belagavi_bridge_owner", None) != id(self):
            self.disconnect()
            return
        world = unreal.EditorLevelLibrary.get_game_world()
        is_pie = world is not None

        if not is_pie:
            if self.was_in_pie:
                unreal.log_warning("[RL Agent] Play session ended.")
                self.was_in_pie = False
                self.disconnect()
                self.vehicle = None
            return

        self.was_in_pie = True

        # Check vehicle reference
        if not is_object_valid(self.vehicle):
            if not self.find_vehicle():
                return

        # Check server connection
        if not self.is_connected:
            if not self.try_connect():
                return

        self.control_elapsed += delta_time
        if self.control_elapsed < CONTROL_PERIOD:
            return
        delta_time = self.control_elapsed
        self.control_elapsed = 0.0

        # 1. Extract telemetry
        loc = self.vehicle.get_actor_location()
        rot = self.vehicle.get_actor_rotation()
        vel = self.vehicle.get_velocity()

        ang_vel_yaw = 0.0
        if self.mesh:
            ang = self.mesh.get_physics_angular_velocity_in_degrees()
            ang_vel_yaw = ang.z

        telemetry = {
            "pos": [loc.x, loc.y, loc.z],
            "rot": [rot.pitch, rot.yaw, rot.roll],
            "vel": [vel.x, vel.y, vel.z],
            "ang_vel_yaw": ang_vel_yaw,
            "dt": delta_time,
            "v": BRIDGE_VERSION,
        }

        # 2. Send telemetry line and receive action line
        try:
            line_out = json.dumps(telemetry) + "\n"
            self.sock.sendall(line_out.encode("utf-8"))

            line_in = self.rfile.readline()
            if not line_in:
                raise ConnectionResetError("Server closed connection")

            action_data = json.loads(line_in.strip())
            steer = float(action_data.get("steer", 0.0))
            throttle = float(action_data.get("throttle", 0.0))
            brake = float(action_data.get("brake", 0.0))
            reset = bool(action_data.get("reset", False))
            hud = action_data.get("hud")
            if hud:
                try:
                    unreal.SystemLibrary.print_string(world, hud, True, False, unreal.LinearColor(0.2, 1.0, 0.3, 1.0), 1.5, "rl_hud")
                except Exception:
                    try:
                        unreal.SystemLibrary.print_string(world, hud, True, False, unreal.LinearColor(0.2, 1.0, 0.3, 1.0), 1.5)
                    except Exception:
                        pass

            hold = bool(action_data.get("hold", False))
            if reset:
                self.reset_vehicle()
            elif self.movement:
                if hold:
                    self.movement.set_throttle_input(0.0)
                    self.movement.set_brake_input(0.0)
                    self.movement.set_steering_input(0.0)
                    self.movement.set_handbrake_input(True)
                else:
                    fwd = vel.x * math.cos(math.radians(rot.yaw)) + vel.y * math.sin(math.radians(rot.yaw))
                    use_handbrake = brake > 0.05 and throttle <= 0.0 and fwd < 100.0   # never brake into reverse
                    self.movement.set_handbrake_input(use_handbrake)
                    self.movement.set_steering_input(steer)
                    self.movement.set_throttle_input(throttle)
                    self.movement.set_brake_input(0.0 if use_handbrake else brake)

            self.step_count += 1

        except Exception as e:
            self.disconnect()
            # trainer gone: never leave the last throttle/brake applied
            if self.movement:
                try:
                    self.movement.set_throttle_input(0.0)
                    self.movement.set_brake_input(0.0)
                    self.movement.set_steering_input(0.0)
                    self.movement.set_handbrake_input(True)
                except Exception:
                    pass

    def start(self):
        unreal._belagavi_bridge_owner = id(self)
        if not self.tick_handle:
            self.tick_handle = unreal.register_slate_post_tick_callback(self.tick)
            unreal.log_warning("[RL Agent] Active! Press Play in Editor to start.")

    def stop(self):
        if self.tick_handle:
            unreal.unregister_slate_post_tick_callback(self.tick_handle)
            self.tick_handle = None
        self.disconnect()
        unreal.log_warning("[RL Agent] Stopped.")

# Stop EVERY previous bridge instance, wherever it lives (the editor's startup run of this file and
# later imports/reloads use different namespaces). Two live bridges both connect to the trainer and the
# extra one blocks the game thread waiting for replies that never come.
import gc as _gc
for _obj in list(_gc.get_objects()):
    try:
        if type(_obj).__name__ == "VehicleRLBridge" and hasattr(_obj, "stop"):
            _obj.stop()
    except Exception:
        pass

active_rl_bridge = VehicleRLBridge()
active_rl_bridge.start()
