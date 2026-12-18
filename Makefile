.PHONY: up down test smoke break-search break-extract fix-tools logs eval eval-docker eval-case new-case dataset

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

# ---- evaluation (track B): docs/work_split.md tasks B1-B3, B8; evaluation/README.md
SPLIT ?= dev
MODEL ?= fake
SEED  ?= 42
CASES ?=
PYTHON ?= python

dataset:       ## regenerate the dev documents and cases.jsonl from the seed
	$(PYTHON) -m evaluation.build_cases --split $(SPLIT) --seed $(SEED) --regenerate

eval:          ## score the cases through the agent -> results/<run_id>.json (in-process MCP, temp data dir)
	$(PYTHON) -m evaluation.run_eval --split $(SPLIT) --model $(MODEL) --seed $(SEED) $(if $(CASES),--cases $(CASES),)

eval-docker:   ## same, inside the app container (uses the compose ollama), results copied back to ./results
	docker compose exec -T app python -m evaluation.run_eval --out /tmp/results --split $(SPLIT) --model $(MODEL) --seed $(SEED) $(if $(CASES),--cases $(CASES),)
	docker compose cp app:/tmp/results/. results/

new-case:      ## one fresh case: make new-case SCENARIO=invoice_comparison DEFECTS=quantity_mismatch SEED=777
	$(PYTHON) -m evaluation.new_case --scenario $(SCENARIO) --defects "$(DEFECTS)" --seed $(SEED)

eval-case:     ## score one case: make eval-case CASE=evaluation/dataset/unseen/U777/case.json MODEL=fake
	$(PYTHON) -m evaluation.run_case $(CASE) --model $(MODEL)
