"""
Unreal Vehicle Environment Interface.
Gym-compatible environment for both live Unreal Engine streaming and calibrated physics simulation.
"""

import socket
import json
import time
import math
import numpy as np

BRIDGE_VERSION = 3
from track_math import (
    TRACK_PTS_X, TRACK_PTS_Y, TRACK_PTS_YAW, NUM_POINTS,
    compute_track_observation,
    compute_step_reward,
    START_POS_X,
    START_POS_Y,
    START_POS_Z,
    START_ROT_YAW,
    ROAD_HALF_WIDTH,
    normalize_angle_deg
)

class UnrealVehicleEnv:
    def __init__(self, mode="sim", host="127.0.0.1", port=9876, max_episode_steps=6000,
                 random_start=False, action_delay=1, seed=None):
        self.mode = mode  # "socket" (connected to Unreal Engine) or "sim" (calibrated physics)
        # Sim only: start anywhere on the loop (so the whole route is learned) and apply each action one
        # control step late, which matches the one-tick lag of the live Unreal socket bridge.
        self.random_start = random_start
        self.action_delay = action_delay
        self.rng = np.random.default_rng(seed)
        self.pending_actions = []
        self.hud_text = None   # socket mode: shown on the Unreal viewport by the bridge
        self.host = host
        self.port = port
        self.max_episode_steps = max_episode_steps
        self.current_step = 0
        self.standstill_steps = 0
        
        # State variables
        self.pos_x = START_POS_X
        self.pos_y = START_POS_Y
        self.pos_z = START_POS_Z
        self.yaw = START_ROT_YAW
        self.vel_x = 0.0
        self.vel_y = 0.0
        self.vel_z = 0.0
        self.speed = 0.0
        self.ang_vel_yaw = 0.0
        self.collision_count = None
        self.prev_info = None

        # Socket variables
        self.server_sock = None
        self.client_sock = None
        self.client_file = None
        
        if self.mode == "socket":
            self._init_socket()

    def _init_socket(self):
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((self.host, self.port))
        self.server_sock.listen(8)
        self.pending_line = None
        print(f"[UnrealVehicleEnv] Waiting for Unreal Engine vehicle to connect on {self.host}:{self.port}...")
        while True:
            client, addr = self.server_sock.accept()
            reader = client.makefile("r", encoding="utf-8")
            try:
                client.settimeout(5.0)
                first = reader.readline()
                client.settimeout(None)
                version = json.loads(first).get("v", 0) if first else 0
            except Exception:
                version = 0
            if version >= BRIDGE_VERSION:
                self.client_sock, self.client_file, self.pending_line = client, reader, first.strip()
                break
            print(f"[UnrealVehicleEnv] Rejected stale Unreal bridge (version {version}) from {addr}")
            try: client.close()
            except Exception: pass
        # Only one bridge may drive the car: stop accepting further connections.
        self.server_sock.close()
        self.server_sock = None
        print(f"[UnrealVehicleEnv] Unreal Engine connected from {addr} (bridge v{version})!")

    def _recv_line(self):
        if self.pending_line is not None:
            line, self.pending_line = self.pending_line, None
            return line
        line = self.client_file.readline()
        if not line:
            raise ConnectionError("Unreal closed the connection (Play stopped?)")
        return line.strip()

    def _send(self, payload):
        self.client_sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))

    def _apply_telemetry(self, telemetry):
        self.pos_x, self.pos_y, self.pos_z = telemetry["pos"]
        self.yaw = telemetry["rot"][1]
        self.vel_x, self.vel_y, self.vel_z = telemetry["vel"]
        self.ang_vel_yaw = telemetry.get("ang_vel_yaw", 0.0)
        self.collision_count = telemetry.get("collision_count")

    def reset(self):
        self.current_step = 0
        self.standstill_steps = 0
        self.prev_info = None
        self.pending_actions = []

        if self.mode == "socket":
            # Lockstep protocol: every line we send is answered by exactly one telemetry line.
            # Keep the car braked until telemetry confirms it is back at the start and settled
            # (the first reply after a reset is always stale, pre-reset telemetry).
            hold = {"steer": 0.0, "throttle": 0.0, "brake": 0.0, "hold": True, "reset": False}
            settled = 0
            for attempt in range(400):
                self._send({"reset": True} if attempt % 100 == 0 else hold)
                telemetry = json.loads(self._recv_line())
                self._apply_telemetry(telemetry)
                near = math.hypot(self.pos_x - START_POS_X, self.pos_y - START_POS_Y) < 300.0
                slow = math.sqrt(self.vel_x ** 2 + self.vel_y ** 2 + self.vel_z ** 2) < 30.0
                settled = settled + 1 if (near and slow) else 0
                if settled >= 6:
                    break
            else:
                raise RuntimeError("Unreal car did not return to the start after repeated resets")
        else:
            self.pos_x, self.pos_y, self.pos_z = START_POS_X, START_POS_Y, START_POS_Z
            self.yaw = START_ROT_YAW
            self.speed = 0.0
            if self.random_start:
                idx = int(self.rng.integers(0, NUM_POINTS))
                yaw = float(TRACK_PTS_YAW[idx])
                lateral = float(self.rng.uniform(-80.0, 80.0))
                nx, ny = -math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
                self.pos_x = float(TRACK_PTS_X[idx]) + nx * lateral
                self.pos_y = float(TRACK_PTS_Y[idx]) + ny * lateral
                self.yaw = normalize_angle_deg(yaw + float(self.rng.uniform(-8.0, 8.0)))
                self.speed = float(self.rng.uniform(0.0, 600.0))
            self.vel_x = self.speed * math.cos(math.radians(self.yaw))
            self.vel_y = self.speed * math.sin(math.radians(self.yaw))
            self.vel_z = 0.0
            self.ang_vel_yaw = 0.0

        obs, info = compute_track_observation(
            self.pos_x, self.pos_y, self.pos_z,
            self.yaw, self.vel_x, self.vel_y, self.vel_z,
            self.ang_vel_yaw
        )
        self.prev_info = info
        info["collision_count"] = self.collision_count
        return obs, info

    def step(self, action):
        """
        action: [steering (-1 to 1), throttle (0 to 1), brake (0 to 1)]
        """
        self.current_step += 1
        steer = float(action[0])
        throttle = float(action[1])
        brake = float(action[2])

        if self.mode == "socket":
            payload = {"steer": steer, "throttle": throttle, "brake": brake, "reset": False}
            if self.hud_text:
                payload["hud"] = self.hud_text
                self.hud_text = None
            self._send(payload)
            self._apply_telemetry(json.loads(self._recv_line()))
        else:
            if self.action_delay > 0:
                self.pending_actions.append((steer, throttle, brake))
                if len(self.pending_actions) > self.action_delay:
                    steer, throttle, brake = self.pending_actions.pop(0)
                else:
                    steer, throttle, brake = 0.0, 0.0, 0.0
            # Calibrated Chaos Sports Car Physics Model (dt = 0.05s = 20Hz)
            dt = 0.05
            
            # 1. Longitudinal acceleration (Engine Drive vs Braking vs Drag)
            max_accel = 750.0    # 7.5 m/s^2 (~0-100 km/h in 3.7s)
            max_brake = 1350.0   # 13.5 m/s^2 heavy ABS braking
            rolling_resist = 50.0
            air_drag = 0.00045

            long_accel = (throttle * max_accel) - (brake * max_brake) - rolling_resist - (air_drag * (self.speed ** 2))
            self.speed = max(0.0, self.speed + long_accel * dt)

            # 2. Tire Lateral Grip & Steering Response
            max_steer_rad = math.radians(32.0)
            steer_angle_rad = steer * max_steer_rad

            wheelbase = 280.0
            if abs(self.speed) > 1.0:
                raw_yaw_rate_rad = (self.speed / wheelbase) * math.tan(steer_angle_rad)
                max_lat_accel = 950.0  # ~0.97g peak tire grip
                max_omega_rad = max_lat_accel / max(1.0, self.speed)
                clamped_yaw_rate_rad = np.clip(raw_yaw_rate_rad, -max_omega_rad, max_omega_rad)
                self.ang_vel_yaw = math.degrees(clamped_yaw_rate_rad)
            else:
                self.ang_vel_yaw = 0.0

            # 3. Position update
            self.yaw = normalize_angle_deg(self.yaw + self.ang_vel_yaw * dt)
            car_yaw_rad = math.radians(self.yaw)

            self.vel_x = self.speed * math.cos(car_yaw_rad)
            self.vel_y = self.speed * math.sin(car_yaw_rad)

            self.pos_x += self.vel_x * dt
            self.pos_y += self.vel_y * dt

        # Compute observations and reward
        obs, curr_info = compute_track_observation(
            self.pos_x, self.pos_y, self.pos_z,
            self.yaw, self.vel_x, self.vel_y, self.vel_z,
            self.ang_vel_yaw
        )

        reward, terminated, _ = compute_step_reward(self.prev_info, curr_info, [steer, throttle, brake])
        reason = None
        if terminated:
            reason = "off track" if curr_info["is_off_track"] else "wrong way"
        
        # Idle / standstill detection. In live Unreal mode this also ends episodes where the
        # car is pinned against a building or wall (no collision telemetry yet).
        standstill_limit = 30 if self.mode == "sim" else 60   # 1.5 s sim, 3 s live
        grace = 0 if self.mode == "sim" else 40               # live car starts from rest after reset
        if self.current_step > grace and curr_info["fwd_speed_kmh"] < 2.0:
            self.standstill_steps += 1
            if self.standstill_steps > standstill_limit:
                terminated = True
                reward -= 20.0
                if reason is None:
                    reason = "stuck"
        else:
            self.standstill_steps = 0

        truncated = self.current_step >= self.max_episode_steps
        curr_info["termination_reason"] = reason or ("timeout" if truncated else None)
        curr_info["collision_count"] = self.collision_count

        self.prev_info = curr_info
        return obs, reward, terminated, truncated, curr_info

    def close(self):
        if self.client_file:
            self.client_file.close()
        if self.client_sock:
            self.client_sock.close()
        if self.server_sock:
            self.server_sock.close()
