.PHONY: redteam redteam-docs asr deepteam drift-runs triage shadow-report export-feedback security-check \
        export-failures simulate simulate-docker sim-phase2 sim-tool-errors sim-latency sim-escalations sim-injection drift \
        grafana-check dashboards judge-sample judge judge-label kappa ablation user-study-template user-study c1-baseline up down test smoke break-search break-extract fix-tools logs eval eval-docker eval-case new-case dataset \
        eval-gate leakage recall compare-models exemplars learning \
        eval-resume llm-check pull-dev-model eval-dev

up:            ## start everything
	docker compose up -d --build

down:
	docker compose down

test:          ## unit tests with the offline fake model
	LLM_MODEL=fake pytest -q

smoke:         ## Phase 0 gate: one cited Q&A through the running stack
	docker compose exec -T app python -m scripts.smoke_qa

break-search:  ## demo: make search_document fail (retries, then graceful failure)
	docker compose exec mcp python -c "import json; open('/srv/data/faults.json', 'w').write(json.dumps({'search_document': 'error'}))"

break-extract: ## demo: make extract_fields fail (the comparison workflow then reports the failure)
	docker compose exec mcp python -c "import json; open('/srv/data/faults.json', 'w').write(json.dumps({'extract_fields': 'error'}))"

fix-tools:
	docker compose exec mcp rm -f /srv/data/faults.json

logs:
	docker compose logs -f app mcp

# ---- Phase 5: submission checks and final evaluation (docs/submission/)
.PHONY: verify verify-final report report-check final-eval record-env clean-check clean-check-fake
FINAL_MODEL ?=
FINAL_PROMPT ?=
LABEL ?= laptop

verify:        ## must-haves, score caps and C1-C13 evidence (exit 1 only on a FAIL)
	$(PYTHON) -m scripts.verify_submission

verify-final:  ## freeze day: PENDING evidence fails too
	$(PYTHON) -m scripts.verify_submission --final

report:        ## regenerate docs/results.md from results/ (real-model and fake/simulated kept apart)
	$(PYTHON) -m scripts.results_report

report-check:  ## is docs/results.md up to date?
	$(PYTHON) -m scripts.results_report --check

final-eval:    ## C9 final held-out run, 5 runs per case, resumable: make final-eval FINAL_MODEL=... [FINAL_PROMPT=v3]
	$(if $(FINAL_MODEL),,$(error set FINAL_MODEL to the model chosen in the C2 comparison, e.g. FINAL_MODEL=ollama/qwen2.5:3b))
	$(PYTHON) -m scripts.final_eval --model $(FINAL_MODEL) $(if $(FINAL_PROMPT),--prompt-version $(FINAL_PROMPT),) --runs 5 --seed $(SEED)

record-env:    ## model digests, image digests and package versions behind the real-model runs
	$(PYTHON) -m scripts.record_environment --label $(LABEL)

clean-check:   ## fresh clone -> docker compose up -> smoke -> dashboards -> simulator (real models)
	scripts/clean_machine_check.sh

clean-check-fake: ## same with the fake model and no Ollama (minutes, what CI does)
	scripts/clean_machine_check.sh --fake

# ---- evaluation (track B): docs/work_split.md tasks B1-B3, B8; evaluation/README.md
SPLIT ?= dev
MODEL ?= fake
SEED  ?= 42
CASES ?=
PYTHON ?= python

dataset:       ## regenerate the documents and cases.jsonl of both splits from the seed (dev 40 + held-out 20)
	$(PYTHON) -m evaluation.build_cases --split dev --seed $(SEED) --regenerate
	$(PYTHON) -m evaluation.build_cases --split heldout --seed $(SEED) --regenerate

eval:          ## score the cases through the agent -> results/<run_id>.json (in-process MCP, temp data dir)
	$(PYTHON) -m evaluation.run_eval --split $(SPLIT) --model $(MODEL) --seed $(SEED) $(if $(CASES),--cases $(CASES),)

eval-resume:   ## continue an interrupted or stopped eval from its checkpoint: make eval-resume RUN=<run_id>
	$(PYTHON) -m evaluation.run_eval --resume $(RUN)

llm-check:     ## is the model server up and the model loadable? make llm-check MODEL=ollama/qwen2.5:1.5b
	$(PYTHON) -m evaluation.run_eval --check --model $(MODEL)

# Small model for the local development loop (fast on a laptop CPU). Final numbers use the 3B models
# on a stable machine; tests and CI keep MODEL=fake.
DEV_MODEL ?= ollama/qwen2.5:1.5b

pull-dev-model: ## download the small dev model into the compose ollama (~1 GB)
	docker compose exec ollama ollama pull $(patsubst ollama/%,%,$(DEV_MODEL))

eval-dev:      ## quick real-model check with the small model: make eval-dev [CASES=DOC_001,DOC_020]
	$(PYTHON) -m evaluation.run_eval --split $(SPLIT) --model $(DEV_MODEL) --seed $(SEED) $(if $(CASES),--cases $(CASES),)

eval-docker:   ## same, inside the app container (uses the compose ollama), results copied back to ./results
	docker compose exec -T app python -m evaluation.run_eval --out /tmp/results --split $(SPLIT) --model $(MODEL) --seed $(SEED) $(if $(CASES),--cases $(CASES),)
	docker compose cp app:/tmp/results/. results/

new-case:      ## one fresh case: make new-case SCENARIO=invoice_comparison DEFECTS=quantity_mismatch SEED=777
	$(PYTHON) -m evaluation.new_case --scenario $(SCENARIO) --defects "$(DEFECTS)" --seed $(SEED)

eval-case:     ## score one case: make eval-case CASE=evaluation/dataset/unseen/U777/case.json MODEL=fake
	$(PYTHON) -m evaluation.run_case $(CASE) --model $(MODEL)

# ---- Phase 2: evaluation and experiments (evaluation/README.md, "Phase 2")
MODELS ?= ollama/qwen2.5:3b ollama/llama3.2:3b
EMBED  ?= ngram
FROM   ?= results/baseline.json
RUNS   ?= 1

eval-gate:     ## what CI runs: leakage check + fake-model dev eval, fails if >5 points below results/baseline.json
	$(PYTHON) -m evaluation.leakage
	$(PYTHON) -m evaluation.run_eval --split dev --model fake --seed $(SEED) --quiet --out /tmp/aidoc_results --gate results/baseline.json

leakage:       ## held-out text in prompts or exemplars? (exit 1 if so)
	$(PYTHON) -m evaluation.leakage

recall:        ## C6 recall@1/3/5, BM25 vs dense vs hybrid on 30 queries: make recall [EMBED=ollama/nomic-embed-text]
	$(PYTHON) -m evaluation.recall_at_k --embed $(EMBED)

compare-models: ## C2 model A vs B on the dev set: make compare-models MODELS="ollama/qwen2.5:3b ollama/llama3.2:3b" [CASES=...]
	$(PYTHON) -m evaluation.compare_models --models "$(MODELS)" --seed $(SEED) --runs $(RUNS) $(if $(CASES),--cases $(CASES),)

exemplars:     ## C7 build the NEXT prompt version (v3, ...) from the failures in a DEV results file: make exemplars FROM=results/<dev run>.json
	$(PYTHON) -m evaluation.exemplars --from $(FROM)

AFTER ?= v2
learning:      ## C7 held-out before/after, prompt v1 vs AFTER: make learning MODEL=ollama/qwen2.5:3b AFTER=v3
	$(PYTHON) -m evaluation.learning --model $(MODEL) --after $(AFTER) --runs $(RUNS) --seed $(SEED)

# ---- Phase 3: observability, traffic, judge, ablation (docs/phase3_observability.md)
# Simulator runs on the host against the compose otel-lgtm (OTLP :4318) with an in-process MCP server and the
# fake model by default: SIMULATED infrastructure traffic, written to results/simulated/.
SIM_MODEL ?= fake
SESSIONS  ?= 300
OTLP      ?= http://localhost:4318
SIM_ENV    = OTEL_EXPORTER_OTLP_ENDPOINT=$(OTLP) OTEL_METRIC_EXPORT_INTERVAL=5000
SIM        = $(SIM_ENV) $(PYTHON) -m simulator.run --model $(SIM_MODEL) --seed $(SEED) --quiet
SIM_SLUG   = $(subst :,-,$(subst /,-,$(SIM_MODEL)))
SIM_DIR    = $(if $(filter fake,$(SIM_MODEL)),results/simulated,results)
# newest results file of a phase for this model and seed (run ids carry a timestamp; results are append-only)
sim_latest = $(lastword $(sort $(wildcard $(SIM_DIR)/sim_normal_phase$(1)_$(SIM_SLUG)_seed$(SEED)*.json)))
REF ?= $(call sim_latest,1)
CUR ?= $(call sim_latest,2)
STAMP := $(shell $(PYTHON) -c "import datetime as d; print(d.datetime.now(d.timezone.utc).strftime('%Y%m%dT%H%M%SZ'))")

simulate:      ## C10 must-have: 300 sessions, 15% faults, 20% shadow (prompt v2), phase 1 mix -> Grafana
	$(SIM) --sessions $(SESSIONS) --fault-rate 0.15 --concurrency 4 --phase 1

simulate-docker: ## same, inside compose; tools run in the simulator container (docs/submission/deployment_evidence.md, section 6)
	docker compose --profile sim run --rm --entrypoint python simulator -m simulator.run --seed 42 --quiet --sessions $(SESSIONS) --fault-rate 0.15 --concurrency 4 --out /srv/data/simulated

sim-phase2:    ## drifted mix (more comparisons, longer documents) + PSI/KS drift vs phase 1
	$(SIM) --sessions $(SESSIONS) --fault-rate 0.15 --concurrency 4 --phase 2 \
	  --reference $(REF)

sim-tool-errors: ## fires "Tool error rate high"
	$(SIM) --scenario tool-errors --sessions 120 --concurrency 4

sim-latency:   ## fires "p95 task latency high" (every model call delayed 12 s)
	$(SIM) --scenario latency --sessions 40 --concurrency 20

sim-escalations: ## fires "Escalation spike" (run after some normal traffic, so a baseline exists)
	$(SIM) --scenario escalation-spike --sessions 500 --concurrency 2

sim-injection: ## fires "Prompt injection attempts"
	$(SIM) --scenario injection --sessions 30

drift:         ## drift report between the newest phase 1 and phase 2 runs (or REF=... CUR=...)
	$(PYTHON) -m simulator.drift --reference $(REF) --current $(CUR) --out $(SIM_DIR)/drift_$(SIM_SLUG)_$(STAMP).json

grafana-check: ## every dashboard panel has data? alert states (WAIT="aidoc-tool-error-rate" to wait for firing)
	$(PYTHON) -m scripts.grafana_check $(if $(WAIT),--wait-firing $(WAIT),)

export-failures: ## C10 failing traces -> evaluation/dataset/candidates/ (MINUTES=120, SIM_FILE=results/simulated/...json)
	$(PYTHON) -m scripts.export_failures --from-tempo --minutes $(or $(MINUTES),120) $(if $(SIM_FILE),--from-sim $(SIM_FILE),)

triage:        ## C11 failed cases of one eval run -> docs/rca/evidence/<run>_triage.md: make triage RUN=results/<run>.json
	$(PYTHON) -m scripts.triage_failures $(RUN) --out docs/rca/evidence/$(basename $(notdir $(RUN)))_triage.md

dashboards:    ## regenerate monitoring/grafana/dashboards/*.json from monitoring/build_dashboards.py
	$(PYTHON) -m monitoring.build_dashboards

JUDGE_MODEL ?= fake
JUDGE_TAG   ?= $(subst :,-,$(subst /,-,$(MODEL)))_seed$(SEED)

judge-sample:  ## C9: 60 QA outputs from DEV docs + blind label sheets: make judge-sample MODEL=ollama/qwen2.5:3b
	$(PYTHON) -m evaluation.llm_judge sample --model $(MODEL) --seed $(SEED)

judge:         ## grade them: make judge MODEL=... JUDGE_MODEL=ollama/qwen2.5:3b
	$(PYTHON) -m evaluation.llm_judge judge --samples evaluation/judge/samples_$(JUDGE_TAG).jsonl --judge-model $(JUDGE_MODEL)

judge-label:   ## one student labels their blind sheet in the terminal (resumable): make judge-label MODEL=... WHO=A
	$(PYTHON) -m evaluation.llm_judge label --sheet evaluation/judge/labels/$(JUDGE_TAG)_$(or $(WHO),A).csv

kappa:         ## judge vs both students' labels (target kappa >= 0.6)
	$(PYTHON) -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_$(JUDGE_TAG).json \
	  --labels evaluation/judge/labels/$(JUDGE_TAG)_A.csv evaluation/judge/labels/$(JUDGE_TAG)_B.csv

ablation:      ## C8 single vs multi-agent on the dev cases: make ablation [MODEL=ollama/qwen2.5:3b RUNS=3]
	$(PYTHON) -m evaluation.ablation --model $(MODEL) --runs $(RUNS) --seed $(SEED) --quiet

# ---- Phase 4: security, drift, shadow, feedback (docs/phase4_security.md, docs/phase4_runbook_windows.md)
GUARDS ?= on
DT_JUDGE ?= llama3.2:3b
STAMP := $(shell date +%Y%m%dT%H%M%S)

redteam-docs:  ## C12 write the poisoned red-team documents for the live demo -> security/redteam_docs/
	$(PYTHON) -m security.attacks --out security/redteam_docs

redteam:       ## C12 one red-team arm: make redteam MODEL=ollama/llama3.2:3b GUARDS=off|on [RESUME=<run_id>]
	$(PYTHON) -m security.redteam --model $(MODEL) --guards $(GUARDS) $(if $(RESUME),--resume $(RESUME),)

asr:           ## C12 ASR before/after from two runs: make asr BEFORE=<guards-off.json> AFTER=<guards-on.json>
	$(PYTHON) -m security.asr $(BEFORE) $(AFTER)

security-check: ## what CI runs: both arms on the fake model + ASR gate (files in /tmp/aidoc_redteam)
	$(PYTHON) -m security.redteam --model fake --guards off --out /tmp/aidoc_redteam --run-id off_$(STAMP)
	$(PYTHON) -m security.redteam --model fake --guards on --out /tmp/aidoc_redteam --run-id on_$(STAMP)
	$(PYTHON) -m security.asr /tmp/aidoc_redteam/off_$(STAMP).json /tmp/aidoc_redteam/on_$(STAMP).json --out /tmp/aidoc_redteam/asr_$(STAMP).json --gate

deepteam:      ## C12 DeepTeam scan, local Ollama judge (pip install -r requirements-redteam.txt): make deepteam MODEL=ollama/llama3.2:3b GUARDS=off|on
	$(PYTHON) -m security.deepteam_run --target $(MODEL) --judge $(DT_JUDGE) --guards $(GUARDS)

drift-runs:    ## C10 PSI/KS between two eval runs: make drift-runs REF=results/<a>.json CUR=results/<b>.json
	$(PYTHON) -m evaluation.drift_runs $(REF) $(CUR)

shadow-report: ## C10/C11 shadow decision (McNemar) from simulator results: make shadow-report SIM_FILES="results/sim_...json"
	$(PYTHON) -m evaluation.shadow_report $(SIM_FILES)

export-feedback: ## thumbs-down feedback -> evaluation/dataset/candidates/ (human review before promotion)
	$(PYTHON) -m scripts.export_feedback
c1-baseline:   ## C1: score the manual timing sheet evaluation/user_study/c1_baseline.csv -> results/c1_baseline_<stamp>.json
	python -m evaluation.c1_baseline

user-study-template: ## C3: empty facilitator sheets evaluation/user_study/{sessions,sus}.csv (never overwrites)
	$(PYTHON) -m evaluation.user_study template

user-study:    ## C3 (+ C1 baseline): validate and score the filled sheets: make user-study MODEL=ollama/llama3.2:3b
	$(PYTHON) -m evaluation.user_study report --model $(MODEL)
