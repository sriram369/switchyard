# Every workflow in one place. `make help` lists targets.
PY := .venv/bin/python
TEST_ENV := SWITCHYARD_TEST_REDIS_URL=redis://localhost:6379/15 \
            SWITCHYARD_TEST_DATABASE_URL=postgresql://switchyard:switchyard@localhost:5432/switchyard

.PHONY: help setup up down serve demo test test-unit test-e2e lint format typecheck check \
        bench bench-overhead bench-cache bench-chaos bench-streaming bench-quick eval-router changelog clean

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-16s %s\n", $$1, $$2}'

setup: ## Create .venv and install with dev tools and pre-commit hooks
	uv venv -q -p 3.12 .venv
	uv pip install -q -p .venv -e '.[dev]'
	.venv/bin/pre-commit install
	@test -f .env || cp .env.example .env
	@echo "ready: edit .env, then 'make serve' (real models) or 'make demo' (no keys)"

up: ## Start Redis and Postgres
	docker compose up -d --wait redis postgres

down: ## Stop Redis and Postgres
	docker compose down

serve: ## Run the gateway on :8080 with real models (needs OPENROUTER_API_KEY in .env)
	set -a; . ./.env; set +a; .venv/bin/switchyard serve --config switchyard.yaml --port 8080

demo: ## Run the gateway on :8080 against mock upstreams (no keys, no spend)
	.venv/bin/switchyard serve --config examples/mock.yaml --port 8080

test: up ## All tests, including Redis/Postgres integration and end-to-end
	$(TEST_ENV) $(PY) -m pytest --cov --cov-report=term

test-unit: ## Unit tests only (no services needed)
	$(PY) -m pytest -m "not e2e"

test-e2e: ## End-to-end tests (real processes)
	$(PY) -m pytest -m e2e

lint: ## Ruff lint and format check
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

format: ## Apply ruff formatting and safe fixes
	.venv/bin/ruff format .
	.venv/bin/ruff check --fix .

typecheck: ## mypy --strict
	.venv/bin/mypy

check: lint typecheck test ## Everything CI runs, except the benchmarks

bench: up ## Every benchmark, including shared-state rows; writes bench/results (about 8 minutes)
	REDIS_URL=redis://localhost:6379/14 \
	DATABASE_URL=postgresql://switchyard:switchyard@localhost:5432/switchyard \
	$(PY) -m bench.run_all
	$(PY) -m bench.check bench/results

bench-overhead: ## Gateway overhead vs direct
	$(PY) -m bench.run_all --only overhead

bench-cache: ## Cache hit rate and savings on a Zipf workload
	$(PY) -m bench.run_all --only cache

bench-chaos: ## Hung and killed upstream, breaker on and off
	$(PY) -m bench.run_all --only chaos

bench-streaming: ## Delay of the first piece of a streamed answer (about 40 seconds)
	$(PY) -m bench.streaming

bench-quick: ## The CI regression gate (about 2 minutes)
	$(PY) -m bench.run_all --quick --out .bench-quick
	$(PY) -m bench.check .bench-quick

eval-router: ## Router eval with real models (about $0.40 of OpenRouter credit)
	set -a; . ./.env; set +a; $(PY) -m evals.router_eval

changelog: ## Regenerate CHANGELOG.md from conventional commits
	git cliff -o CHANGELOG.md

clean: ## Remove caches and local benchmark output
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage .bench-quick
