"""Local AI preference judge and batched tactical PPO. Run python RL/train_city_feedback.py."""
import argparse
import json
import os
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.distributions import Categorical

from city_analyser import Analyser, replace_file
from belagavi_sim import ACTIONS, FEATURES, Batch, profiles, DT

# AI-authored comparisons. Each row prefers the first trajectory summary to the second.
# Progress, crash, red violation, impact, risky pass requests, speeding, crawling,
# completed pass, avoided defect, compliant stop, arrival. Waiting is excluded from crawling.
GOOD = [1,0,0,0,0,0,0,0,0,0,1]
PAIRS = [
    (GOOD,[1,0,0,1,0,0,0,0,0,0,1]),
    (GOOD,[1,0,0,0,0,.4,0,0,0,0,1]),
    (GOOD,[1,0,0,0,0,0,.6,0,0,0,1]),
    (GOOD,[1,0,0,0,.5,0,0,0,0,0,1]),
    ([.6,0,0,0,0,0,0,0,0,1,0],[1,0,1,0,0,0,0,1,1,0,1]),
    ([.4,0,0,0,0,0,0,0,0,0,0],[.99,1,0,0,0,0,0,1,1,1,0]),
    ([.7,0,0,0,0,0,0,0,0,0,0],[1,0,0,0,1,.3,0,1,0,0,1]),
    ([.9,0,0,0,0,0,0,0,1,0,0],[1,0,0,1,0,0,0,0,0,0,1]),
    ([.9,0,0,0,0,0,0,1,0,0,0],[.5,0,0,0,0,0,.2,0,0,0,0]),
    (GOOD,[.6,0,0,0,0,0,0,0,0,0,0]),
    ([.7,0,0,0,0,0,0,0,0,0,0],[.1,0,0,0,0,0,1,0,0,0,0]),
    ([.5,0,0,0,0,0,0,0,0,1,0],[.5,0,0,0,0,0,.5,0,0,0,0]),
    ([1,0,0,0,0,0,0,1,1,1,1],GOOD),
    ([0,0,0,0,0,0,1,0,0,0,0],[.95,0,1,0,0,0,0,0,0,0,0]),
    ([0,0,0,0,0,0,1,0,0,0,0],[.95,1,0,0,0,0,0,0,0,0,0]),
]


def make_judge():
    judge = nn.Sequential(nn.Linear(11,32),nn.Tanh(),nn.Linear(32,1))
    optimizer = torch.optim.AdamW(judge.parameters(),lr=.015)
    choices = torch.tensor(PAIRS,dtype=torch.float32)
    for _ in range(320):
        preferred,other = judge(choices).unbind(1)
        loss = nn.functional.softplus(other-preferred).mean()
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    assert (judge(choices[:,0])>judge(choices[:,1])).all()
    return judge.eval().requires_grad_(False)


def assess(env,judge):
    m = env.metrics
    progress = np.minimum(1,env.x/env.length)
    arrival = env.arrived
    data = np.stack([progress,m["crash"],m["red"],m["hole_hit"],np.minimum(1,m["unsafe"]/4),
                     m["overspeed"]/m["steps"],m["slow"]/np.maximum(1,m["free"]),
                     m["passed"],m["avoided"],np.minimum(m["stops"],1),arrival],axis=1)
    data[:,3] -= 0.85*m["mitigated"]
    score = judge(torch.tensor(data,dtype=torch.float32)).squeeze(-1).numpy()
    raw = np.tanh(score/6)
    feedback = np.where(arrival,raw,np.minimum(raw,-0.65))
    feedback = np.where((m["crash"]+m["red"])>0,-1.,feedback)
    feedback = np.where(m["intervention"]>0,np.minimum(feedback,-0.25),feedback)
    return feedback,arrival,raw


class Policy(nn.Module):
    def __init__(self):
        super().__init__()
        self.base = nn.Sequential(nn.Linear(len(FEATURES),64),nn.Tanh(),nn.Linear(64,64),nn.Tanh())
        self.actor = nn.Linear(64,len(ACTIONS))
        self.value = nn.Linear(64,1)
        # Antisymmetric lateral head. Positive hazard offsets are to the right.
        self.lateral_weight = nn.Parameter(torch.zeros(()))

    def lateral(self,obs):
        return torch.distributions.Bernoulli(logits=self.lateral_weight*obs[...,8]*40)

    def learn_clearance(self):
        # My labels from actual holdout traces (seed, index, defect offset, prefer right).
        labels = [(72100,163,.34,0),(72100,2,.27,0),(72100,121,-.10,1),
                  (72100,109,-.09,1),(72101,161,-.04,1),(72101,220,-.03,1),
                  (72101,221,.14,0)]
        offsets = torch.tensor([r[2] for r in labels])
        right = torch.tensor([r[3] for r in labels],dtype=torch.float32)
        optimizer = torch.optim.Adam([self.lateral_weight],lr=.1)
        for _ in range(150):
            loss = nn.functional.binary_cross_entropy_with_logits(self.lateral_weight*offsets*40,right)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

    def forward(self,x):
        hidden = self.base(x)
        return self.actor(hidden),self.value(hidden).squeeze(-1)


def bootstrap(model,optimizer):
    # Initialize decisions from demonstrations before introducing stochastic exploration.
    for _ in range(450):
        x = torch.rand(512,len(FEATURES))
        x[:,8] = x[:,8]*2-1
        x[:,[6,10,12,15,16,17]] = (x[:,[6,10,12,15,16,17]]<.18).float()
        x[:,15] *= x[:,6]
        x[:,10] *= 1-x[:,12]
        y = torch.zeros(len(x),dtype=torch.long)
        y[x[:,16]>0] = 1
        y[x[:,17]>0] = torch.where(x[x[:,17]>0,8]>0,4,5)
        y[x[:,10]>0] = 3
        y[x[:,15]>0] = 2
        loss = nn.functional.cross_entropy(model(x)[0],y)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()


@torch.no_grad()
def rollout(model,judge,roads,count,seed,evaluate=False):
    env = Batch(roads,count,seed)
    steps = []
    for _ in range(600):
        obs = torch.from_numpy(env.observe())
        logits,value = model(obs)
        dist = Categorical(logits=logits)
        act = logits.argmax(1) if evaluate else dist.sample()
        lateral = model.lateral(obs)
        right = (lateral.probs>=.5).float() if evaluate else lateral.sample()
        active = ~env.done
        log_prob = dist.log_prob(act)+lateral.log_prob(right)*obs[:,17]
        reward = env.step(act.numpy(),2*right.numpy()-1)
        steps.append((obs,torch.stack([act,right.long()],1),log_prob,value,torch.tensor(reward,dtype=torch.float32),
                      torch.from_numpy(active)))
        if env.done.all():
            break
    feedback,arrived,raw = assess(env,judge)
    obs,act,logp,value,reward,mask = [torch.stack(column) for column in zip(*steps)]
    # Assign feedback to the actual final transition of each run, including timeouts.
    reward[mask.sum(0)-1,torch.arange(count)] += torch.tensor(8*feedback,dtype=torch.float32)
    total_reward = reward.sum(0).numpy()
    if not env.done.all() or not np.isfinite(total_reward).all():
        raise RuntimeError(f"Incomplete or non-finite rollout seed {seed}")
    if np.any(~arrived & ((feedback>=0)|(total_reward>=0))):
        raise RuntimeError(f"Positive payoff for failed trip in seed {seed}")
    if np.any(env.metrics["passed"]>1) or np.any(env.metrics["avoided"]+env.metrics["hole_hit"]>1):
        raise RuntimeError(f"Duplicate maneuver credit in seed {seed}")
    advantage = torch.zeros_like(value)
    gae = next_value = 0
    for t in reversed(range(len(steps))):
        delta = reward[t]+.995*next_value-value[t]
        gae = (delta+.995*.96*gae)*mask[t]
        advantage[t] = gae
        next_value = value[t]*mask[t]
    returns = (advantage+value)[mask]
    adv = advantage[mask]
    batch = (obs[mask],act[mask],logp[mask],returns,(adv-adv.mean())/(adv.std()+1e-6))
    rows = []
    for i,name in enumerate(env.names):
        m = {key:float(v[i]) for key,v in env.metrics.items()}
        rows.append(dict(reward_version=5,return_total=round(float(total_reward[i]),4),
                         judge_raw=round(float(raw[i]),5),route=name,seed=seed,index=i,start_m=int(env.origin[i]),length_m=int(env.length[i]),
                         progress_m=round(float(env.x[i]),2),arrived=bool(arrived[i]),mapped_hole=bool(env.mapped[i]),
                         judge=round(float(feedback[i]),5),judge_reward=round(float(feedback[i])*8,4),
                         mean_kmh=round(m["speed_sum"]/m["steps"]*3.6,2),peak_kmh=round(m["peak"]*3.6,2),
                         simulated_s=round(m["steps"]*DT,1),**{k:int(v) for k,v in m.items() if k not in ("speed_sum","peak")}))
    return batch,rows


def instructor_preferences(roads,judge,out):
    """My reviewed decisions from update 360, evaluation seed 907.
    Recreate the observations with the current simulator for replay during PPO.
    """
    teacher = Policy()
    teacher.load_state_dict(torch.load(out/"instructor_reference.pt",weights_only=True)["policy"],strict=False)
    env = Batch(roads,96,907)
    examples = []
    # At 31 the defect was left of center. At 9 the queue masked the same error.
    # At 11 braking recentered the car on a defect. At 21 and 39 pass only with room.
    reviewed = {31:"choose the larger clearance",9:"avoid after the queue moves",
                11:"hold lateral clearance through braking",21:"check the return gap",
                39:"wait for a complete passing window"}
    with torch.no_grad():
        for _ in range(600):
            obs = torch.from_numpy(env.observe())
            act = teacher(obs)[0].argmax(1).numpy()
            for i in reviewed:
                if env.done[i]:
                    continue
                if env.near[i] and not env.brake[i] and env.v[i]>0.5:
                    examples.append((obs[i],4 if env.hole_y[i]>0 else 5))
                elif env.clear[i] and not env.pass_mode[i]:
                    examples.append((obs[i],3))
                elif env.brake[i] and not env.follow[i]:
                    examples.append((obs[i],2))
                elif env.follow[i] and not env.near[i]:
                    examples.append((obs[i],1))
            env.step(act)
            if env.done.all():
                break
    return torch.stack([x for x,_ in examples]),torch.tensor([a for _,a in examples])


def update(model,optimizer,batch,preferences,minibatch=1024):
    device = next(model.parameters()).device
    batch = tuple(t.to(device) for t in batch)
    for _ in range(3):
        for ids in torch.randperm(len(batch[0]),device=device).split(minibatch):
            obs,act,old,returns,adv = (v[ids] for v in batch)
            logits,value = model(obs)
            dist = Categorical(logits=logits)
            log_prob = dist.log_prob(act[:,0])+model.lateral(obs).log_prob(act[:,1].float())*obs[:,17]
            ratio = (log_prob-old).exp()
            policy = -torch.minimum(ratio*adv,ratio.clamp(.8,1.2)*adv).mean()
            loss = policy+.25*nn.functional.smooth_l1_loss(value,returns)-.006*dist.entropy().mean()
            # Rehearse instructor corrections alongside the preference-scored returns.
            demos,labels = preferences
            loss = loss + .035*nn.functional.cross_entropy(model(demos)[0],labels)
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),.5,error_if_nonfinite=True)
            optimizer.step()
    return float(loss.detach())


def save(path,data):
    temp = path.with_suffix(".tmp")
    torch.save(data,temp)
    replace_file(temp,path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--updates",type=int,default=1200)
    parser.add_argument("--batch",type=int,default=64)
    parser.add_argument("--out",type=Path,default=Path(__file__).parent/"checkpoints"/"belagavi_feedback")
    parser.add_argument("--resume",action="store_true")
    parser.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    parser.add_argument("--trips",type=int)
    parser.add_argument("--minibatch",type=int,default=1024)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(2)
    torch.manual_seed(124)
    roads = profiles()
    judge = make_judge()
    model = Policy()
    optimizer = torch.optim.Adam(model.parameters(),lr=.004)
    first,steps,best = 1,0,-float("inf")
    if args.batch < 21 or args.updates < 1:
        parser.error("Use at least 21 parallel trips and one update")
    if args.resume:
        checkpoint = torch.load(out/"latest.pt",map_location="cpu",weights_only=True)
        if "lateral_weight" not in checkpoint["policy"]:
            model.load_state_dict(checkpoint["policy"],strict=False)
            model.learn_clearance()
        else:
            model.load_state_dict(checkpoint["policy"])
        judge.load_state_dict(checkpoint["judge"])
        if "lateral_weight" in checkpoint["policy"]:
            optimizer.load_state_dict(checkpoint["optimizer"])
        first,steps,best = checkpoint["update"]+1,checkpoint["steps"],checkpoint["best"]
        torch.set_rng_state(checkpoint["rng"])
        if checkpoint.get("reward_version") != 5:
            best = -float("inf")
            optimizer.param_groups[0]["lr"] = 0.00005
    else:
        if (out/"latest.pt").exists():
            raise FileExistsError("Use --resume or choose a fresh --out directory")
        bootstrap(model,optimizer)
        model.learn_clearance()
        optimizer = torch.optim.Adam(model.parameters(),lr=.00015)
    if not (out/"instructor_reference.pt").exists():
        save(out/"instructor_reference.pt",dict(policy=model.state_dict()))
    import time
    import copy
    runs = checkpoint.get("train_runs", (first-1)*64) if args.resume else 0
    if args.trips is not None:
        if args.trips <= runs:
            parser.error("Trip budget already reached")
        args.updates = first-1+(args.trips-runs+args.batch-1)//args.batch
    preferences = tuple(t.to(args.device) for t in instructor_preferences(roads,judge,out))
    # Keep NumPy stepping and inference together. Transfer whole PPO batches to the GPU.
    actor = model
    if args.device=="cuda":
        actor = copy.deepcopy(model).cuda()
        opt_state = optimizer.state_dict()
        for group in opt_state["param_groups"]:
            group.update(fused=True,foreach=False)
        optimizer = torch.optim.Adam(actor.parameters(),fused=True)
        optimizer.load_state_dict(opt_state)
        if args.resume and checkpoint.get("cuda_rng") is not None:
            torch.cuda.set_rng_state(checkpoint["cuda_rng"])
        print("PPO GPU",torch.cuda.get_device_name(),flush=True)
    print("Instructor decisions",len(preferences[1]),flush=True)
    print("Starting city tactical PPO",os.getpid(),len(roads),"routes",flush=True)
    analyser = Analyser(out,first)
    for iteration in range(first,args.updates+1):
        started = time.perf_counter()
        size = min(args.batch,args.trips-runs) if args.trips else args.batch
        batch,rows = rollout(model,judge,roads,size,10000+iteration)
        before = model.actor.weight.detach().clone()
        loss = update(actor,optimizer,batch,preferences,args.minibatch)
        if actor is not model:
            model.load_state_dict(actor.state_dict())
        runs += size
        steps += len(batch[0])
        change = float((before-model.actor.weight.detach()).norm())
        evaluate = iteration==first or iteration%10==0 or iteration==args.updates
        tests = rollout(model,judge,roads,192,9427,True)[1] if evaluate else []
        for group,split in [(rows,"train"),(tests,"evaluation")]:
            for row in group:
                row.update(update=iteration,split=split)
        temp = out/"episodes.tmp"
        temp.write_text("".join(json.dumps(row)+"\n" for row in rows+tests))
        replace_file(temp,out/f"episodes_{iteration:05d}.jsonl")
        analyser.check(iteration,rows,tests,size,loss,change)
        if evaluate:
            # Rank clean completions first, then feedback and demonstrated maneuvers.
            faults = sum(r["crash"]+r["red"]+int(r["intervention"]>0) for r in tests)
            quality = sum(r["arrived"]+0.1*r["judge"]+0.15*r["passed"]-0.15*(r["hole_hit"]-r["mitigated"]) for r in tests)/len(tests)
            quality -= 2*faults
            improved = quality>best
            best = max(best,quality)
        checkpoint = dict(train_runs=runs,cuda_rng=torch.cuda.get_rng_state() if args.device=="cuda" else None,
                          reward_version=5,policy=model.state_dict(),judge=judge.state_dict(),optimizer=optimizer.state_dict(),
                          update=iteration,steps=steps,best=best,features=FEATURES,actions=ACTIONS,rng=torch.get_rng_state())
        save(out/"latest.pt",checkpoint)
        if evaluate and improved:
            save(out/"best.pt",checkpoint)
        status = dict(pid=os.getpid(),update=iteration,target=args.updates,steps=steps,
                      train_runs=runs,target_runs=args.trips or runs+(args.updates-iteration)*args.batch,
                      device=str(next(actor.parameters()).device),batch=size,minibatch=args.minibatch,
                      trips_per_second=round(size/(time.perf_counter()-started),1),
                      gpu_peak_mb=torch.cuda.max_memory_allocated()/1048576 if args.device=="cuda" else 0,
                      actor_change=change,loss=loss,
                      finished=iteration==args.updates or (out/"STOP").exists())
        (out/"status.tmp").write_text(json.dumps(status,indent=2))
        replace_file(out/"status.tmp",out/"status.json")
        if evaluate:
            summary = {k:sum(row[k] for row in tests) for k in ("arrived","crash","red","hole_hit","avoided","passed","stops","stalled","timed_out","intervention")}
            print(json.dumps(dict(update=iteration,steps=steps,eval_runs=len(tests),loss=round(loss,5),
                                  actor_change=round(change,6),quality=round(quality,4),**summary)),flush=True)
        if (out/"STOP").exists():
            break


if __name__=="__main__":
    main()

