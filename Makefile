.PHONY: up down logs migrate test lint format

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api db

migrate:
	docker compose exec api python -m autotrade.migrate

test:
	pytest

lint:
	ruff check .

format:
	ruff check --fix .
