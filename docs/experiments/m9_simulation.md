# M9 (C10): 300 simulated sessions, phase 1 and phase 2 — verified; alerts and screenshots pending

Status (Dec 20): phase 1 and phase 2 are done, verified and committed unchanged. **M9 is not complete**: the
Grafana check, the four alert experiments and the screenshots are still to run.

**Fake model.** These runs check the monitoring pipeline: traffic, injected faults, traces and metrics, and drift
detection. Their pass rates, confidences, token counts and latencies come from the deterministic stand-in model.
They say nothing about Qwen 2.5 3B accuracy, which comes from the real-model results files (M3, M4, M10).

## Files (committed byte-for-byte)

| File | sha256 (first 12) | What |
| --- | --- | --- |
| `results/simulated/sim_m9_phase1_fake_seed42_20261220_085944.json` | `90c232bb9d3f` | 300 sessions, reference traffic mix |
| `results/simulated/sim_m9_phase2_fake_seed42_20261220_085944.json` | `8e156eb17223` | 300 sessions, drifted mix, with the PSI/KS report against phase 1 |
| `results/simulated/m9_analysis_20261220_085944.json` | — | `python -m scripts.m9_sim_analysis` (recomputation, provenance, timeout analysis) |
| `docs/experiments/figures/c10_m9_drift_psi.svg` | — | same command |

Both runs: `kind` "simulated", model `fake`, seed 42, 15% fault rate, 20% shadow rate (prompt v2), concurrency 4,
MCP in process, commit `843a321`, clean tree (runtime identical to the frozen `059f78d`). Run on Maro's Windows
laptop. Phase 1 took 7,448.8 s of wall time and phase 2 took 11,153.0 s.

## Verified

- **Sessions:** 300 in each file, with 300 unique session numbers, users and trace ids.
- **Summaries:** every summary number (statuses, outcomes, escalation rate, online pass rates, p50/p95 latency,
  mean tokens, shadow agreement) recomputes from the session records exactly (`simulator.run.summarize`).
- **Drift:** recomputed from both files' sessions with `simulator.drift.drift_report`, it equals the stored report.
  It also matches the values Maro reported:

| Signal | Statistic | Value | Threshold | Drift |
| --- | --- | ---: | --- | --- |
| Workflow mix | PSI | 0.4390 | > 0.2 | yes |
| Documents per request | PSI | 0.5366 | > 0.2 | yes |
| Document length (characters) | PSI | 0.3982 | > 0.2 | yes |
| Page count | PSI | 0.0912 | > 0.2 (0.1 moderate) | no |
| Latency | KS | 0.1867, p = 0.000046 | p < 0.05 | yes |
| Confidence | KS | 0.2600, p < 1e-6 | p < 0.05 | yes |
| Tokens | KS | 0.2667, p < 1e-6 | p < 0.05 | yes |
| Overall | — | drift detected | — | **true** |

  The phase 2 mix is drifted on purpose (more comparisons, longer documents), so detecting it is the expected
  result: the detector works. The confidence, token and latency shifts follow from the different workflow mix on
  the fake model, not from any model change.
- **Provenance:** phase 1 equals the deterministic plan (`plan_sessions`, seed 42, phase 1) on all 300 sessions:
  case, fault, shadow flag and request. Phase 2 matches on 298 of 300. Sessions 26 and 109 drew the neighbouring
  case of the same scenario (DOC_008 instead of DOC_007, DOC_009 instead of DOC_010). Phase 2 weights cases by
  the documents' size on disk, and on a Windows checkout Git converts the line endings of the PDF files (they
  contain no NUL byte, so Git treats them as text), which changes their size slightly. The fault and shadow draws
  of every session are unchanged, and nothing was picked by hand. A `.gitattributes` line `*.pdf binary` would
  make the sizes identical everywhere. That change is left for the team because it touches the dataset checkout.

## The inherited-timeout hypothesis: supported by the session records

**What happened.** Of 17 sessions with an injected `tool_timeout` (6 in phase 1, 11 in phase 2), 16 took 30 or
60 minutes each. They account for 95.8% (phase 1) and 96.9% (phase 2) of all session-seconds. No other session
took longer than 19 s.

**What the records show.**
- Every timed-out call recorded its own deadline in its error text: `extract_fields: timeout (no answer in 600.0s)`
  and `check_requirements: timeout (no answer in 600.0s)`. So the effective timeout for the two tools that call the
  model was **600 s**.
- The MCP client makes 1 attempt plus 2 retries, so 3 × 600 s ≈ 1,800 s per timed-out call. One call per
  extraction or requirement session gives about 30 min (1,803-1,806 s observed). Two calls per comparison give
  about 60 min (3,607-3,618 s observed).
- With the simulator's intended fake-model settings (`LLM_TOOL_TIMEOUT_S=2`, `TOOL_TIMEOUT_S=1`,
  `FAULT_TIMEOUT_EXTRA_S=0.5`), the same calls would take about 3 × 2 s.

**Why 600 s.** 600 is not a default anywhere in the code (the app's default is 120 s; `.env.example` sets
nothing). `simulator.run.configure` sets the short values with `os.environ.setdefault`, so a value already in the
shell's environment wins. A value in `.env` cannot win, because environment variables take precedence over `.env`
in the settings. The only way to get 600 s is therefore `LLM_TOOL_TIMEOUT_S=600` set in the PowerShell window
before the run, most likely left over from earlier real-model work. The records confirm the effective value; where
it was set is inferred from the code. Maro can confirm it with `echo $env:LLM_TOOL_TIMEOUT_S` in that window. No
search-tool timeout was injected, so the files do not show whether `TOOL_TIMEOUT_S` was also inherited.

**What it changes, and what it does not.**
- **Not changed:** each session's outcome. An injected timeout always sleeps past the deadline, so the call fails
  whatever the deadline: 16 of the 17 sessions are infrastructure failures either way. The 17th (phase 2,
  session 233) never called the faulted tool and ended as a wrong answer in 3.3 s. Also unchanged: pass rates,
  escalation rates, statuses, the PSI request features and the drift decision.
- **Changed:** wall time (most of both runs' 2 h and 3 h) and the latency tail. Removing the tool-timeout sessions
  from both phases gives p50/p95 latency of 1.23/7.05 s in phase 1 and 2.38/11.00 s in phase 2, against 1.42/9.50
  and 2.78/13.68 s as recorded. The latency KS barely moves (0.1875, p = 0.000057, against 0.1867, p = 0.000046), so
  the latency drift is not caused by the long timeouts.
- The files are kept as they are and are not rerun. The long timeouts are a documented property of these two runs.

## Distinction for the next M9 steps

The four alert experiments, and any future fake-model simulator run, use the intended short fake-model timeouts.
Run them in a new PowerShell window, or clear the variables first:

```powershell
Remove-Item Env:LLM_TOOL_TIMEOUT_S, Env:TOOL_TIMEOUT_S, Env:FAULT_TIMEOUT_EXTRA_S -ErrorAction SilentlyContinue
```

From this commit on, the simulator prints a warning when one of these values is inherited from the shell, and it
records the effective values in each results file (`timeouts`). The phase 1 and 2 files predate this, so they have
no `timeouts` block, and their deadline comes from the session error text above. Alert files and phase 1/2 files
are therefore not comparable on latency or wall time. They are comparable on everything else.

## Still pending (M9 is not complete)

1. `python -m scripts.grafana_check` against the running stack.
2. The four alert scenarios, each with its `--wait-firing` check (`docs/experiments/runbook_windows.md`, M9).
3. Screenshots in `docs/screenshots/m9/`: `overview`, `tools`, `llm`, `security`, `experiments`, `alerts`.
4. Upload the four `sim_m9_<scenario>_<date>.json` files and the six PNGs; they are verified the same way.
