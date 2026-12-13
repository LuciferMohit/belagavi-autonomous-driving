# Belagavi City Reinforcement Learning Driver

This project trains a PPO agent to drive the existing Chaos sports car around a closed circuit in the Belagavi city blockout. The current stage is single-car road following; it does not yet include traffic, pedestrians, signals, or free-roaming navigation across every street.

## City circuit

The route is stored in `RL/circuit_track_points.json` and follows:

`Khade Bazar → Ramdev Galli → Maruti Galli → Kaktives Road → Khade Bazar`

- Length: approximately 1.30 km.
- Direction: left-hand traffic.
- Samples: approximately 1 m apart, with position, tangent, heading, and curvature.
- Route generation and road-edge clearance check: `Content/Python/prepare_belagavi_circuit.py`.
- Route preview: `Content/Python/belagavi_circuit_preview.png`.
- Reset spawn: loaded from the route JSON by both Python training and the Unreal bridge.

To regenerate the route after changing its generator:

```powershell
python "D:\UE Projects\Driver\Content\Python\prepare_belagavi_circuit.py"
```

## Observation and actions

The 17-dimensional observation contains forward and lateral speed, yaw rate, lane offset, heading error, lap progress, four lookahead positions, and upcoming curvature.

Continuous actions are steering `[-1, 1]`, throttle `[0, 1]`, and brake `[0, 1]`. Rewards favor route progress, lane centering, correct heading, and safe cornering. Episodes terminate for excessive route departure or driving against the route direction. The timeout allows up to 6000 control steps.

## Training

The simulator is useful for pipeline checks and preliminary PPO training:

```powershell
python "D:\UE Projects\Driver\RL\train.py" sim 60000
```

For live Unreal training, start the socket server first:

```powershell
python "D:\UE Projects\Driver\RL\train.py" socket 60000
```

Then run this in Unreal's Python console and press **Play**:

```python
import ue_car_controller
```

The bridge streams vehicle telemetry over `127.0.0.1:9876`, applies steering/throttle/brake inputs, and resets the car to the city spawn between episodes. Keep the main level `/Game/VehicleTemplate/Maps/Lvl_VehicleBasic` open.

City training writes `best_city_model.pt`, `latest_city_model.pt`, and `training_city_log.csv` under `RL/checkpoints`. The older circuit checkpoints are preserved separately and should not be treated as trained for the city route.

## Evaluation

```powershell
python "D:\UE Projects\Driver\RL\evaluate.py" "D:\UE Projects\Driver\RL\checkpoints\best_city_model.pt" 5 socket
```

Start the evaluation command before importing `ue_car_controller` and entering Play mode. Lap detection and printed road limits use the current city route metadata.

`RL/run_live_agent.py` provides the alternative continuous inference server with curvature-based speed control. It also expects `best_city_model.pt`; a policy must be trained before live evaluation can produce meaningful driving behavior.

## Update 2026-11-25: street pass and two-stage training

City geometry is now built by `Content/Python/build_belagavi_streets.py` (offline, pure Python) and
`Content/Python/build_belagavi_streets_ue.py` (run in Unreal's Python box). Roads, markings and 4,273
buildings are tiled static meshes in `/Game/Belagavi/Meshes` (Nanite off, complex-as-simple collision on
roads and buildings, no collision on markings). Backup of the previous cube city:
`Saved/Backups/Streets_20261125`.

One-command training (runs both stages in a console window):

```powershell
RL\run_city_training.bat <path\to\python.exe> 300000 60000
```

or from Unreal's Python box: `exec(open(r'D:/UE Projects/Driver/Content/Python/launch_city_training_ue.py').read(), {'__name__': '__main__'})`

1. Simulator pre-training -> `checkpoints/best_sim_city_model.pt`, `training_sim_city_log.csv`, `sim_city_stdout.log`.
2. Live Unreal training, warm-started from stage 1 -> `best_city_model.pt`, `training_city_log.csv`, `live_city_stdout.log`.
   In Unreal run `import importlib, init_unreal; importlib.reload(init_unreal)` and press Play; the bridge
   connects as soon as stage 2 opens port 9876.

`train.py` takes an optional third argument: a checkpoint to warm-start from. Live mode now also ends an
episode when the car is stuck (under 2 km/h for 3 s after a 2 s grace period), and the Unreal bridge waits up
to 60 s for the trainer, so PPO updates no longer drop the connection.
