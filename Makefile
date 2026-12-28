.PHONY: up up-ui down logs migrate run worker test test-integration lint

up:
	docker compose up -d

up-ui:
	docker compose --profile ui up -d

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	uv run alembic upgrade head

run:
	uv run uvicorn app.main:app --reload

worker:
	uv run python -m app.workers.temporal_worker

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

lint:
	uv run ruff check .
