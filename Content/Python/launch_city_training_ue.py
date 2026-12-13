"""
Run inside Unreal's Python console to start RL training in a separate console window:
    exec(open(r'D:/UE Projects/Driver/Content/Python/launch_city_training_ue.py').read(), {'__name__': '__main__'})
Finds a Python interpreter that has torch + numpy, then runs RL/run_city_training.bat with it.
"""
import json
import os
import shutil
import subprocess

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
RL_DIR = os.path.join(PROJECT, "RL")
REPORT = os.path.join(PROJECT, "Saved/rl_launch_report.json")
report = {"candidates": []}

candidates = []
for name in ("python", "python3", "py"):
    path = shutil.which(name)
    if path:
        candidates.append(path)
local = os.environ.get("LOCALAPPDATA", "")
for version in ("312", "311", "313", "310"):
    candidates.append(os.path.join(local, "Programs", "Python", "Python" + version, "python.exe"))
    candidates.append(os.path.join("C:\\", "Python" + version, "python.exe"))
seen = set()
chosen = None
for path in candidates:
    if not path or path.lower() in seen or not os.path.exists(path) or "windowsapps" in path.lower():
        continue
    seen.add(path.lower())
    try:
        out = subprocess.run([path, "-c", "import sys, torch, numpy; print(sys.executable, torch.__version__, torch.cuda.is_available())"],
                             capture_output=True, text=True, timeout=120, creationflags=0x08000000)
        report["candidates"].append({"path": path, "rc": out.returncode, "out": out.stdout.strip(), "err": out.stderr.strip()[-300:]})
        if out.returncode == 0:
            chosen = out.stdout.split()[0]
            break
    except Exception as exc:
        report["candidates"].append({"path": path, "error": str(exc)})

report["python"] = chosen
if chosen:
    subprocess.Popen(["cmd", "/c", os.path.join(RL_DIR, "run_city_training.bat"), chosen, "300000", "60000"],
                     cwd=RL_DIR, creationflags=subprocess.CREATE_NEW_CONSOLE)
    report["started"] = True
    unreal.log_warning("[RL Launch] Training started with " + chosen)
else:
    report["started"] = False
    unreal.log_error("[RL Launch] No Python with torch found - see " + REPORT)
with open(REPORT, "w", encoding="utf-8") as handle:
    json.dump(report, handle, indent=1)
