# Belagavi RL driving demo

Policy: `RL/demo/belagavi_demo_policy.pt` (frozen copy; training never overwrites it).
Also kept: `belagavi_live_snapshot.pt` (policy after a few minutes of live PPO in Unreal).

## Before you start
1. Close any running training console window (only one program can use port 9876).
2. Open `D:\UE Projects\Driver\Driver.uproject`, level `Lvl_VehicleBasic`, Play stopped.

## Run the demo
1. In Unreal's **Python** box (bottom bar, next to Output Log) paste and press Enter:
   exec(open(r'D:/UE Projects/Driver/Content/Python/launch_rl_job_ue.py', encoding='utf-8').read(), {'__name__': '__main__', 'JOB': 'live'})
   A PowerShell window opens: "Waiting for Unreal (reload init_unreal, then press Play)...".
   (Alternative without Unreal's box: in a terminal run
    python "D:\UE Projects\Driver\RL\run_live_agent.py"
    then in Unreal's Python box run: import importlib, init_unreal; importlib.reload(init_unreal))
2. Click back into Unreal and press **Play**.
3. The car is reset to the loop start on Khade Bazar, holds for ~1 s, then the neural network drives:
   steering, throttle and brake all come from the policy; a governor only caps speed at 38 km/h.
4. The console prints speed, lane offset and a "LAP n COMPLETE" banner each lap (~1274 m loop).
   If the car ever leaves the lane area, turns the wrong way or gets stuck, it is reset automatically.
5. To finish: press **Stop** in Unreal, then close the PowerShell window.

Use another policy: python RL\run_live_agent.py RL\demo\belagavi_live_snapshot.pt

## Regression baseline

From the project root, use an external Python installation with NumPy and PyTorch.
Use a new JSON filename for each run. The evaluator records the policy and route hashes.

```powershell
python RL/evaluate.py RL/demo/belagavi_demo_policy.pt 2 sim --demo-governor --report RL/demo/sim_check.json
python RL/evaluate.py RL/demo/belagavi_demo_policy.pt 1 socket --demo-governor --report RL/demo/unreal_check.json
```

For the socket run, reload `init_unreal` in Unreal's Python console, then press **Play** once the evaluator is waiting. The evaluator ends each successful episode after one full lap of signed route progress.

- Saved results are in `baseline_sim.json` and `baseline_unreal.json`.
- A lane departure means the car exceeded the current route's lateral limit of 3.3 m.
- Collision counts are currently unavailable. The simulator has no collision geometry, and the current Chaos vehicle did not emit a verified hit signal in the Unreal impact test. Both reports record `null` for collisions.
- Simulator time is measured in simulation steps. Unreal time is wall-clock time after the reset settles.
- The replayable project snapshot is `Saved/Backups/DemoBaseline_20261211/Driver_Demo_Baseline.zip`. It includes the map, World Partition packages, assets, bridge, route, and frozen policy.

## Talking points
- City: OpenStreetMap blockout of Khade Bazar / Ganapati Galli, Belagavi (ODbL), 4,273 buildings,
  marked roads; route Khade Bazar -> Ramdev Galli -> Maruti Galli -> Kaktives Road, left-hand traffic.
- Policy: 17-input MLP (speed, lane offset, heading, 4 look-ahead points, curvature) -> steer/throttle/brake.
- Training: imitation (DAgger) from a scripted reference driver in a fast simulator, then PPO, then
  live PPO inside Unreal via a socket bridge at 20 Hz.
- Limits: one fixed loop, no traffic/pedestrians/signals, uses route geometry not cameras.
