"""
Live demo: the trained policy drives the sports car around the Belagavi loop inside Unreal (PIE).

  1. python run_live_agent.py [checkpoint]      (default: demo/belagavi_demo_policy.pt)
  2. In Unreal's Python box:  import importlib, init_unreal; importlib.reload(init_unreal)
  3. Press Play. The car is reset to the loop start and the network takes over.

Steering, throttle and brake come from the neural-network policy (deterministic mean action).
A safety governor only ever *reduces* throttle / adds brake above SPEED_CAP_KMH. Off-track, wrong-way
or stuck episodes are reset automatically and counted. Telemetry: checkpoints/live_demo_log.csv.
"""

import csv
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppo_agent import PPOAgent  # noqa: E402
from track_math import TRACK_LENGTH, progress_delta_m  # noqa: E402
from unreal_env import UnrealVehicleEnv  # noqa: E402

SPEED_CAP_KMH = 38.0
LAP_M = TRACK_LENGTH / 100.0
DEFAULT_CKPT = os.path.join(HERE, "demo", "belagavi_demo_policy.pt")


def governed(action, speed_kmh):
    steer, throttle, brake = float(action[0]), float(action[1]), float(action[2])
    if speed_kmh > SPEED_CAP_KMH:
        over = speed_kmh - SPEED_CAP_KMH
        throttle = 0.0
        brake = max(brake, min(1.0, 0.15 + over / 15.0))
    return np.array([steer, throttle, brake], dtype=np.float32)


def main():
    ckpt = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CKPT
    print("=" * 78)
    print("  BELAGAVI CITY - LIVE RL DRIVER (Unreal Engine 5.8)")
    print(f"  Policy: {ckpt}")
    print(f"  Loop: {LAP_M:.0f} m | speed cap {SPEED_CAP_KMH:.0f} km/h")
    print("=" * 78)
    agent = PPOAgent(state_dim=17, action_dim=3, device="cpu")
    agent.load(ckpt)
    log_path = os.path.join(HERE, "checkpoints", "live_demo_log.csv")
    with open(log_path, "w", newline="") as f:
        csv.writer(f).writerow(["time", "episode", "event", "laps", "progress_m", "speed_kmh", "offset_m", "steer", "throttle", "brake"])

    def write(row):
        with open(log_path, "a", newline="") as f:
            csv.writer(f).writerow(row)

    while True:
        print("\nWaiting for Unreal (reload init_unreal, then press Play)...")
        env = UnrealVehicleEnv(mode="socket", max_episode_steps=10 ** 9)
        episode, total_laps = 0, 0
        try:
            while True:
                episode += 1
                obs, info = env.reset()
                print(f"\n--- Episode {episode}: car reset to the loop start ---")
                write([time.strftime("%H:%M:%S"), episode, "reset", total_laps, 0, 0, 0, 0, 0, 0])
                prev, progress, step, lap_start = info["progress_m"], 0.0, 0, time.time()
                episode_laps = 0
                while True:
                    action, _, _ = agent.select_action(obs, deterministic=True)
                    action = governed(action, info["fwd_speed_kmh"])
                    obs, _, term, trunc, info = env.step(action)
                    step += 1
                    progress += progress_delta_m(prev, info["progress_m"])
                    prev = info["progress_m"]
                    laps_now = int(progress // LAP_M)
                    if laps_now > episode_laps:
                        episode_laps = laps_now
                        total_laps += 1
                        lap_time = time.time() - lap_start
                        lap_start = time.time()
                        print(f"\n  ===== LAP {total_laps} COMPLETE  ({lap_time:.1f} s, {LAP_M / max(lap_time, 1e-3) * 3.6:.1f} km/h avg) =====\n")
                        write([time.strftime("%H:%M:%S"), episode, "lap", total_laps, round(progress, 1), round(info["fwd_speed_kmh"], 1),
                               round(info["lateral_offset_m"], 2), 0, 0, 0])
                    if step % 20 == 0:
                        print(f"ep {episode:3d} | laps {total_laps:2d} | {progress:7.1f} m | {info['fwd_speed_kmh']:5.1f} km/h | "
                              f"offset {info['lateral_offset_m']:+5.2f} m | steer {action[0]:+.2f} thr {action[1]:.2f} brk {action[2]:.2f}")
                        write([time.strftime("%H:%M:%S"), episode, "drive", total_laps, round(progress, 1), round(info["fwd_speed_kmh"], 1),
                               round(info["lateral_offset_m"], 2), round(float(action[0]), 3), round(float(action[1]), 3), round(float(action[2]), 3)])
                    if term or trunc:
                        reason = info["termination_reason"]
                        print(f"  Episode {episode} ended: {reason} after {progress:.1f} m")
                        write([time.strftime("%H:%M:%S"), episode, "end:" + reason, total_laps, round(progress, 1),
                               round(info["fwd_speed_kmh"], 1), round(info["lateral_offset_m"], 2), 0, 0, 0])
                        break
        except (ConnectionError, OSError, RuntimeError) as exc:
            print(f"\n[Live] Connection ended: {exc}")
        finally:
            env.close()


if __name__ == "__main__":
    main()
