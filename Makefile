.PHONY: up down test break-search fix-tools logs

up:            ## start everything
	docker compose up -d --build

down:
	docker compose down

test:          ## unit tests with the offline fake model
	LLM_MODEL=fake pytest -q

break-search:  ## demo: make search_document fail (retries, then graceful failure)
	docker compose exec mcp python -c "import json; open('/srv/data/faults.json', 'w').write(json.dumps({'search_document': 'error'}))"

fix-tools:
	docker compose exec mcp rm -f /srv/data/faults.json

logs:
	docker compose logs -f app mcp
