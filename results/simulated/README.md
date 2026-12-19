# Simulated results (not model experiments)

Everything in this folder comes from **simulated traffic or the fake model** and is marked `"kind": "simulated"`.
It shows that the Phase 3 infrastructure works (simulator, faults, shadow rollout, drift, ablation harness) and
regenerates from one command with seed 42. It says **nothing about answer quality**: the fake model is a
deterministic rule-based stand-in.

| File | Command | What it checks |
| --- | --- | --- |
| `sim_normal_phase1_fake_seed42.json` | `make simulate` | 300 sessions, 15% faults, 20% shadow runs (prompt v2) |
| `sim_normal_phase2_fake_seed42.json` | `make sim-phase2` | drifted mix: more comparisons, longer documents |
| `drift_fake_seed42.json` | `python -m simulator.drift --reference sim_normal_phase1_fake_seed42.json --current sim_normal_phase2_fake_seed42.json` (command stored in the file) | PSI on request features, KS on latency/confidence/tokens |
| `drift_fake.json` | first run, Dec 18 (`make sim-phase2 --drift-out`); kept unchanged (append-only), superseded by `drift_fake_seed42.json` with identical numbers | |
| `ablation_fake.json` | `make ablation` | single vs multi-agent harness on the 40 dev cases |

Latencies here are from a CPU container with the fake model. Real-model results (model comparison, learning,
ablation, shadow, judge kappa) go directly in `results/` once the Phase 2 model is chosen.
