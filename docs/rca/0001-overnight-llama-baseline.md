# RCA 0001: Overnight Llama 3.2 3B dev run ended at 17.5% with timeouts and refused connections

| | |
| --- | --- |
| Seen in | Overnight 40-case dev run `models_dev_ollama-llama3.2-3b`, `ollama/llama3.2:3b`, team laptop (CPU only), Dec 18-19 2026, commit `8e2aa6d` (before PR #19). Results file `results/models_dev_ollama-llama3.2-3b.json` (committed Dec 19, unchanged) |
| Severity | Failed cases: the run is the recorded baseline for that configuration |
| Status | **Root cause not established.** Contributing design causes fixed in PR #19. Overnight file: 29 of 33 failures were infrastructure (26 timeouts, 2 resets, 1 runner crash; no refused connection). `2c6bccd` run: 2 infrastructure failures. H1 strengthened, untested |

## Symptom
The full Llama 3.2 3B dev evaluation passed 7 of 40 cases (17.5%). The failures were not only wrong answers:
the run produced model-call timeouts and, later, refused connections to the Ollama server.

## Evidence
- What we have: the pass rate (17.5%) and the observation that the run ended with timeouts and refused
  connections (team report, recorded in `evaluation/README.md` and the plan's Dec 19 decision).
- What we did not have when this was written: the per-case results file of that run (committed since; see
  "Update, Dec 19: the overnight results file" below), the Ollama server log, and memory
  or CPU counters from the night. The code of that run did not classify failures, so we cannot say how many of
  the 33 failures were infrastructure and how many were wrong answers.
- Supporting evidence that the model itself can do the task: the Llama 3.2 3B **smoke test** on PR #20 code
  passed 4 of 4 dev cases (DOC_001, DOC_016, DOC_020, DOC_025), with p50 latency 100.9 s and p95 203.7 s per case.
  It is 4 cases, not a benchmark, but it shows the 17.5% is not simply the model's ceiling.

## Timeline (as far as it is known)
1. Run starts; cases are served slowly (CPU inference, tens of seconds per model call).
2. Model calls begin to exceed the client timeout.
3. Later calls get "connection refused": the Ollama server is not accepting connections.
4. The run finishes with every failed call counted as a failed case (correctly), at 17.5%.

## Five whys
1. Why did 33 cases fail? Some answers were wrong, and an unknown number of cases failed because the model
   server timed out or refused the connection.
2. Why did the server time out and then refuse connections? **Not known.** A refused connection means the
   server process was down, restarting or not listening, which a longer timeout cannot fix.
3. Why can we not tell? Because the eval code at that commit (a) recorded neither the failure kind nor where it
   happened, (b) had no readiness check, so it kept firing cases at a server that was down, (c) saved results only
   at the end, so no partial evidence survived, and (d) had no bound on generation length or context size, so one
   runaway generation could hold the single-request server for minutes.
4. Why did the design allow that? The harness was built and tested with the fake model and with short real-model
   runs; a 40-case CPU run overnight was its first long run.
5. Why was that not caught earlier? No test exercised a server that dies in the middle of a run.

## Root cause
Not established. The contributing causes in the harness (unbounded calls, no readiness check or recovery, no
checkpoint, no failure classification) are established and fixed; the trigger of the server outage is not.

Ranked hypotheses and the test that confirms or rejects each:

| # | Hypothesis | Would explain | Test (with PR #19 instrumentation) |
| --- | --- | --- | --- |
| H1 | Memory pressure: the 3B model plus a large context on a laptop with Docker's memory limit; the Ollama runner is killed or swaps, then restarts | timeouts first (swapping), refused connections after (process restart) | Log memory during the run: `docker stats ollama` and `Get-Counter '\Memory\Available MBytes'` every 30 s; `docker compose logs ollama` for OOM or runner restarts. Confirmed if refused connections line up with a restart or near-zero free memory |
| H2 | A runaway generation (repetition loop, no `max_tokens`) holds the single request slot past the timeout, then the next requests queue and time out | timeouts; not refused connections on its own | `llm.call` spans: `llm.truncated=true` (the model hit max_tokens) and `llm.prompt_trimmed` before each timeout; RCA 0003 showed repetition loops do happen on small models |
| H3 | Context overflow: long prompts beyond Ollama's default context were silently cut, slower and wrong | wrong answers and slow calls | `fit_context` now trims and records it on the span; count trimmed calls per case |
| H4 | Host sleep / Docker Desktop pause during the night | refused connections after a gap | Gaps in the case timestamps in the checkpoint file |

## Fix (PR #19, merged Dec 19; code only, no prompt change)
- Every call bounded: `LLM_MAX_TOKENS` (1024, 256 for short answers), fixed `LLM_NUM_CTX` 8192 with
  middle-trimming, Ollama limited to one request and one model at a time with context 8192 (`docker-compose.yml`).
- Transient failures retried after a readiness check; `make llm-check` preflight; the run waits for recovery and
  stops resumably after 3 infrastructure failures in a row (exit 3).
- Checkpoint after every case, `--resume`.
- Every case classified: `pass`, `wrong_answer`, `infra_failure` (with kind and node), `agent_error`;
  `infra_failures_by_kind` in the summary. **Infrastructure failures still count as failed cases** in every
  headline metric, so the 17.5% stands; `pass_rate_when_infra_ok` is a diagnostic for this RCA only.
- Rejected option: raising the timeout again (it cannot fix refused connections, and it hides a dying server).

## Verification
- Done: 21 tests in `tests/test_eval_hardening.py` (classification with real LiteLLM exception classes, bounds
  sent to Ollama, retry after recovery, give-up without recovery, checkpoint and resume, infra failures kept in
  the headline score). Llama 3.2 3B smoke test on PR #20 code: 4/4, 0 infrastructure failures (4 cases only).
- Pending: the 40-case Llama 3.2 3B run on the current code (running on the team laptop now). When it finishes:
  1. read `outcomes` and `infra_failures_by_kind` from its results file;
  2. if infrastructure failures remain, check H1-H4 with the tests above;
  3. if a per-case file of the overnight run is still on the laptop, compare the two with
     `python -m evaluation.drift_runs <overnight.json> <new.json> --allow-different-cases` (outcome PSI, latency KS,
     cases that changed outcome).
  Commands: `docs/phase4_runbook_windows.md`, section RCA.

## Update, Dec 19: the full run on the hardened code
Results file `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (committed): the same model on the team
laptop, at commit `2c6bccd` (PR #19 and PR #20), finished all 40 dev cases in 10,381 s with **70% pass (28/40):
10 wrong answers, 2 infrastructure failures, 0 agent errors**; latency p50 139.6 s, p95 646.4 s. Analysis:
`docs/experiments/llama_before_after.md`; the 12 failures: [RCA 0006](0006-llama-dev-failures-2c6bccd.md).

The two infrastructure failures, from the file:
- DOC_011: `timeout` in the `plan` model call, 300 s twice (the call and its one retry), case latency 613 s.
- DOC_031: `server_error` in `extract_fields`: Ollama's `Post ".../tokenize": http: server closed idle
  connection`, i.e. the Ollama server lost the connection to its own model runner. Case latency 1,747 s. Later
  calls in the case and the following cases succeeded, so the server recovered.

What this changes here:
- The run no longer collapses: 2 infrastructure failures in 40 cases instead of 29 (see the next update). That is consistent with the PR #19 bounds (generation cap,
  fixed context, one request and one model at a time) removing the conditions in which the server failed.
- **H4 (host sleep) is rejected for gaps between cases in this run:** the case latencies add up to the wall time
  (10,379 s vs 10,381 s). A pause inside a case is not excluded, and the overnight run is not covered.
- **H1 (memory pressure) is still the leading hypothesis and still untested:** a runner that restarts would
  explain both a stalled call (DOC_011) and a closed runner connection (DOC_031), but no memory log or Ollama log
  was taken. H2 (a long generation holding the slot) also fits DOC_011.
- The root cause of the overnight failures stays **not established**, and the code also changed what the agent
  does (PR #20), so the two runs do not isolate the harness. The 17.5% stays the recorded baseline for the old
  configuration.

## Update, Dec 19: the overnight results file
The per-case file of the overnight run is now committed (`results/models_dev_ollama-llama3.2-3b.json`, run
started 02:36 UTC, wall time 21,633 s ≈ 6 h). It corrects and sharpens the evidence above:

- **Failure breakdown (retro-classified from the recorded error text with today's scorer patterns,
  `scripts/before_after_cases.py`):** of 33 failures, 29 were infrastructure: 26 timeouts (20 cases crashed on a
  model call that hit the 300 s limit, 6 extractions failed with `extract_fields: timeout`), 2 connection resets
  and 1 model-runner crash. 4 were wrong answers (DOC_003, 005, 013, 040).
- **No "connection refused" in the file.** The two connection errors (DOC_015, DOC_018) are `[WinError 10054] An
  existing connection was forcibly closed by the remote host`: a reset by the server side, not a refusal. DOC_030
  failed with `an error was encountered while running the model: unexpected EOF`, i.e. the Ollama model runner
  process ended in the middle of a request. The symptom line of this RCA should read "timeouts, connection resets
  and a runner crash"; "refused connections" came from the team's description of the night and is not in the
  file.
- **Timeline, in case order** (the file has no timestamps; crashed rows have no latency):
  1. Cases 1-6 complete, already slow (DOC_006 took 1,175 s, DOC_002 743 s).
  2. From case 7 (DOC_007) to the end, almost every case that needed several model calls failed: comparisons and
     requirement checks crashed at the 300 s limit, extractions failed after 1,100-1,370 s of tool timeouts. The
     only cases that finished were Q&A with the one-call template plan (DOC_013, 027, 028, 040), each at about
     380-440 s against ~100 s in the new run, and DOC_029 (a scanned PDF, no model call).
  3. Two connection resets (cases 15 and 18) and one runner crash (case 30) in the middle of that period.
  So the server did not die once: it stayed very slow for about five hours, with the runner failing at least
  once.

What this does to the hypotheses:

| # | Hypothesis | Status after the file |
| --- | --- | --- |
| H1 | Memory pressure: the runner swaps, is killed and restarts | **Strengthened, not confirmed.** A runner that ends mid-request ("unexpected EOF") and server-side resets fit a killed or restarting runner; a long period of extreme slowness fits swapping. No memory counter or Ollama log exists for that night, so it stays a hypothesis |
| H2 | Runaway generations (no `max_tokens`) hold the single slot | **Plausible contributor.** Explains 300 s timeouts while the server is up; does not explain the runner crash on its own. The file does not record output lengths |
| H3 | Context overflow cut prompts silently | **No evidence either way** in the file |
| H4 | Host sleep or Docker pause | **Cannot be tested on this run** (no timestamps); rejected for gaps between cases in the `2c6bccd` run |

Case-level comparison with the `2c6bccd` run (`docs/experiments/llama_before_after.md`): 21 of the 29 old
infrastructure failures pass now, 6 became wrong answers, 2 are still infrastructure failures (DOC_011 and
DOC_031, failing in both runs); no case went from pass to fail; exact McNemar p ≈ 9.5 × 10⁻⁷. That shows the
old 17.5% was mostly a harness and hardware result, not the model's answers. It still does not establish the
trigger: the root cause stays **not established**, with H1 as the leading, untested hypothesis.

## Open
- Confirm or reject H1: on the next long run, take the memory log and `docker compose logs ollama`
  (`docs/phase4_runbook_windows.md` section 3). Until then the write-up says "not established", and memory
  pressure is only a hypothesis.
