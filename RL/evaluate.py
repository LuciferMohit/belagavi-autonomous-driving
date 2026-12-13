"""Measure repeatable policy runs on the Belagavi city circuit."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from statistics import mean

from ppo_agent import PPOAgent
from track_math import TRACK_DATA_PATH, TRACK_LENGTH, TRACK_NAME, progress_delta_m
from unreal_env import UnrealVehicleEnv

DEFAULT_CHECKPOINT = Path(__file__).with_name("checkpoints") / "best_city_model.pt"
LAP_M = TRACK_LENGTH / 100.0


def measure_episode(env, agent, use_demo_governor):
    if use_demo_governor:
        from run_live_agent import governed

    distance_m = reward_sum = total_offset_m = peak_offset_m = peak_speed = 0.0
    collision_count = None
    lane_departures = steps = 0
    outcome = None
    try:
        obs, info = env.reset()
        collision_count = info["collision_count"]
    except (ConnectionError, OSError):
        outcome = "connection lost"
    except RuntimeError:
        outcome = "reset failed"
    started = time.monotonic()
    while outcome is None:
        action, _, _ = agent.select_action(obs, deterministic=True)
        if use_demo_governor:
            action = governed(action, info["fwd_speed_kmh"])
        before = info["progress_m"]
        try:
            obs, reward, _, _, info = env.step(action)
        except (ConnectionError, OSError):
            outcome = "connection lost"
            break

        steps += 1
        distance_m += progress_delta_m(before, info["progress_m"])
        reward_sum += float(reward)
        offset = abs(float(info["lateral_offset_m"]))
        total_offset_m += offset
        peak_offset_m = max(peak_offset_m, offset)
        peak_speed = max(peak_speed, float(info["fwd_speed_kmh"]))
        lane_departures += int(info["is_off_track"])
        collision_count = info["collision_count"]
        outcome = info["termination_reason"]
        if outcome in (None, "timeout") and distance_m >= LAP_M:
            outcome = "lap complete"

    return {
        "outcome": outcome,
        "steps": steps,
        "distance_m": round(distance_m, 2),
        "elapsed_s": round(steps * 0.05 if env.mode == "sim" else time.monotonic() - started, 2),
        "mean_abs_offset_m": round(total_offset_m / steps, 3) if steps else None,
        "max_abs_offset_m": round(peak_offset_m, 3) if steps else None,
        "peak_kmh": round(peak_speed, 2),
        "lane_departures": lane_departures,
        "collisions": collision_count,
        "reward": round(reward_sum, 2),
    }


def evaluate(checkpoint_path=DEFAULT_CHECKPOINT, episodes=5, mode="sim", *,
             report_path=None, use_demo_governor=False):
    checkpoint_path = Path(checkpoint_path)
    if episodes < 1:
        raise ValueError("episodes must be at least 1")
    if mode not in ("sim", "socket"):
        raise ValueError("mode must be sim or socket")
    if report_path:
        report_path = Path(report_path)
        if report_path.suffix.lower() != ".json" or report_path.exists():
            raise ValueError("report path must be a new .json file")

    agent = PPOAgent(state_dim=17, action_dim=3, device="cpu")
    agent.load(checkpoint_path)
    report = {
        "route": TRACK_NAME,
        "route_m": LAP_M,
        "route_sha256": hashlib.sha256(Path(TRACK_DATA_PATH).read_bytes()).hexdigest(),
        "checkpoint": str(checkpoint_path.resolve()),
        "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
        "mode": mode,
        "demo_speed_governor": use_demo_governor,
        "requested_episodes": episodes,
        "episodes": [],
    }
    print(f"{TRACK_NAME} | {LAP_M:.2f} m | {mode} | {checkpoint_path}", flush=True)
    env = UnrealVehicleEnv(mode=mode)
    try:
        for episode in range(1, episodes + 1):
            result = measure_episode(env, agent, use_demo_governor)
            report["episodes"].append(result)
            collisions = result["collisions"] if result["collisions"] is not None else "unavailable"
            print(f"Episode {episode}: {result['outcome']} | {result['distance_m']:.2f} m | "
                  f"{result['elapsed_s']:.2f} s | peak {result['peak_kmh']:.2f} km/h | "
                  f"lane departures {result['lane_departures']} | collisions {collisions}", flush=True)
            if result["outcome"] in ("connection lost", "reset failed"):
                break
    finally:
        env.close()
        runs = report["episodes"]
        report["laps_completed"] = sum(run["outcome"] == "lap complete" for run in runs)
        offsets = [run["mean_abs_offset_m"] for run in runs if run["mean_abs_offset_m"] is not None]
        report["mean_episode_abs_offset_m"] = round(mean(offsets), 3) if offsets else None
        if report_path:
            with report_path.open("x", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2)
                handle.write("\n")
    print(f"Laps completed: {report['laps_completed']}/{episodes}", flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", nargs="?", default=DEFAULT_CHECKPOINT, type=Path)
    parser.add_argument("episodes", nargs="?", default=5, type=int)
    parser.add_argument("mode", nargs="?", default="sim", choices=("sim", "socket"))
    parser.add_argument("--report", type=Path, help="Write the results to a new JSON file.")
    parser.add_argument("--demo-governor", action="store_true", help="Apply the live demo's speed governor.")
    args = parser.parse_args()
    results = evaluate(args.checkpoint, args.episodes, args.mode, report_path=args.report,
                       use_demo_governor=args.demo_governor)
    if results["episodes"][-1]["outcome"] in ("connection lost", "reset failed"):
        raise SystemExit(1)
