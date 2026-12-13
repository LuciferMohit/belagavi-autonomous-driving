"""Local run checks. No network calls or chat API."""
import json
import math
import os
import time
from collections import Counter
from pathlib import Path

EVENTS = ("arrived","crash","red","stalled","timed_out","passed","started_pass",
          "avoided","hole_hit","mitigated","stops","unsafe","overspeed","slow","free")

def replace_file(src,dest):
    # Windows readers can briefly deny rename access. Keep the prior file intact.
    for attempt in range(31):
        try:
            os.replace(src,dest)
            return
        except PermissionError:
            if attempt == 30:
                raise
            time.sleep(min(.05*2**attempt,1))

def write_json(path, data):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False))
    replace_file(tmp,path)

def inspect(rows, size):
    if len(rows)!=size:
        raise ValueError("missing episodes")
    stats = Counter(runs=size)
    examples = {}
    for i,r in enumerate(rows):
        def require(flag,why):
            if not flag:
                raise ValueError(f"{why} seed={r['seed']} index={i}")
        require(r["index"]==i and r["seed"]==rows[0]["seed"],"duplicate or missing run")
        require(all(math.isfinite(x) for x in r.values() if isinstance(x,float)),"nonfinite")
        require(sum(r[k] for k in ("arrived","stalled","timed_out"))+bool(r["red"] or r["crash"])==1,"terminal state")
        require(r["arrived"] or max(r["judge"],r["return_total"])<0,"rewarded failure")
        require(not r["intervention"] or r["judge"]<0,"rewarded rescue")
        require(r["passed"]<=r["started_pass"]<=1 and r["mitigated"]<=r["hole_hit"]
                and r["avoided"]+r["hole_hit"]<=1,"invalid event credit")
        require(0<r["steps"]<=600 and r["slow"]<=r["free"]<=r["steps"],"invalid duration")
        require(not r["arrived"] or r["progress_m"]>=r["length_m"]-1.01,"early arrival")
        stats.update({k:int(r[k]) for k in EVENTS})
        stats["intervened"]+=int(r["intervention"]>0)
        stats["unmitigated"]+=r["hole_hit"]-r["mitigated"]
        stats["failed"]+=int(not r["arrived"])
        stats["raw_positive_failures"]+=int(not r["arrived"] and r["judge_raw"]>0)
        for event in ("crash","red","stalled","timed_out","intervention","unsafe","overspeed","hole_hit"):
            if r[event]:
                examples.setdefault(event,i)
    return dict(stats),examples

class Analyser:
    def __init__(self,out,first):
        self.out=out
        self.data=dict(first=first,train=Counter(),evaluation=Counter(),consecutive_bad=0,frozen=0)
        path=out/"analysis.json"
        if path.exists():
            old=json.loads(path.read_text())
            if old["update"]==first-1 and not old.get("alarm"):
                self.data=old
                for key in ("train","evaluation"):
                    self.data[key]=Counter(old[key])

    def check(self,n,rows,tests,size,loss,change):
        d=self.data
        d.update(update=n,alarm=None)
        if not math.isfinite(loss+change):
            raise ValueError("nonfinite update")
        d["frozen"]=d["frozen"]+1 if change==0 else 0
        for split,batch,count in (("train",rows,size),("evaluation",tests,192)):
            if not batch:
                continue
            stats,examples=inspect(batch,count)
            d[split].update(stats)
            with (self.out/"analysis.jsonl").open("a") as f:
                print(json.dumps(dict(update=n,split=split,seed=batch[0]["seed"],
                                      examples=examples,**stats)),file=f)
            if split=="evaluation":
                d["latest_eval"]=dict(update=n,**stats)
                bad=(stats["failed"] or stats["intervened"]>2 or stats["unmitigated"]>2
                     or stats["unsafe"]>5 or stats["passed"]==0
                     or stats["slow"]>0.40*max(1,stats["free"]))
                d["consecutive_bad"]=d["consecutive_bad"]+1 if bad else 0
            elif stats["failed"]>count*.15:
                d["alarm"]="training failures above 15%"
        if d["consecutive_bad"]>=3:
            d["alarm"]="three consecutive poor validation batches"
        if d["frozen"]>=10:
            d["alarm"]="actor weights unchanged for ten updates"
        write_json(self.out/"analysis.json",d)
        if d["alarm"]:
            raise RuntimeError(d["alarm"])
