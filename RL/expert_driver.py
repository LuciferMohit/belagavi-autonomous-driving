"""
Scripted reference driver for the Belagavi loop (pure pursuit + curvature speed planning).

Used only as a teacher: its actions label states for behaviour-cloning pre-training of the PPO policy,
which is then fine-tuned with PPO. The demo itself runs the neural-network policy, not this controller.
"""

import math

import numpy as np

from track_math import (TRACK_LENGTH, TRACK_PTS_CURV, NUM_POINTS, find_nearest_track_point,
                        get_track_point_at_distance)

WHEELBASE_CM = 280.0
MAX_STEER_DEG = 32.0
V_MAX_KMH = 38.0
A_LAT = 2.6          # m/s^2 comfortable cornering
A_BRAKE = 3.5        # m/s^2 planning deceleration
SPACING_CM = TRACK_LENGTH / NUM_POINTS


def target_speed_ms(dist_cm, horizon_m=35.0):
    v_cap = V_MAX_KMH / 3.6
    best = v_cap
    for s_m in range(0, int(horizon_m) + 1, 1):
        idx = int(((dist_cm + s_m * 100.0) % TRACK_LENGTH) / SPACING_CM) % NUM_POINTS
        curv = abs(float(TRACK_PTS_CURV[idx])) * 100.0      # 1/m
        v_corner = math.sqrt(A_LAT / max(curv, 1e-4))
        v_allowed = math.sqrt(v_corner ** 2 + 2.0 * A_BRAKE * s_m)
        best = min(best, v_allowed)
    return max(3.0, best)


def expert_action(pos_x, pos_y, yaw_deg, vel_x, vel_y):
    yaw = math.radians(yaw_deg)
    fwd = vel_x * math.cos(yaw) + vel_y * math.sin(yaw)          # cm/s
    dist, lateral, road_yaw, curv, idx = find_nearest_track_point(pos_x, pos_y)
    lookahead = 450.0 + 0.45 * max(0.0, fwd)                     # cm
    tx, ty, _, _ = get_track_point_at_distance(dist + lookahead)
    dx, dy = tx - pos_x, ty - pos_y
    local_x = dx * math.cos(yaw) + dy * math.sin(yaw)
    local_y = -dx * math.sin(yaw) + dy * math.cos(yaw)
    ld = max(100.0, math.hypot(local_x, local_y))
    delta = math.atan2(2.0 * WHEELBASE_CM * local_y, ld * ld)
    steer = float(np.clip(math.degrees(delta) / MAX_STEER_DEG, -1.0, 1.0))

    v_target = target_speed_ms(dist) * 100.0                     # cm/s
    err = v_target - fwd
    if err >= 0:
        throttle, brake = float(np.clip(0.25 + err / 400.0, 0.0, 1.0)), 0.0
    else:
        throttle, brake = 0.0, float(np.clip(-err / 300.0, 0.0, 1.0))
    if err < 0 and err > -60.0:
        throttle, brake = 0.0, 0.0                               # coast inside a small band
    return np.array([steer, throttle, brake], dtype=np.float32)
