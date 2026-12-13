"""
PPO Agent Implementation using PyTorch.
Continuous Actor-Critic architecture with separate steering and longitudinal control.
"""

import os
import torch
import torch.nn as nn
import torch.optim as optim
from torch.distributions import Normal
import numpy as np

class ActorCritic(nn.Module):
    def __init__(self, state_dim, action_dim=3, hidden_dim=128):
        super(ActorCritic, self).__init__()
        
        # Shared or decoupled feature extractors
        self.actor_base = nn.Sequential(
            nn.Linear(state_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.Tanh()
        )
        
        # Actor Mean output
        self.actor_mu = nn.Linear(hidden_dim, action_dim)
        # Initialize throttle with positive bias (+1.0) and brake with negative bias (-2.0)
        with torch.no_grad():
            self.actor_mu.bias[0] = 0.0   # steer neutral
            self.actor_mu.bias[1] = 1.0   # throttle forward bias
            self.actor_mu.bias[2] = -2.0  # brake disengaged bias
            
        # Trainable log standard deviation
        self.actor_log_std = nn.Parameter(torch.zeros(action_dim) - 0.7)
        
        # Critic network
        self.critic = nn.Sequential(
            nn.Linear(state_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, 1)
        )
        
    def forward(self, state):
        feat = self.actor_base(state)
        raw_mu = self.actor_mu(feat)
        
        # Steering is [-1, 1], Throttle is [0, 1], Brake is [0, 1]
        steer_mu = torch.tanh(raw_mu[..., 0:1])
        throttle_mu = torch.sigmoid(raw_mu[..., 1:2])
        brake_mu = torch.sigmoid(raw_mu[..., 2:3])
        mu = torch.cat([steer_mu, throttle_mu, brake_mu], dim=-1)
        
        std = torch.exp(torch.clamp(self.actor_log_std, -2.0, 1.0))
        value = self.critic(state)
        return mu, std, value

class PPOBuffer:
    def __init__(self):
        self.states = []
        self.actions = []
        self.logprobs = []
        self.rewards = []
        self.values = []
        self.dones = []
        
    def clear(self):
        self.states.clear()
        self.actions.clear()
        self.logprobs.clear()
        self.rewards.clear()
        self.values.clear()
        self.dones.clear()

class PPOAgent:
    def __init__(self, state_dim=17, action_dim=3, lr=3e-4, gamma=0.99, gae_lambda=0.95,
                 clip_eps=0.2, c_val=0.5, c_ent=0.01, device=None):
        
        if device is None:
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        else:
            self.device = torch.device(device)
            
        self.policy = ActorCritic(state_dim, action_dim).to(self.device)
        self.optimizer = optim.Adam(self.policy.parameters(), lr=lr)
        
        self.gamma = gamma
        self.gae_lambda = gae_lambda
        self.clip_eps = clip_eps
        self.c_val = c_val
        self.c_ent = c_ent
        self.buffer = PPOBuffer()

    def select_action(self, state, deterministic=False):
        """
        Select action from observation. Returns action as numpy array [steer, throttle, brake].
        """
        with torch.no_grad():
            state_t = torch.as_tensor(state, dtype=torch.float32, device=self.device)
            if state_t.ndim == 1:
                state_t = state_t.unsqueeze(0)
            mu, std, val = self.policy(state_t)
            
            if deterministic:
                raw_action = mu
                logprob = torch.zeros(1)
            else:
                dist = Normal(mu, std)
                raw_action = dist.sample()
                logprob = dist.log_prob(raw_action).sum(dim=-1)

            # Bound actions
            steer = float(torch.clamp(raw_action[..., 0], -1.0, 1.0).item())
            raw_throttle = float(torch.clamp(raw_action[..., 1], 0.0, 1.0).item())
            raw_brake = float(torch.clamp(raw_action[..., 2], 0.0, 1.0).item())

            # Mutually exclusive throttle vs braking
            if raw_throttle >= raw_brake:
                throttle = raw_throttle
                brake = 0.0
            else:
                throttle = 0.0
                brake = raw_brake

        action = np.array([steer, throttle, brake], dtype=np.float32)
        return action, logprob.item(), val.item()

    def store_transition(self, state, action, logprob, reward, value, done):
        self.buffer.states.append(state)
        self.buffer.actions.append(action)
        self.buffer.logprobs.append(logprob)
        self.buffer.rewards.append(reward)
        self.buffer.values.append(value)
        self.buffer.dones.append(done)

    def update(self, next_value=0.0, epochs=10, batch_size=64):
        if len(self.buffer.states) == 0:
            return {}
            
        states = torch.as_tensor(np.array(self.buffer.states), dtype=torch.float32, device=self.device)
        actions = torch.as_tensor(np.array(self.buffer.actions), dtype=torch.float32, device=self.device)
        old_logprobs = torch.as_tensor(np.array(self.buffer.logprobs), dtype=torch.float32, device=self.device)
        rewards = self.buffer.rewards
        values = self.buffer.values + [next_value]
        dones = self.buffer.dones
        
        # Generalized Advantage Estimation
        advantages = []
        gae = 0.0
        for step in reversed(range(len(rewards))):
            delta = rewards[step] + self.gamma * values[step + 1] * (1.0 - dones[step]) - values[step]
            gae = delta + self.gamma * self.gae_lambda * (1.0 - dones[step]) * gae
            advantages.insert(0, gae)
            
        advantages = torch.as_tensor(advantages, dtype=torch.float32, device=self.device)
        returns = advantages + torch.as_tensor(values[:-1], dtype=torch.float32, device=self.device)
        
        if len(advantages) > 1:
            advantages = (advantages - advantages.mean()) / (advantages.std() + 1e-8)

        total_steps = len(states)
        indices = np.arange(total_steps)
        
        losses = {"policy_loss": 0.0, "value_loss": 0.0, "entropy": 0.0}
        num_updates = 0

        for _ in range(epochs):
            np.random.shuffle(indices)
            for start in range(0, total_steps, batch_size):
                end = start + batch_size
                batch_idx = indices[start:end]
                
                b_states = states[batch_idx]
                b_actions = actions[batch_idx]
                b_old_logprobs = old_logprobs[batch_idx]
                b_advantages = advantages[batch_idx]
                b_returns = returns[batch_idx]

                mu, std, val = self.policy(b_states)
                dist = Normal(mu, std)
                new_logprobs = dist.log_prob(b_actions).sum(dim=-1)
                entropy = dist.entropy().sum(dim=-1).mean()

                ratios = torch.exp(new_logprobs - b_old_logprobs)
                surr1 = ratios * b_advantages
                surr2 = torch.clamp(ratios, 1.0 - self.clip_eps, 1.0 + self.clip_eps) * b_advantages
                policy_loss = -torch.min(surr1, surr2).mean()

                value_loss = 0.5 * nn.functional.mse_loss(val.squeeze(-1), b_returns)
                loss = policy_loss + self.c_val * value_loss - self.c_ent * entropy

                self.optimizer.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(self.policy.parameters(), max_norm=0.5)
                self.optimizer.step()

                losses["policy_loss"] += policy_loss.item()
                losses["value_loss"] += value_loss.item()
                losses["entropy"] += entropy.item()
                num_updates += 1

        self.buffer.clear()
        
        if num_updates > 0:
            for k in losses:
                losses[k] /= num_updates
                
        return losses

    def save(self, checkpoint_path):
        os.makedirs(os.path.dirname(checkpoint_path), exist_ok=True)
        torch.save({
            "model_state_dict": self.policy.state_dict(),
            "optimizer_state_dict": self.optimizer.state_dict(),
        }, checkpoint_path)

    def load(self, checkpoint_path):
        checkpoint = torch.load(checkpoint_path, map_location=self.device)
        self.policy.load_state_dict(checkpoint["model_state_dict"])
        if "optimizer_state_dict" in checkpoint:
            self.optimizer.load_state_dict(checkpoint["optimizer_state_dict"])
