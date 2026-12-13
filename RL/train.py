"""
PPO training for the sports car on the Belagavi city circuit.
"""

import os
import sys
import time
import csv
import numpy as np
import torch

from unreal_env import UnrealVehicleEnv
from ppo_agent import PPOAgent
from track_math import TRACK_LENGTH, TRACK_NAME

def train(mode="sim", total_timesteps=60000, rollout_steps=2048, ppo_epochs=10, batch_size=64, init_checkpoint=None):
    print("=" * 70)
    print("   UNREAL ENGINE 5.8 VEHICLE TEMPLATE - PPO CITY TRAINING")
    print(f"   Mode: {mode.upper()} | Device: {'CUDA' if torch.cuda.is_available() else 'CPU'}")
    print(f"   Track: {TRACK_NAME} ({TRACK_LENGTH / 100.0:.0f}m) | Timesteps: {total_timesteps}")
    print("=" * 70)

    env = UnrealVehicleEnv(mode=mode)
    agent = PPOAgent(state_dim=17, action_dim=3, lr=3e-4, gamma=0.99, gae_lambda=0.95)
    if init_checkpoint:
        agent.load(init_checkpoint)
        print(f"   Warm start from: {init_checkpoint}")

    # Simulator pre-training and live Unreal training keep separate checkpoints;
    # best_city_model.pt (used by evaluate.py / run_live_agent.py) is the live-Unreal policy.
    prefix = "sim_city" if mode == "sim" else "city"

    checkpoint_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "checkpoints")
    os.makedirs(checkpoint_dir, exist_ok=True)
    log_csv = os.path.join(checkpoint_dir, f"training_{prefix}_log.csv")

    with open(log_csv, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Timestep", "Episode", "EpReward", "EpLength", "MaxDist_m", "MaxSpeed_kmh", "PolicyLoss", "ValueLoss"])

    obs, info = env.reset()
    ep_reward = 0.0
    ep_length = 0
    ep_count = 0
    max_dist = 0.0
    max_speed = 0.0

    best_reward = -float("inf")
    recent_rewards = []

    timestep = 0
    start_time = time.time()

    while timestep < total_timesteps:
        # Collect rollout buffer
        for step in range(rollout_steps):
            action, logprob, val = agent.select_action(obs, deterministic=False)
            next_obs, reward, terminated, truncated, info = env.step(action)

            done = terminated or truncated
            agent.store_transition(obs, action, logprob, reward, val, done)

            obs = next_obs
            ep_reward += reward
            ep_length += 1
            timestep += 1

            max_dist = max(max_dist, info["progress_m"])
            max_speed = max(max_speed, info["fwd_speed_kmh"])

            if done:
                ep_count += 1
                recent_rewards.append(ep_reward)
                if len(recent_rewards) > 20:
                    recent_rewards.pop(0)

                avg_recent = sum(recent_rewards) / len(recent_rewards)
                
                print(f"[Ep {ep_count:4d}] Steps: {timestep:6d} | Reward: {ep_reward:7.1f} | Avg(20): {avg_recent:7.1f} | Dist: {max_dist:5.1f}m | MaxSpd: {max_speed:4.1f} km/h | OffTrack: {info['is_off_track']}")

                # Save best city model without overwriting the old circuit policy
                if ep_reward > best_reward and ep_length > 60:
                    best_reward = ep_reward
                    best_path = os.path.join(checkpoint_dir, f"best_{prefix}_model.pt")
                    agent.save(best_path)
                    print(f"  >>> New Best Model Saved! (Reward: {best_reward:.1f})")

                obs, info = env.reset()
                ep_reward = 0.0
                ep_length = 0
                max_dist = 0.0
                max_speed = 0.0

        # PPO Update
        _, _, next_val = agent.select_action(obs)
        losses = agent.update(next_value=next_val, epochs=ppo_epochs, batch_size=batch_size)

        # Periodic checkpoint
        latest_path = os.path.join(checkpoint_dir, f"latest_{prefix}_model.pt")
        agent.save(latest_path)

        # Log metrics
        with open(log_csv, "a", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([timestep, ep_count, ep_reward, ep_length, max_dist, max_speed, losses.get("policy_loss", 0), losses.get("value_loss", 0)])

        fps = int(timestep / (time.time() - start_time + 1e-6))
        print(f"--- Timestep: {timestep}/{total_timesteps} ({fps} steps/s) | PolLoss: {losses.get('policy_loss', 0):.4f} | ValLoss: {losses.get('value_loss', 0):.4f} ---")

    print("\nTraining completed successfully!")
    print(f"Models saved in: {checkpoint_dir}")
    env.close()

if __name__ == "__main__":
    mode_arg = sys.argv[1] if len(sys.argv) > 1 else "sim"
    steps_arg = int(sys.argv[2]) if len(sys.argv) > 2 else 60000
    init_arg = sys.argv[3] if len(sys.argv) > 3 else None
    train(mode=mode_arg, total_timesteps=steps_arg, init_checkpoint=init_arg)
