.PHONY: up down test lint fmt install

install:
	pip install -e ".[dev,twilio]"

up:
	docker compose up --build -d

down:
	docker compose down

test:
	pytest --cov=app --cov-report=term-missing

lint:
	ruff check .
	ruff format --check .

fmt:
	ruff check --fix .
	ruff format .
