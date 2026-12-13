"""
Live PPO training inside Unreal (PIE), warm-started from the simulator policy.

  1. python train_live.py [steps=36000] [checkpoint=checkpoints/demo_city_model.pt]
  2. Unreal Python box: import importlib, init_unreal; importlib.reload(init_unreal)  -> press Play

Runs in real time at 20 control steps/s (36,000 steps ~ 30 min plus short pauses for each PPO update,
during which the car is held). Episodes end when the car leaves the lane area, turns the wrong way,
or is stuck (e.g. against a building) for 3 s; the reason is printed, logged and shown on the viewport.

Outputs (RL/checkpoints): best_city_model.pt (furthest-driving live policy), latest_city_model.pt,
live_training_log.csv, live_training_report.json.
"""

import csv
import json
import os
import sys
import time

import numpy as np
import torch
from torch.distributions import Normal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppo_agent import PPOAgent  # noqa: E402
from track_math import TRACK_LENGTH  # noqa: E402
from unreal_env import UnrealVehicleEnv  # noqa: E402

CKPT = os.path.join(HERE, "checkpoints")
LAP_M = TRACK_LENGTH / 100.0
SPEED_CAP_KMH = 34.0
HARD_CAP_KMH = 38.0
ROLLOUT = 1024
torch.set_num_threads(4)


def to_env_action(raw, speed_kmh):
    steer = float(np.clip(raw[0], -1.0, 1.0))
    throttle = float(np.clip(raw[1], 0.0, 1.0))
    brake = float(np.clip(raw[2], 0.0, 1.0))
    if throttle >= brake:
        brake = 0.0
    else:
        throttle = 0.0
    if speed_kmh > HARD_CAP_KMH:          # safety governor: Chaos car is stronger than the simulator
        throttle, brake = 0.0, max(brake, min(1.0, 0.2 + (speed_kmh - HARD_CAP_KMH) / 10.0))
    elif speed_kmh > HARD_CAP_KMH - 4.0:
        throttle = min(throttle, 0.3)
    return np.array([steer, throttle, brake], dtype=np.float32)


def main():
    steps = int(sys.argv[1]) if len(sys.argv) > 1 else 36000
    init = sys.argv[2] if len(sys.argv) > 2 else os.path.join(CKPT, "demo_city_model.pt")
    print("=" * 78)
    print("  BELAGAVI CITY - LIVE PPO TRAINING IN UNREAL")
    print(f"  Warm start: {init}")
    print(f"  Steps: {steps} (~{steps / 20 / 60:.0f} min real time) | rollout {ROLLOUT}")
    print("=" * 78, flush=True)

    agent = PPOAgent(state_dim=17, action_dim=3, device="cpu")
    agent.load(init)
    agent.optimizer = torch.optim.Adam(agent.policy.parameters(), lr=5e-5)
    agent.clip_eps = 0.1
    agent.c_ent = 0.0
    with torch.no_grad():
        agent.policy.actor_log_std.fill_(-2.0)          # small exploration noise: std ~0.14

    log_path = os.path.join(CKPT, "live_training_log.csv")
    with open(log_path, "w", newline="") as f:
        csv.writer(f).writerow(["time", "step", "episode", "distance_m", "laps", "end", "mean_kmh", "mean_abs_offset_m", "reward"])
    report = {"init": init, "episodes": [], "updates": []}

    env = UnrealVehicleEnv(mode="socket", max_episode_steps=12000)
    obs, info = env.reset()
    episode, t = 1, 0
    best_dist = -1.0
    prev, dist, ep_r, speeds, offs = info["progress_m"], 0.0, 0.0, [], []
    started = time.time()

    while t < steps:
        for _ in range(ROLLOUT):
            with torch.no_grad():
                mu, std, val = agent.policy(torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0))
                dist_n = Normal(mu, std)
                raw = dist_n.sample()
                logp = dist_n.log_prob(raw).sum(-1).item()
            raw_np = raw[0].numpy()
            if t % 10 == 0:
                env.hud_text = (f"RL live training | ep {episode} | {dist:6.1f} m | {info['fwd_speed_kmh']:4.1f} km/h | "
                                f"best {max(best_dist, 0):6.1f} m | step {t}/{steps}")
            prev_obs = obs
            obs, r, term, trunc, info = env.step(to_env_action(raw_np, info["fwd_speed_kmh"]))
            if info["fwd_speed_kmh"] > SPEED_CAP_KMH:
                r -= 0.3 * (info["fwd_speed_kmh"] - SPEED_CAP_KMH)
            d = info["progress_m"] - prev
            d += LAP_M if d < -LAP_M / 2 else (-LAP_M if d > LAP_M / 2 else 0.0)
            dist += d
            prev = info["progress_m"]
            speeds.append(info["fwd_speed_kmh"])
            offs.append(abs(info["lateral_offset_m"]))
            ep_r += r
            agent.store_transition(prev_obs, raw_np, logp, r, val.item(), term or trunc)
            t += 1
            if term or trunc:
                reason = ("off track" if info["is_off_track"] else "wrong way" if info["is_reversed"]
                          else "timeout" if trunc else "stuck (collision?)")
                row = [time.strftime("%H:%M:%S"), t, episode, round(float(dist), 1), round(float(dist) / LAP_M, 2), reason,
                       round(float(np.mean(speeds)), 1), round(float(np.mean(offs)), 2), round(float(ep_r), 1)]
                with open(log_path, "a", newline="") as f:
                    csv.writer(f).writerow(row)
                report["episodes"].append(dict(zip(["time", "step", "episode", "distance_m", "laps", "end", "mean_kmh", "mean_abs_offset_m", "reward"], row)))
                print(f"[Ep {episode:3d}] {dist:7.1f} m ({dist / LAP_M:.2f} laps) | end: {reason:18s} | "
                      f"{np.mean(speeds):4.1f} km/h | offset {np.mean(offs):.2f} m | step {t}", flush=True)
                env.hud_text = f"RL live training | episode {episode} ended: {reason} after {dist:.0f} m"
                if dist > best_dist:
                    best_dist = dist
                    agent.save(os.path.join(CKPT, "best_city_model.pt"))
                    print(f"   >>> new best live policy ({dist:.1f} m) saved", flush=True)
                episode += 1
                obs, info = env.reset()
                prev, dist, ep_r, speeds, offs = info["progress_m"], 0.0, 0.0, [], []
            if t >= steps:
                break
        # PPO update (the bridge holds the car while waiting)
        with torch.no_grad():
            _, _, nv = agent.policy(torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0))
        warmup = len(report["updates"]) < 2
        if warmup:
            # critic-only warm-up: Unreal returns differ from the simulator's
            for p in agent.policy.actor_base.parameters():
                p.requires_grad_(False)
            for p in agent.policy.actor_mu.parameters():
                p.requires_grad_(False)
            agent.policy.actor_log_std.requires_grad_(False)
        losses = agent.update(next_value=nv.item(), epochs=6, batch_size=128)
        if warmup:
            for p in agent.policy.parameters():
                p.requires_grad_(True)
        agent.save(os.path.join(CKPT, "latest_city_model.pt"))
        report["updates"].append({"step": t, "minutes": round((time.time() - started) / 60, 1),
                                  **{k: round(v, 4) for k, v in losses.items()}, "critic_only": warmup})
        print(f"--- update {len(report['updates'])} at step {t} ({(time.time() - started) / 60:.1f} min)"
              f"{' [critic warm-up]' if warmup else ''} | value loss {losses.get('value_loss', 0):.2f} ---", flush=True)
        report["best_distance_m"] = float(best_dist)
        with open(os.path.join(CKPT, "live_training_report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1, default=float)
        # the step after an update starts with stale telemetry; it is a normal step in the lockstep loop

    print(f"\nLive training finished. Best live episode: {best_dist:.1f} m ({best_dist / LAP_M:.2f} laps).")
    env.hud_text = f"RL live training finished | best episode {best_dist:.0f} m"
    try:
        env.step(np.array([0.0, 0.0, 1.0], dtype=np.float32))
    except Exception:
        pass
    env.close()


if __name__ == "__main__":
    main()
