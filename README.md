# El Rocoto Waitlist & SMS

Host-stand waitlist with SMS notifications for El Rocoto (Cerritos and Gardena).
FastAPI + Postgres + Twilio, containerized, with CI on GitHub Actions.

> Work in progress — built in steps. Full setup, deploy and architecture docs land in step 6.

## Quick start

```bash
cp .env.example .env        # optional; defaults work for local dev
docker compose up --build   # app on :8000, postgres on :5432
curl http://localhost:8000/health
```

## Local development

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev,twilio]"
make lint
make test
```

## Make targets

| Target | What it does |
| --- | --- |
| `make up` / `make down` | Start / stop app + postgres via docker compose |
| `make test` | Run pytest with coverage on in-memory SQLite (no services needed) |
| `make test-pg` | Run the same suite against the compose Postgres |
| `make migrate` | Apply Alembic migrations (compose also runs this on startup) |
| `make revision m="..."` | Create a new Alembic migration |
| `make lint` | ruff check + format check |
| `make fmt` | Auto-fix lint and formatting |
