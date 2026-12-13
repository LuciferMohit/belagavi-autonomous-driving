# Belagavi supervised tactical PPO

The local trainer samples short road segments from city profiles with random traffic and hazards. The learned preference judge scores every trip using a fixed set of AI-authored comparisons. PPO also uses simulator rewards and instructor demonstrations. There is no online LLM call. This model does not drive Unreal directly.

Run from the project root with an existing checkpoint. Only run one trainer at a time.

    python RL/supervise_city.py --device cuda --batch 1024 --minibatch 8192 --trips 320000

The trip target is cumulative. The first 951 updates used 64 trips each. This run resumes at 60,864 trips, trains on 253 batches of 1,024 and finishes with 64. Validation and exam trips are excluded. Use train_runs and target_runs in status.json for progress. The number of PPO updates changes with batch size.

The NumPy simulator, rollout inference and preference scoring run on CPU. CUDA handles PPO policy and value learning, instructor rehearsal, gradient clipping and fused Adam. The larger batches reduce the number of policy refreshes. Compare validation metrics when changing these settings. PyTorch checkpoints include GPU optimizer tensors, so use map_location="cpu" when loading them on a CPU. For CPU training use --device cpu. Only resume when the target exceeds the saved trip count. To pause at the next checkpoint, create an empty STOP file in RL/checkpoints/belagavi_feedback. Rename STOP before resuming. Review any alarm before restarting.

In that folder, supervisor.json gives the job state, analysis.json gives counters since analyser installation, and analysis.jsonl lists batch counts and example indices into episodes_NNNNN.jsonl. Training uses stochastic actions. Validation repeats the same 192 cases for comparison every ten updates and on startup and completion. Counts of unsafe requests and overspeed are time steps. Interventions count affected trips in the analyser. A mitigated hit is still contact. Free-road slow time includes acceleration.

The analyser rejects corrupt or missing records, contradictory outcomes and invalid reward credit before checkpoint replacement. Training stops on more than 15% failed trips in a batch, ten unchanged actor updates, or three consecutive poor validations. A poor validation has any failure, more than two rescued trips or unmitigated hits, more than five unsafe requests, no completed passes, or over 40% slow free-road steps. A separate process watches for trainer exit and 180 seconds without progress. On error inspect supervised.log and supervisor.json. A rejected batch may have an episode file newer than latest.pt.

On normal completion the supervisor examines best.pt on 24 additional seeds with 256 trips each. See supervisor.json and exam_* files. An exam pass only applies to this simulator. Validate the selected policy in Unreal separately.
