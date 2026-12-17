.PHONY: up down test smoke break-search break-extract fix-tools logs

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
