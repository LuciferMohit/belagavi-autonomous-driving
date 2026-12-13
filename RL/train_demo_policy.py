"""
Two-phase training of the city-loop driving policy (runs in a few minutes on CPU):

  1. DAgger behaviour cloning from the scripted reference driver (expert_driver.py), with random
     starts all around the loop and one-step action delay (matches the live Unreal bridge lag).
  2. PPO fine-tuning in the simulator, starting from the cloned policy. Raw (pre-clip) actions are
     stored so the PPO probability ratios are correct.

The best policy (judged by deterministic laps from the real spawn, then lane accuracy) is saved to
checkpoints/demo_city_model.pt and checkpoints/best_sim_city_model.pt, with a JSON report.

Usage:  python train_demo_policy.py [ppo_steps=300000]
"""

import json
import math
import os
import sys
import time

import numpy as np
import torch
from torch.distributions import Normal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from expert_driver import expert_action  # noqa: E402
from ppo_agent import PPOAgent  # noqa: E402
from track_math import TRACK_LENGTH, TRACK_NAME  # noqa: E402
from unreal_env import UnrealVehicleEnv  # noqa: E402

CKPT = os.path.join(HERE, "checkpoints")
LAP_M = TRACK_LENGTH / 100.0
SPEED_CAP_KMH = 42.0
torch.set_num_threads(max(1, min(8, os.cpu_count() or 1)))
torch.manual_seed(7)
np.random.seed(7)


def log(msg):
    print(msg, flush=True)


def to_env_action(raw):
    steer = float(np.clip(raw[0], -1.0, 1.0))
    throttle = float(np.clip(raw[1], 0.0, 1.0))
    brake = float(np.clip(raw[2], 0.0, 1.0))
    if throttle >= brake:
        brake = 0.0
    else:
        throttle = 0.0
    return np.array([steer, throttle, brake], dtype=np.float32)


def policy_mean(agent, obs):
    with torch.no_grad():
        mu, _, _ = agent.policy(torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0))
    return mu[0].numpy()


def progress_delta(prev_m, cur_m):
    d = cur_m - prev_m
    if d < -LAP_M / 2:
        d += LAP_M
    elif d > LAP_M / 2:
        d -= LAP_M
    return d


def evaluate(agent, laps_target=2, random_runs=8, seed=123):
    """Deterministic evaluation: from the real spawn, then from random places on the loop."""
    env = UnrealVehicleEnv(mode="sim", random_start=False, max_episode_steps=40000)
    obs, info = env.reset()
    prev, prog, offs, speeds, ended = info["progress_m"], 0.0, [], [], "ok"
    for _ in range(int(laps_target * LAP_M / 3.0 * 20) + 2000):
        obs, _, term, trunc, info = env.step(to_env_action(policy_mean(agent, obs)))
        prog += progress_delta(prev, info["progress_m"])
        prev = info["progress_m"]
        offs.append(abs(info["lateral_offset_m"]))
        speeds.append(info["fwd_speed_kmh"])
        if term or trunc:
            ended = "off_track" if info["is_off_track"] else ("reversed" if info["is_reversed"] else "stopped/timeout")
            break
        if prog >= laps_target * LAP_M:
            break
    spawn = {"laps": round(prog / LAP_M, 3), "ended": ended, "mean_offset_m": round(float(np.mean(offs)), 3),
             "max_offset_m": round(float(np.max(offs)), 3), "mean_kmh": round(float(np.mean(speeds)), 1),
             "max_kmh": round(float(np.max(speeds)), 1)}
    ok = 0
    env = UnrealVehicleEnv(mode="sim", random_start=True, seed=seed, max_episode_steps=40000)
    for _ in range(random_runs):
        obs, info = env.reset()
        prev, prog = info["progress_m"], 0.0
        for _ in range(1600):
            obs, _, term, trunc, info = env.step(to_env_action(policy_mean(agent, obs)))
            prog += progress_delta(prev, info["progress_m"])
            prev = info["progress_m"]
            if term:
                break
        ok += int(not term and prog > 150.0)
    spawn["random_start_success"] = f"{ok}/{random_runs}"
    spawn["score"] = spawn["laps"] * 100.0 + ok * 5.0 - spawn["mean_offset_m"] * 10.0
    return spawn


# --------------------------------------------------------------------------- phase 1: DAgger
def collect(agent, beta, steps, seed, noise):
    env = UnrealVehicleEnv(mode="sim", random_start=True, seed=seed)
    rng = np.random.default_rng(seed)
    obs_buf, act_buf = [], []
    obs, info = env.reset()
    steer_noise = 0.0
    for _ in range(steps):
        expert = expert_action(env.pos_x, env.pos_y, env.yaw, env.vel_x, env.vel_y)
        obs_buf.append(obs)
        act_buf.append(expert)
        if rng.random() < beta:
            act = expert.copy()
        else:
            act = to_env_action(policy_mean(agent, obs))
        steer_noise = 0.85 * steer_noise + rng.normal(0.0, noise)
        act[0] = float(np.clip(act[0] + steer_noise, -1.0, 1.0))
        obs, _, term, trunc, info = env.step(act)
        if term or trunc:
            obs, info = env.reset()
    return np.array(obs_buf, dtype=np.float32), np.array(act_buf, dtype=np.float32)


def fit_bc(agent, obs, act, epochs, lr=1e-3):
    params = list(agent.policy.actor_base.parameters()) + list(agent.policy.actor_mu.parameters())
    opt = torch.optim.Adam(params, lr=lr)
    x = torch.as_tensor(obs)
    y = torch.as_tensor(act)
    weights = torch.tensor([4.0, 1.0, 1.0])           # steering accuracy matters most
    n = len(x)
    last = 0.0
    for _ in range(epochs):
        perm = torch.randperm(n)
        total = 0.0
        for start in range(0, n, 256):
            idx = perm[start:start + 256]
            mu, _, _ = agent.policy(x[idx])
            loss = (((mu - y[idx]) ** 2) * weights).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * len(idx)
        last = total / n
    return last


def pretrain_critic(agent, steps=40000, epochs=8, gamma=0.99):
    """Fit the value head to discounted returns of the cloned policy before PPO touches the actor."""
    env = UnrealVehicleEnv(mode="sim", random_start=True, seed=99)
    obs, info = env.reset()
    states, rewards, dones = [], [], []
    for _ in range(steps):
        a = to_env_action(policy_mean(agent, obs))
        nobs, r, term, trunc, info = env.step(a)
        r = shaped(r, info)
        states.append(obs); rewards.append(r); dones.append(term or trunc)
        obs = nobs
        if term or trunc:
            obs, info = env.reset()
    returns, g = [], 0.0
    for r, d in zip(reversed(rewards), reversed(dones)):
        g = r + gamma * g * (0.0 if d else 1.0)
        returns.append(g)
    returns.reverse()
    x = torch.as_tensor(np.array(states, dtype=np.float32))
    y = torch.as_tensor(np.array(returns, dtype=np.float32))
    opt = torch.optim.Adam(agent.policy.critic.parameters(), lr=1e-3)
    for _ in range(epochs):
        perm = torch.randperm(len(x))
        for start in range(0, len(x), 256):
            idx = perm[start:start + 256]
            _, _, v = agent.policy(x[idx])
            loss = ((v.squeeze(-1) - y[idx]) ** 2).mean()
            opt.zero_grad(); loss.backward(); opt.step()
    return float(loss.item())


def shaped(reward, info):
    # keep the policy in a city speed band so it transfers to Unreal safely
    if info["fwd_speed_kmh"] > SPEED_CAP_KMH:
        reward -= 0.3 * (info["fwd_speed_kmh"] - SPEED_CAP_KMH)
    return reward


# --------------------------------------------------------------------------- phase 2: PPO
def ppo_finetune(agent, total_steps, eval_every, report, best):
    agent.optimizer = torch.optim.Adam(agent.policy.parameters(), lr=1e-4)
    agent.clip_eps = 0.15
    agent.c_ent = 0.0
    with torch.no_grad():
        agent.policy.actor_log_std.fill_(-1.8)          # std ~0.17 around the cloned behaviour
    env = UnrealVehicleEnv(mode="sim", random_start=True, seed=2024)
    obs, info = env.reset()
    t, next_eval, ep_r, ep_rewards = 0, eval_every, 0.0, []
    while t < total_steps:
        for _ in range(2048):
            with torch.no_grad():
                mu, std, val = agent.policy(torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0))
                dist = Normal(mu, std)
                raw = dist.sample()
                logp = dist.log_prob(raw).sum(-1).item()
            raw_np = raw[0].numpy()
            nobs, r, term, trunc, info = env.step(to_env_action(raw_np))
            r = shaped(r, info)
            agent.store_transition(obs, raw_np, logp, r, val.item(), term or trunc)
            ep_r += r
            obs = nobs
            t += 1
            if term or trunc:
                ep_rewards.append(ep_r)
                ep_r = 0.0
                obs, info = env.reset()
        with torch.no_grad():
            _, _, nv = agent.policy(torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0))
        losses = agent.update(next_value=nv.item(), epochs=6, batch_size=128)
        if t >= next_eval or t >= total_steps:
            next_eval += eval_every
            result = evaluate(agent)
            result["step"] = t
            result["avg_ep_reward"] = round(float(np.mean(ep_rewards[-20:])), 1) if ep_rewards else None
            report["ppo"].append(result)
            log(f"[PPO {t:7d}] laps {result['laps']:.2f} ({result['ended']}) | random {result['random_start_success']} | "
                f"offset {result['mean_offset_m']:.2f} m | mean {result['mean_kmh']:.1f} km/h | "
                f"value loss {losses.get('value_loss', 0):.2f}")
            if result["score"] > best["score"]:
                best.update(result)
                best["source"] = f"ppo@{t}"
                agent.save(os.path.join(CKPT, "demo_city_model.pt"))
                log("   >>> new best policy saved")
            save_report(report, best)


def save_report(report, best):
    report["best"] = best
    with open(os.path.join(CKPT, "demo_training_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, default=float)


def main():
    ppo_steps = int(sys.argv[1]) if len(sys.argv) > 1 else 300000
    os.makedirs(CKPT, exist_ok=True)
    started = time.time()
    log("=" * 72)
    log(f" Belagavi city policy | {TRACK_NAME} ({LAP_M:.0f} m) | CPU")
    log(" Phase 1: DAgger behaviour cloning   Phase 2: PPO fine-tuning")
    log("=" * 72)
    report = {"track": TRACK_NAME, "lap_m": LAP_M, "dagger": [], "ppo": []}

    agent = PPOAgent(state_dim=17, action_dim=3, device="cpu")
    all_obs, all_act = [], []
    schedule = [(1.0, 0.25), (0.5, 0.2), (0.25, 0.15), (0.0, 0.12), (0.0, 0.08)]
    for i, (beta, noise) in enumerate(schedule):
        o, a = collect(agent, beta, 40000, seed=100 + i, noise=noise)
        all_obs.append(o); all_act.append(a)
        loss = fit_bc(agent, np.concatenate(all_obs), np.concatenate(all_act), epochs=12 if i else 20)
        result = evaluate(agent)
        result["iteration"] = i
        result["bc_loss"] = round(loss, 5)
        report["dagger"].append(result)
        log(f"[DAgger {i}] loss {loss:.4f} | laps {result['laps']:.2f} ({result['ended']}) | random {result['random_start_success']} | "
            f"offset {result['mean_offset_m']:.2f} m | mean {result['mean_kmh']:.1f} km/h")
    best = dict(report["dagger"][-1])
    best["source"] = "dagger"
    agent.save(os.path.join(CKPT, "demo_city_model.pt"))
    save_report(report, best)

    vloss = pretrain_critic(agent)
    log(f"Critic pre-trained (loss {vloss:.2f})")
    ppo_finetune(agent, ppo_steps, eval_every=30000, report=report, best=best)

    best_path = os.path.join(CKPT, "demo_city_model.pt")
    final = PPOAgent(state_dim=17, action_dim=3, device="cpu")
    final.load(best_path)
    final.save(os.path.join(CKPT, "best_sim_city_model.pt"))
    report["minutes"] = round((time.time() - started) / 60.0, 1)
    save_report(report, best)
    log("=" * 72)
    log(f" Done in {report['minutes']} min. Best policy: {best['source']} | laps {best['laps']} | "
        f"random {best['random_start_success']} | offset {best['mean_offset_m']} m")
    log(f" Saved: {best_path}")
    log("=" * 72)


if __name__ == "__main__":
    main()
