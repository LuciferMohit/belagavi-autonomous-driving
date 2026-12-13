"""
Track geometry for the Belagavi city circuit in the Driver project.
Supports a uniformly sampled closed route loaded from circuit_track_points.json.
"""

import json
import math
from pathlib import Path

import numpy as np

TRACK_DATA_PATH = str(Path(__file__).with_name("circuit_track_points.json"))

try:
    with open(TRACK_DATA_PATH, "r", encoding="utf-8") as f:
        _data = json.load(f)
    TRACK_NAME = _data.get("name", "Circuit Track")
    TRACK_LENGTH = float(_data["total_length"])
    _raw_points = _data["points"]
except Exception as e:
    raise RuntimeError(f"Failed to load circuit track points from {TRACK_DATA_PATH}: {e}")

NUM_POINTS = len(_raw_points)
TRACK_PTS_X = np.array([p["x"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_Y = np.array([p["y"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_Z = np.array([p["z"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_DIST = np.array([p["dist"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_TX = np.array([p["tx"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_TY = np.array([p["ty"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_YAW = np.array([p["yaw"] for p in _raw_points], dtype=np.float32)
TRACK_PTS_CURV = np.array([p["curvature"] for p in _raw_points], dtype=np.float32)

START_POS_X = float(_raw_points[0]["x"])
START_POS_Y = float(_raw_points[0]["y"])
START_POS_Z = float(_raw_points[0]["z"])
START_ROT_YAW = float(_raw_points[0]["yaw"])

ROAD_HALF_WIDTH = float(_data.get("road_half_width", 500.0))
LOOKAHEAD_DISTANCES = [500.0, 1000.0, 2000.0, 3500.0]  # 5m, 10m, 20m, 35m

def normalize_angle_deg(angle_deg):
    """Normalize angle to [-180, 180] degrees."""
    while angle_deg > 180.0:
        angle_deg -= 360.0
    while angle_deg < -180.0:
        angle_deg += 360.0
    return angle_deg

def progress_delta_m(previous_m, current_m):
    """Signed progress across the start line, in meters."""
    lap_m = TRACK_LENGTH / 100.0
    delta_m = float(current_m) - float(previous_m)
    if delta_m < -lap_m / 2:
        return delta_m + lap_m
    if delta_m > lap_m / 2:
        return delta_m - lap_m
    return delta_m

def find_nearest_track_point(pos_x, pos_y):
    """
    Finds nearest point along track spline with sub-meter vector projection.
    Returns: (dist_along_track, lateral_offset, road_yaw_deg, curvature, nearest_idx)
    """
    dx = TRACK_PTS_X - pos_x
    dy = TRACK_PTS_Y - pos_y
    dists_sq = dx * dx + dy * dy
    idx = int(np.argmin(dists_sq))

    tx = TRACK_PTS_TX[idx]
    ty = TRACK_PTS_TY[idx]
    base_dist = TRACK_PTS_DIST[idx]
    road_yaw = TRACK_PTS_YAW[idx]
    curv = TRACK_PTS_CURV[idx]

    rx = pos_x - TRACK_PTS_X[idx]
    ry = pos_y - TRACK_PTS_Y[idx]

    delta_s = rx * tx + ry * ty
    dist_along_track = (base_dist + delta_s) % TRACK_LENGTH

    # Normal vector N = (-ty, tx) pointing to car's left
    lateral_offset = -rx * ty + ry * tx

    return dist_along_track, lateral_offset, road_yaw, curv, idx

def get_track_point_at_distance(dist):
    d = dist % TRACK_LENGTH
    idx = int((d / TRACK_LENGTH) * NUM_POINTS) % NUM_POINTS
    return TRACK_PTS_X[idx], TRACK_PTS_Y[idx], TRACK_PTS_YAW[idx], TRACK_PTS_CURV[idx]

def compute_track_observation(pos_x, pos_y, pos_z, yaw_deg, vel_x, vel_y, vel_z, ang_vel_yaw):
    """
    Computes a 17-dimensional normalized observation vector from vehicle telemetry.
    """
    dist_along_track, lateral_offset, road_yaw_deg, current_curv, nearest_idx = find_nearest_track_point(pos_x, pos_y)
    progress_frac = dist_along_track / TRACK_LENGTH
    norm_lateral_offset = np.clip(lateral_offset / ROAD_HALF_WIDTH, -2.5, 2.5)

    heading_error_deg = normalize_angle_deg(yaw_deg - road_yaw_deg)
    heading_error_rad = math.radians(heading_error_deg)
    cos_heading = math.cos(heading_error_rad)
    sin_heading = math.sin(heading_error_rad)

    car_yaw_rad = math.radians(yaw_deg)
    fwd_speed = vel_x * math.cos(car_yaw_rad) + vel_y * math.sin(car_yaw_rad)
    lat_speed = -vel_x * math.sin(car_yaw_rad) + vel_y * math.cos(car_yaw_rad)

    norm_fwd_speed = fwd_speed / 1500.0  # 1500 cm/s = 54 km/h
    norm_lat_speed = lat_speed / 800.0
    norm_yaw_rate = ang_vel_yaw / 90.0

    lookahead_features = []
    lookahead_curvatures = []
    for d_ahead in LOOKAHEAD_DISTANCES:
        ahead_dist = dist_along_track + d_ahead
        ax, ay, ayaw, acurv = get_track_point_at_distance(ahead_dist)

        rel_x = ax - pos_x
        rel_y = ay - pos_y

        local_fwd = rel_x * math.cos(car_yaw_rad) + rel_y * math.sin(car_yaw_rad)
        local_right = -rel_x * math.sin(car_yaw_rad) + rel_y * math.cos(car_yaw_rad)

        lookahead_features.append(local_fwd / d_ahead)
        lookahead_features.append(local_right / d_ahead)
        lookahead_curvatures.append(acurv * 1000.0)

    obs = np.array([
        norm_fwd_speed,              # 0: Forward speed
        norm_lat_speed,              # 1: Lateral slip speed
        norm_yaw_rate,               # 2: Yaw rate
        norm_lateral_offset,         # 3: Centerline offset [-1, 1]
        cos_heading,                 # 4: Heading cos
        sin_heading,                 # 5: Heading sin
        progress_frac,               # 6: Lap progress [0, 1]
        lookahead_features[0],       # 7: Lookahead 5m Fwd
        lookahead_features[1],       # 8: Lookahead 5m Right
        lookahead_features[2],       # 9: Lookahead 10m Fwd
        lookahead_features[3],       # 10: Lookahead 10m Right
        lookahead_features[4],       # 11: Lookahead 20m Fwd
        lookahead_features[5],       # 12: Lookahead 20m Right
        lookahead_features[6],       # 13: Lookahead 35m Fwd
        lookahead_features[7],       # 14: Lookahead 35m Right
        lookahead_curvatures[1],     # 15: Curvature at +10m
        lookahead_curvatures[2],     # 16: Curvature at +20m
    ], dtype=np.float32)

    info = {
        "fwd_speed_kmh": (fwd_speed / 100.0) * 3.6,
        "lateral_offset_m": lateral_offset / 100.0,
        "heading_error_deg": heading_error_deg,
        "progress_m": dist_along_track / 100.0,
        "progress_frac": progress_frac,
        "is_off_track": abs(lateral_offset) > (ROAD_HALF_WIDTH + 80.0),
        "is_reversed": cos_heading < -0.3,
        "curvature": current_curv,
    }

    return obs, info

def compute_step_reward(prev_info, curr_info, action, dt=0.05):
    """
    Computes shaped reward for forward progress and braking before corners.
    Eliminates standing-still exploit by scaling lane-centering and heading rewards by velocity.
    """
    if prev_info is None:
        return 0.0, False, False

    fwd_kmh = curr_info["fwd_speed_kmh"]
    speed_factor = min(1.0, max(0.0, fwd_kmh / 30.0))  # 0 at standstill, 1.0 at >= 30 km/h

    # 1. Forward progress along track centerline (in meters)
    d_prog_m = progress_delta_m(prev_info["progress_m"], curr_info["progress_m"])

    r_progress = 6.0 * d_prog_m

    # 2. Lane centering reward - only awarded when moving forward!
    lat_norm = abs(curr_info["lateral_offset_m"]) / (ROAD_HALF_WIDTH / 100.0)
    r_centering = 1.2 * speed_factor * max(0.0, 1.0 - (lat_norm ** 2))

    # 3. Heading alignment reward - only awarded when moving forward!
    heading_cos = math.cos(math.radians(curr_info["heading_error_deg"]))
    r_heading = 0.8 * speed_factor * max(0.0, heading_cos)

    # 4. Safe cornering speed / tire grip penalty
    fwd_speed_ms = max(0.0, fwd_kmh / 3.6)
    curv = abs(curr_info["curvature"]) / 0.01  # 1/m
    lat_accel = (fwd_speed_ms ** 2) * curv     # m/s^2

    r_grip = 0.0
    if lat_accel > 8.0:
        r_grip = -0.5 * (lat_accel - 8.0)

    # 5. Standstill penalty: discourages idling
    r_standstill = -0.5 if fwd_kmh < 4.0 else 0.0

    # 6. Action smoothness
    steer, throttle, brake = action
    r_smooth = -0.05 * (steer ** 2)

    total_reward = r_progress + r_centering + r_heading + r_grip + r_standstill + r_smooth

    terminated = False
    truncated = False

    if curr_info["is_off_track"]:
        total_reward -= 80.0
        terminated = True
    elif curr_info["is_reversed"]:
        total_reward -= 40.0
        terminated = True

    return total_reward, terminated, truncated
