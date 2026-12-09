# make help    lists the targets. Every target runs inside the repo's .venv via uv.
# Settings in .env (copy .env.example) are passed to every target.
-include .env
export

SEED ?= 42
OUT ?= data/out
DATA_DIR ?= data/out
SAMPLE := examples/sample_reviews
SAMPLE_DATA_DIR ?= $(SAMPLE)/data/out

.PHONY: help setup check format data eval demo sample-data sample-eval sample-demo clean app-db app-user infra-up infra-down warehouse-db api ui app ui-check

help:
	@echo "make setup         create .venv and install everything (uv)"
	@echo "make check         format check, lint, types, tests (run before you push)"
	@echo "make format        apply ruff formatting and safe lint fixes"
	@echo "make data SEED=42 OUT=data/out   run data/generate.py (key goes to OUT/_key/)"
	@echo "make eval DATA_DIR=data/out      unattended run -> research/results.json + scorecard.md"
	@echo "make demo DATA_DIR=data/out      run usecase/usecase.yaml as a dry run"
	@echo "make sample-data | sample-eval | sample-demo   the same for the worked sample"
	@echo "Web app (needs APP_DATABASE_URL; see service/README.md):"
	@echo "make app-db                      create or update the app's tables"
	@echo "make app-user EMAIL=a@b.com ROLE=admin   add a user (asks for a password)"
	@echo "make warehouse-db                 create the warehouse database (asks for sudo once) and its tables"
	@echo "make infra-up | infra-down       start / stop Neo4j (Docker)"
	@echo "make api | make ui               service on :8000, front end on :5173 (development)"
	@echo "make app                         build the front end and serve everything on :8000"
	@echo "make ui-check                    type-check and build the front end"

setup:
	uv sync --all-extras

# Tests never call a real model: MODEL_PROVIDER is cleared for pytest.
check:
	uv run ruff format --check .
	uv run ruff check .
	uv run mypy
	MODEL_PROVIDER= uv run pytest

format:
	uv run ruff format .
	uv run ruff check --fix .

data:
	uv run python data/generate.py --seed $(SEED) --out $(OUT)

eval:
	uv run python -m research.eval --data-dir $(DATA_DIR)

demo:
	uv run python -m usecase.run usecase/usecase.yaml --dry-run --data-dir $(DATA_DIR)

sample-data:
	uv run python $(SAMPLE)/data/generate.py --seed $(SEED) --out $(SAMPLE_DATA_DIR)

sample-eval:
	uv run python -m examples.sample_reviews.research.eval --data-dir $(SAMPLE_DATA_DIR)

sample-demo:
	uv run python -m usecase.run $(SAMPLE)/usecase.yaml --dry-run --data-dir $(SAMPLE_DATA_DIR)

# The web app. The pipeline targets above never need a database.
APP_PORT ?= 8000
ROLE ?= analyst
UV_APP := uv run --all-extras

app-db:
	$(UV_APP) python -m service.manage migrate

app-user: app-db
	@test -n "$(EMAIL)" || (echo "usage: make app-user EMAIL=a@b.com [NAME='A B'] [ROLE=admin]"; exit 1)
	$(UV_APP) python -m service.manage create-user --email "$(EMAIL)" --name "$(NAME)" --role $(ROLE)

# The warehouse is a second database on the same PostgreSQL; Neo4j runs in Docker.
infra-up:
	bash service/setup_neo4j.sh

infra-down:
	docker stop shelfguard-neo4j

warehouse-db:
	bash service/setup_warehouse.sh
	$(UV_APP) python -m service.manage warehouse-init

api: app-db
	$(UV_APP) uvicorn service.main:create_app --factory --host 127.0.0.1 --port $(APP_PORT)

ui:
	cd frontend && npm install --no-audit --no-fund && npm run dev

ui-check:
	cd frontend && npm ci --no-audit --no-fund && npm run build

app: ui-check api

clean:
	rm -rf runs outbox $(SAMPLE)/outbox .mypy_cache .ruff_cache .pytest_cache
