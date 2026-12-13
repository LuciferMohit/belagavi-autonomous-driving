"""
Start an RL job from Unreal's Python box in its own console window (output also tee'd to a log):
    exec(open(r'D:/UE Projects/Driver/Content/Python/launch_rl_job_ue.py').read(), {'__name__': '__main__', 'JOB': 'train'})
JOB = 'train' -> RL/train_demo_policy.py      (log: RL/checkpoints/demo_training_stdout.log)
JOB = 'live'  -> RL/run_live_agent.py         (log: RL/checkpoints/live_demo_stdout.log)
JOB = 'train_live' -> RL/train_live.py       (log: RL/checkpoints/live_training_stdout.log), optional STEPS
Also moves the level's Player Start onto the RL route spawn and reloads the in-editor bridge.
"""
import importlib
import json
import os
import subprocess

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
RL_DIR = os.path.join(PROJECT, "RL")
job = globals().get("JOB", "train")
report_path = os.path.join(PROJECT, "Saved/rl_launch_report.json")
try:
    previous = json.load(open(report_path, encoding="utf-8"))
except Exception:
    previous = {}
python = previous.get("python") or "python"
scripts = {"train": ("train_demo_policy.py", "demo_training_stdout.log", []),
           "live": ("run_live_agent.py", "live_demo_stdout.log", []),
           "train_live": ("train_live.py", "live_training_stdout.log", [str(globals().get("STEPS", 36000))])}
script, logname, extra = scripts[job]
report = {"python": python, "job": job}

# Player Start -> route spawn (editor world only)
if unreal.EditorLevelLibrary.get_game_world() is None:
    route = json.load(open(os.path.join(RL_DIR, "circuit_track_points.json"), encoding="utf-8"))
    spawn = route["spawn"]
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for actor in actors.get_all_level_actors():
        if isinstance(actor, unreal.PlayerStart):
            actor.set_actor_location_and_rotation(unreal.Vector(*spawn["location_cm"]),
                                                  unreal.Rotator(roll=0.0, pitch=0.0, yaw=spawn["yaw_deg"]), False, True)
            report["player_start"] = spawn
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()

import init_unreal  # noqa: E402
importlib.reload(init_unreal)

command = (f"& '{python}' -u '{os.path.join(RL_DIR, script)}' {' '.join(extra)} 2>&1 | "
           f"Tee-Object -FilePath '{os.path.join(RL_DIR, 'checkpoints', logname)}'; Read-Host 'Finished - press Enter to close'")
subprocess.Popen(["powershell", "-NoProfile", "-Command", command], cwd=RL_DIR, creationflags=subprocess.CREATE_NEW_CONSOLE)
report["started"] = True
json.dump(report, open(os.path.join(PROJECT, f"Saved/rl_job_{job}.json"), "w", encoding="utf-8"), indent=1)
unreal.log_warning(f"[RL Launch] {job} started: {script}")
