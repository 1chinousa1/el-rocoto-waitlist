.PHONY: up down logs test test-pg migrate revision lint fmt install

install:
	pip install -e ".[dev,twilio]"

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f app

# Fast local run on in-memory SQLite
test:
	pytest --cov=app --cov-report=term-missing

# Same suite against the compose Postgres (run `make up` first). Uses a separate
# elrocoto_test database because the tests empty every table.
test-pg:
	-docker compose exec -T db createdb -U elrocoto elrocoto_test 2>/dev/null
	TEST_DATABASE_URL=postgresql+psycopg://elrocoto:elrocoto@localhost:5432/elrocoto_test \
		pytest --cov=app --cov-report=term-missing

migrate:
	docker compose run --rm app alembic upgrade head

# Usage: make revision m="add reservations"
revision:
	docker compose run --rm app alembic revision -m "$(m)"

lint:
	ruff check .
	ruff format --check .

fmt:
	ruff check --fix .
	ruff format .
