# Autonomous Driving for Indian Roads | Belagavi

![Belagavi at dusk in Unreal Engine](Review/Belagavi_Covers/BelagaviDusk.png)

Choose two points in central Belagavi, preview the shortest route by road distance, and watch a car follow it through left-hand traffic in Unreal Engine. The project combines a directed road network, a vehicle controller and a learned policy for speed and pothole decisions.

## Run the city demo

1. Open `Driver.uproject` in Unreal Engine 5.8 on Windows with the Python Editor Script Plugin and the project’s listed plugins enabled.
2. Open `Content/VehicleTemplate/Maps/Lvl_VehicleBasic` and press Play in the editor viewport.
3. Select a start and destination on the map. Check the route preview and start the drive.

For the learned policy, install NumPy and PyTorch in your Python environment. From the project root in PowerShell, run the following before launching the editor. Adjust the engine path for your installation.

```powershell
New-Item -ItemType Directory -Force Saved
python RL/export_live_city.py
& "C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe" "$PWD\Driver.uproject" -BelagaviAI
```

The export checks 512 decisions against the trained PyTorch model. The Unreal controller handles steering, signal stops and vehicle gaps. Overtaking is confined to the Python environment.

![Driver workflow](Review/Competition/Driving-Workflow.png)

## Training and evaluation

Training used 320,000 short trips, PPO, instructor demonstrations and a preference model trained on AI-authored comparisons. In a separate Python evaluation, the final policy completed 6,144 trips with zero recorded crashes or red-light violations. Nine trips required emergency intervention and 74 pothole encounters resulted in low-speed contact. These results cover simulated traffic on familiar road profiles.

- [City routing and controls](RL/CITY_MAP.md)
- [Training and monitoring](RL/BELAGAVI_TRAINING.md)
- [Final evaluation metrics](RL/checkpoints/belagavi_feedback/exam_1205_901205.json)
- [Study area](Review/Competition/Belagavi-Streets.png) and [evaluation chart](Review/Competition/Evaluation-Results.png)

Road geometry © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the Open Database License 1.0. The project includes Unreal vehicle template assets subject to Epic’s applicable terms.
