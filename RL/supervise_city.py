"""Supervise one bounded training session and independently examine best.pt."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from city_analyser import write_json,inspect

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"checkpoints"/"belagavi_feedback"

def status(**info):
    write_json(OUT/"supervisor.json",dict(pid=os.getpid(),timestamp=time.time(),**info))

def run(target,device,batch,minibatch,trips):
    extra=["--device",device,"--minibatch",str(minibatch)]
    if trips:
        extra.extend(["--trips",str(trips)])
    if (OUT/"STOP").exists():
        raise RuntimeError("STOP requested")
    with (OUT/"supervised.log").open("a") as log:
        child=subprocess.Popen([sys.executable,"-u",str(ROOT/"train_city_feedback.py"),
            "--resume","--updates",str(target),"--batch",str(batch),*extra],stdout=log,stderr=subprocess.STDOUT)
        try:
            previous=None
            while True:
                state=json.loads((OUT/"status.json").read_text())
                if previous!=state["update"]:
                    previous=state["update"]
                    last=time.monotonic()
                    status(state="training",trainer=child.pid,update=previous,target_runs=trips,train_runs=state["train_runs"],device=device)
                if time.monotonic()-last>180:
                    raise TimeoutError("No checkpoint progress for 180s")
                try:
                    code=child.wait(timeout=5)
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait()
        if code:
            raise RuntimeError(f"trainer exited {code}, see supervised.log")
        state=json.loads((OUT/"status.json").read_text())
        if (state["train_runs"]!=trips if trips else state["update"]!=target):
            if not (OUT/"STOP").exists():
                raise RuntimeError("premature exit")
            status(state="paused",update=state["update"])
            return
        target=state["update"]
        seed=900000+target
        status(state="exam",update=target)
        output=subprocess.check_output([sys.executable,str(ROOT/"exam_city_feedback.py"),
                "--seed",str(seed),"--count","24"],stderr=log,timeout=300,text=True)
        report=json.loads(output)
        records=OUT/f"exam_{report['update']}_{seed}.jsonl"
        rows=[json.loads(line) for line in records.read_text().splitlines()]
        for i in range(0,6144,256):
            inspect(rows[i:i+256],256)
        review=(report["arrived"]!=6144 or report["interventions"] or report["unsafe"]
                or report["hole_hit"]>report["mitigated"] or report["passed"]==0
                or report["free_slow_ratio"]>.40 or report["overspeed"])
        status(state="review_required" if review else "exam_passed",update=target,exam=report)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--updates",type=int,default=5000)
    parser.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    parser.add_argument("--batch",type=int,default=64)
    parser.add_argument("--minibatch",type=int,default=1024)
    parser.add_argument("--trips",type=int)
    args=parser.parse_args()
    import msvcrt
    with (OUT/"supervisor.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        try:
            run(args.updates,args.device,args.batch,args.minibatch,args.trips)
        except Exception:
            status(state="error",error=traceback.format_exc())
            raise
