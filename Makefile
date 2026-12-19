.PHONY: up down test smoke break-search break-extract fix-tools logs eval eval-docker eval-case new-case dataset \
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
