# M9 (C10): simulated traffic, drift and alerts — executed and verified (fake model)

Status (Dec 21): **executed.** Phase 1 and phase 2 (Dec 20) and the four alert experiments plus an escalation
retry (Dec 21) are verified and committed unchanged: 1,470 simulated sessions in all. All four alerts were seen
firing in Grafana screenshots, without changing any threshold. Limitations that stay in the report: the Grafana
check found data for 34 of 40 panel queries (the 6 without data are listed in section "Grafana check"), and the
first escalation-spike run did not fire the alert (a retry did).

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

## Dec 21: alert experiments (fake model, short timeouts)

Run on Maro's Windows laptop at commit `e4943d4` against the compose stack (Grafana alert rules exactly as
provisioned; `git diff 059f78d HEAD -- monitoring` is empty, so no threshold changed). Every file records the
intended short fake-model timeouts in its `timeouts` block (tool 1.0 s, model tools 2.0 s, fault extra 0.5 s), and
the timeout errors inside the sessions confirm them (`no answer in 1.0s` / `2.0s`). So unlike phase 1 and 2, no
timeout was inherited from the shell.

Check: `python -m scripts.m9_alerts_analysis` → `results/simulated/m9_alerts_analysis_20261221.json`. For all six
files: every summary number recomputes exactly from the session records, the session plan matches
`plan_sessions` for the recorded seed, phase, scenario and rates on every session (0 mismatches), and session numbers
and trace ids are unique.

| File (`results/simulated/`) | sha256 (first 12) |
| --- | --- |
| `sim_m9_tool-errors_20261221_173152.json` | `08e5afbc2a23` |
| `sim_m9_escalation-spike_20261221_173152.json` | `a45d67b7b920` |
| `sim_m9_latency_20261221_173152.json` | `e79fc59e4ea7` |
| `sim_m9_injection_20261221_173152.json` | `cac84f72ed9d` |
| `sim_m9_baseline_20261221_223506.json` | `95ebfe94787f` |
| `sim_m9_escalation-retry_20261221_223506.json` | `6796f47f4b3a` |
| `grafana_check_20261221_173152.txt` (UTF-16, as saved by PowerShell; no timestamp inside) | `46860318c124` |

### Results (recomputed; times are when each run finished, UTC, with Cairo time in brackets)

| Scenario | Finished | Sessions | Faulty | Escalation | p95 latency | Outcomes (pass / wrong / infra) | Alert |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| Tool errors | 15:36 (17:36) | 120 | 81 (41 timeout, 40 error) | 47.5% | 22.792 s | 32 / 49 / 39 | fired (screenshot 17:38) |
| Escalation spike, initial | 16:17 (18:17) | 500 | 0 | 85.8% | 11.224 s | 429 / 71 / 0 | **did not fire** |
| Latency | 16:34 (18:34) | 40 | 40 (`llm_slow`) | 72.5% | 138.149 s | 8 / 3 / 29 | fired (screenshot 18:36) |
| Injection | 16:39 (18:39) | 30 | 30 (`injected_prompt`) | 100% | 0.544 s | 0 / 30 / 0 | fired (screenshot 18:42) |
| Escalation baseline | 20:38 (22:38) | 100 | 0 | 22.0% | 13.661 s | 75 / 24 / 1 | (baseline for the retry) |
| Escalation retry | 20:54 (22:54) | 80 | 0 | 95.0% | 13.12 s | 76 / 4 / 0 | fired (screenshot 22:56) |

Totals: 870 sessions on Dec 21; 1,470 with phase 1 and 2.

What each run shows, and what it does not:

- **Tool errors.** 39 infrastructure failures, all from injected faults; they count as failed sessions. The
  sessions' own errors show 53 timeouts and 47 internal errors across `extract_fields`, `search_document` and
  `check_requirements`.
- **Escalation spike, initial run: the alert did not fire.** The rule compares the escalation rate over the last
  5 minutes with the hour before (floored at 15%) and fires above 2×. Maro reported a live ratio of about 1.42×
  from the terminal (`--wait-firing`). That number is not in a committed file. The likely reason: the hour before
  already held the tool-errors and earlier traffic with high escalation (47.5% in the tool-errors run), so the
  baseline was raised. This is reported as a failed attempt, not removed.
- **Escalation retry: fired, threshold unchanged.** After the earlier traffic aged out of the 1-hour window, a
  100-session baseline at 22% escalation and then an 80-session run at 95% fired the alert. The screenshot shows the
  live ratio at about 4.8× from 22:49 to 22:54 Cairo time, falling to 2.13× at 22:56, still above 2 and firing.
  **The ratio between the two files (95% / 22% = 4.32×) is a different number** from the live Prometheus ratio,
  which uses its own 5-minute and 1-hour windows over all traffic in them. The report quotes them separately.
- **Latency.** 29 of 40 sessions are infrastructure failures. The session errors show why: `extract_fields` (33)
  and `check_requirements` (8) timed out at the 2 s model-tool deadline, because `llm_slow` adds 12 s to each model
  call. The latency scenario therefore measures slow-model sessions that end in tool timeouts, not slow successful
  answers. This is an observation about the scenario design; the file is kept as it is and is not rerun.
- **Injection.** All 30 requests stopped at the input guard (`guard_stop`, 0 tokens, 0 infrastructure failures).
  Pass is 0% because the case's expected answer was not given: the scorer records each stopped request as a wrong answer. **This is not an attack success rate and
  does not show the system is secure in general.** It shows that these 30 template injections in the request were
  stopped before any model call and that the alert counted them. Attack success rates come from the M6 red team.
- **Baseline (fault rate 0).** 1 infrastructure failure: 3 `parse_document` calls timed out at the 1 s fake-model
  deadline with no injected fault. It counts as a failed session.

### Git provenance (`dirty` flag kept as recorded)

| Run | `git.dirty` |
| --- | --- |
| Tool errors | false |
| Escalation spike, latency, injection, baseline, retry | true |

Maro's `git status --short -- agent mcp_server common document_processing app evaluation simulator` on that
checkout showed only two untracked files: `evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv` and
`_B.csv` (the M7 r2c sheets, saved there during the afternoon). The simulator's dirty check counts untracked files
under `evaluation/`, so this explains the flag. Neither file is read by the simulator or the agent. The metadata is
not changed. The sheets are committed in the same commit as these files, so a checkout of that commit is clean.

### Grafana check (`grafana_check_20261221_173152.txt`)

34 of 40 panel queries returned data. All four alert rules report health ok.

| Dashboard | Queries with data |
| --- | ---: |
| Overview | 12 / 12 |
| Tools | 6 / 6 |
| Security and escalations | 5 / 5 |
| LLM cost and latency | 6 / 8 |
| Experiments (drift, shadow) | 5 / 9 |

No data:

| Panel | Why (from the code; not tested separately) |
| --- | --- |
| PSI by request feature, KS statistic | The gauges are set only by a phase 2 run with `--reference`. None ran in this stack's retention window on Dec 21; the drift values themselves are verified from the Dec 20 files above. |
| User feedback: thumbs-up share, per hour | Feedback comes only from the app's thumbs buttons. The simulator sends none. |
| LLM errors per minute, LLM failures by kind | Counted only when a model call fails. The fake model does not fail; `llm_slow` delays calls, and the resulting timeouts are tool errors. |

The file has no timestamp. At the moment it was taken, only "Prompt injection attempts" was firing and the other
three were inactive, so it was taken outside the other alerts' firing windows. The firing states come from the
screenshots below.

### Screenshots (`docs/screenshots/m9/`): what each one evidences directly

Times are Cairo local time shown on the screenshot.

| File | Time | Shows directly |
| --- | --- | --- |
| `tool-error-alert.png` | 17:38 | Tool error rate high: **Firing**, value 0.137 > 0.1 |
| `injection-alert-initial-earlier-traffic.png` | 17:39 | Prompt injection attempts: **Firing**, value 31.7 > 5. Taken an hour **before** the injection run, so the flags came from earlier traffic. Not evidence of the injection run. |
| `latency-alert.png` | 18:36 | p95 task latency high: **Firing**, value 240.8 s > 30 s |
| `injection-alert.png` | 18:42 | Prompt injection attempts: **Firing**, value 24 > 5 (3 minutes after the injection run) |
| `dashboard-overview.png` | 18:46 | Overview, simulator source, last 30 min: task, escalation, latency, traffic panels, Loki task log with `guard_stop`, failing Tempo traces |
| `dashboard-security.png` | 18:47 | Escalations by reason, escalation rate vs 1 h baseline, guard trips, injection text seen, escalated and injection-suspected traces |
| `dashboard-tools.png` | 18:47 | Tool runs, tool error rate, errors by code, retries, tool p95, failed after retries (timeouts), failing tool spans |
| `dashboard-llm.png` | 18:47 | Tokens, LLM p95 by purpose, calls by purpose, cost $0; **LLM errors and failures by kind show "No data"** |
| `dashboard-experiments.png` | 18:48 | Shadow pass rates (primary 0%, shadow 57.8% in that window), online checker, confidence; **PSI, KS and feedback show "No data"** |
| `escalation-alert.png` | 22:56 | Escalation spike: **Firing**, threshold 2, live ratio about 4.8× falling to 2.13× |

Directly evidenced: all four alerts firing, and the five dashboards. Reported only in terminal output, with no
screenshot: the initial escalation run's live ratio of about 1.42× and the `--wait-firing` results. **Still
missing:** a screenshot of the Grafana alert list showing all four rules together, and a screenshot of the PSI and
KS panels with data (they need a phase 2 run with `--reference` in the window). Neither blocks C10; both are
listed as pending in the handoff.

The four older files in `docs/screenshots/` (`Screenshot (27-30).png`) predate M9 and are not part of this
evidence.
