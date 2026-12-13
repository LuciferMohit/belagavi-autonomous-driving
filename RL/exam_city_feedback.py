"""Independent driving checks for the Belagavi tactical model. No policy updates."""
import argparse
from collections import Counter
import json
from pathlib import Path
import torch
from train_city_feedback import Policy, make_judge, profiles, rollout

def exam(folder,seed,count,checkpoint="best"):
    torch.set_num_threads(2)
    torch.manual_seed(124)
    state = torch.load(folder/f"{checkpoint}.pt",map_location="cpu",weights_only=True)
    model = Policy()
    model.load_state_dict(state["policy"])
    judge = make_judge()
    judge.load_state_dict(state["judge"])
    roads = profiles()
    rows = []
    for s in range(seed, seed+count):
        rows.extend(rollout(model,judge,roads,256,s,True)[1])
    for r in rows:
        r.update(split="exam",update=state["update"])
    output = folder/f"exam_{state['update']}_{seed}"
    output.with_suffix(".jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    summary = {k:sum(r[k] for r in rows) for k in ("arrived","crash","red","passed","started_pass",
              "avoided","hole_hit","mitigated","stops","unsafe","timed_out","stalled","overspeed")}
    summary.update(checkpoint=checkpoint,update=state["update"],runs=len(rows),peak_kmh=max(r["peak_kmh"] for r in rows),
                   interventions=sum(r["intervention"]>0 for r in rows),
                   free_slow_ratio=sum(r["slow"] for r in rows)/max(1,sum(r["free"] for r in rows)))
    summary["issues"] = dict(Counter(r["route"] for r in rows if not r["arrived"] or r["intervention"] or r["unsafe"]))
    output.with_suffix(".json").write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary))

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,required=True)
    parser.add_argument("--count",type=int,default=6)
    parser.add_argument("--checkpoint",choices=["best","latest"],default="best")
    args = parser.parse_args()
    exam(Path(__file__).parent/"checkpoints"/"belagavi_feedback",args.seed,args.count,args.checkpoint)
