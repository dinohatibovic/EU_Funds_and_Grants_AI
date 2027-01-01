.PHONY: build up down logs dev test ai-test benchmark-test benchmark-syntax benchmark-run lint ingest check constraints clean

COMPOSE = docker compose -f infrastructure/docker-compose.yml

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f backend

# Local development without Docker
# Requires: pip install -r requirements.txt -c constraints.txt
dev:
	uvicorn backend.app.main:app --reload

test:
	pytest tests/backend_tests/ -v

ai-test:
	pytest tests/ai_pipeline_tests/ -v

benchmark-test:
	pytest tests/ai_pipeline_tests/test_search_benchmark_metrics.py -v

benchmark-syntax:
	bash -n tests/benchmarks/run_search_benchmark.sh

benchmark-run:
	bash tests/benchmarks/run_search_benchmark.sh

lint:
	ruff check --select E9,F63,F7,F82 .

ingest:
	python3 ai_core/rag_pipeline/ingestion/ingest_local_grants.py

check: lint test ai-test benchmark-test benchmark-syntax

# Regeneriši constraints.txt iz čistog Python 3.12 venv-a.
# Instalira requirements + test zavisnosti BEZ postojećih constraints,
# zatim zamrzne riješeni skup. google-genai ostaje na pinu iz ai_core.
constraints:
	@set -eu; \
	tmpdir=$$(mktemp -d); \
	python3.12 -m venv "$$tmpdir/venv"; \
	"$$tmpdir/venv/bin/python" -m pip install --upgrade pip; \
	"$$tmpdir/venv/bin/python" -m pip install -r ai_core/requirements.txt -r backend/requirements.txt -r tests/requirements.txt; \
	{ \
	  echo "# Fully pinned install set for Python 3.12."; \
	  echo "# Regeneriši: make constraints"; \
	  echo "# Koristi: pip install -r requirements.txt -c constraints.txt"; \
	  "$$tmpdir/venv/bin/python" -m pip freeze --exclude pip --exclude setuptools --exclude wheel; \
	} > constraints.txt; \
	rm -rf "$$tmpdir"; \
	echo "Wrote constraints.txt"

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
