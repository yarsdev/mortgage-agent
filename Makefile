.PHONY: up up-ui down logs migrate run test test-integration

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

test:
	uv run pytest

test-integration:
	uv run pytest -m integration
