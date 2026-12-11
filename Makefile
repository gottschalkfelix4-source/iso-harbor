.PHONY: install dev test lint check docker up down

install:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

dev:
	.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8080

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check app tests

check: lint test

docker:
	docker compose build

up:
	docker compose up -d

down:
	docker compose down
