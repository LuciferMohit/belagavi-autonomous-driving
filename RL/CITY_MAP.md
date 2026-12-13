# Two-pin driving in Belagavi

Open Lvl_VehicleBasic in the editor and press Play in the viewport. The city map is north-up. Click A and B to project onto the nearest road centrelines. Click again to move B. Clear resets both. Zoom in centres on the last pin. Swap pins recomputes the directed path. Use listed locations restores the five original routes. After driving, choose Choose on city map to plan again.

The map runs in the editor plugin. The -BelagaviAI launch switch enables the trained policy adapter for the main level. Run python RL/export_live_city.py before launching on another machine to generate Saved/live_actor.json from the checkpoint. Without the switch, the route follower runs on its own.

The router restores shared OSM nodes on simplified polylines. Dijkstra minimises directed centreline length between the two projections. The preview distance measures the final driven path after adding lane offsets and rounding corners. One-way access is read from layout.json. Unconnected endpoints are rejected. The router does not model turn restrictions beyond road direction, temporary closures, live delays or turning-radius feasibility.

The car combines route tracking, speed limits, signal and gap safeguards and optional checkpoint decisions. Passing remains disabled in live mode. Validate any unfamiliar route before using it for a demonstration. Run python RL/test_city_router.py for routing checks. RL/check_live_city.py compares the most recent live log with the latest training checkpoint.
