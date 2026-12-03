# El Rocoto Waitlist & SMS

Host-stand waitlist and online reservations, with SMS, for **El Rocoto**, a family Peruvian
restaurant with two locations (Cerritos and Gardena). Staff add walk-ins on a tablet; guests get a
text when they join, when their table is ready, or if their spot is released, and can cancel from a
link in the text. Guests can also book a table online, confirmed by a texted 6-digit code.

FastAPI · SQLAlchemy 2 · Alembic · Postgres · Twilio · Docker · GitHub Actions · Fly.io

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)

---

## Contents

- [Quick start](#quick-start)
- [Using it](#using-it)
- [Online reservations](#online-reservations)
- [Configuration](#configuration)
- [Development](#development)
- [Testing](#testing)
- [Architecture](#architecture)
- [CI/CD](#cicd)
- [Deploy to Fly.io](#deploy-to-flyio)
- [Deploy to Render (alternative)](#deploy-to-render-alternative)
- [Operations](#operations)

---

## Quick start

Requirements: Docker Desktop (or Docker Engine + Compose v2).

```bash
git clone <this repo> el-rocoto-waitlist
cd el-rocoto-waitlist
docker compose up --build
```

- Host dashboard: <http://localhost:8000/host>
- Health check: <http://localhost:8000/health>
- API docs (OpenAPI): <http://localhost:8000/docs>
- Postgres: `localhost:5432` (user/password/db `elrocoto`)

Migrations run automatically when the app container starts. With no Twilio credentials the app
uses `FakeSender`, which prints every SMS to the app logs instead of sending it:

```bash
docker compose logs -f app | grep FakeSender
```

Port 8000 already taken? `APP_PORT=8001 PUBLIC_BASE_URL=http://localhost:8001 docker compose up`.

## Using it

**Host stand (`/host`)**: pick the location in the header (each tablet remembers its choice, or
open `/host?location=gardena`). Add a walk-in with name, mobile number, party size and quoted wait.
The list shows who's waiting, oldest first, with minutes waited vs. quoted (red when over). Tap
**Seat** to text "table ready", or **No-show** (asks first) to release the spot.

The page is built for a tablet on unreliable Wi-Fi: it refreshes every 10 s, shows a red banner and
keeps the last good list when the server is unreachable, locks buttons while a request is in flight
(no double adds), and keeps a half-typed walk-in if the add fails.

**If the internet or the server goes down**, the tablet still shows the last list it saw, with each
guest's phone number as a big tap-to-call button, so staff can call people the old-fashioned way.
Seat and No-show are dimmed until the connection is back. This survives a reload or a tablet
restart: the list is saved on the tablet after every update (kept for 12 hours), and a service
worker ([`app/static/host-sw.js`](app/static/host-sw.js)) lets `/host` open with no connection.
Browsers only allow service workers over HTTPS or on localhost, so on a plain `http://192.168…`
test address the saved list works but a full reload during an outage doesn't.

**Staff PIN.** `/host` asks for the PIN once, then the tablet stays signed in for 30 days (signed,
HttpOnly cookie). **Lock** in the header signs the tablet out and erases its saved offline list.
Changing `STAFF_PIN` signs every tablet out. Ten wrong PINs from one address pause sign-in for 15
minutes. Every staff API route needs the sign-in; guest pages and online booking never do.

**Guests**: the join text includes a cancel link, `PUBLIC_BASE_URL/c/<token>`.

| Page | What it does |
| --- | --- |
| `GET /c/{token}` | "Are you sure?" page. Opening it changes nothing (phones prefetch links). |
| `POST /c/{token}` | Cancels the spot and shows a goodbye page. |
| `GET /c/{token}/keep` | "You're still on the list" with their current place in line. |

Unknown tokens get a friendly 404 page; spots that were already seated or released get a
"no longer active" page. Entries are looked up by token only, never by id.

### SMS messages

| Event | Text |
| --- | --- |
| Join | Hi {name}! You're on the waitlist at El Rocoto ({location}). Estimated wait ~{quoted} min. Need to cancel? Tap: {link} |
| Seat | Hi {name}, please come to the front of the host stand — your table should be ready shortly. |
| No-show | Hi {name}, we released your table since we couldn't reach you. If you're still here, please check with the host stand. |

Wording lives in [`app/messages.py`](app/messages.py). To save on texting, the join and no-show
texts (and the reservation confirmation) can be turned off; see [Configuration](#configuration)
and [docs/low-cost-setup.md](docs/low-cost-setup.md). Without the join text, guests can't cancel
themselves; staff mark them no-show instead.

### API

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/health` | `{"status":"ok"}` |
| `GET` | `/api/waitlist?location=` | Waiting entries, oldest first. Omit `location` for both. |
| `POST` | `/api/waitlist` | `{location, name, phone, party_size, quoted_wait_minutes}` → 201, sends join SMS |
| `PUT` | `/api/waitlist/{id}/seat` | → `seated`, sends ready SMS. 404 unknown, 409 not waiting |
| `PUT` | `/api/waitlist/{id}/no-show` | → `no_show`, sends no-show SMS. 404 / 409 as above |

Phones are normalized to E.164 (`(562) 555-1234` → `+15625551234`; `+` for international).

## Online reservations

### Linking from the website

The marketing site stays a separate static site. Its **Reserve a table** button is one link:

```html
<a href="https://waitlist.elrocoto.app/reserve">Reserve a table</a>
```

That is `PUBLIC_BASE_URL/reserve`. To preselect a location, add `?location=cerritos` or
`?location=gardena` (e.g. on each location's page).

### How it works

1. **`GET /reserve`**: the guest picks location, date, time, party size, name and mobile number.
   The time picker only offers bookable slots.
2. **`POST /api/reservations`** checks the rules, creates a **pending** hold and texts a code:
   "Your El Rocoto reservation code is 123456. Enter it to confirm your table for 4 on Sat, Dec 5
   at 7:30 PM."
3. **`/reserve/verify/{token}`**: the guest enters the code
   (**`POST /api/reservations/{token}/verify`**). On a match the reservation is **confirmed** and
   they get: "You're confirmed at El Rocoto (Gardena) for 4 on Sat, Dec 5 at 7:30 PM. Need to
   cancel? Tap: PUBLIC_BASE_URL/r/{token}"
4. **`/r/{token}`**: "Are you sure?" cancel page (GET never changes anything; POST cancels).

Staff see **today's confirmed reservations** on the `/host` dashboard's **Reservations today** tab
(per location, earliest first, red when 15+ minutes late), with **Seat** and **No-show**.

### Abuse protection

The booking page is public, so a reservation only counts once the guest proves they hold the phone:

- **SMS code required.** Unconfirmed holds expire after **15 minutes** (swept to `cancelled` on the
  next booking or staff list, and refused at verify time).
- **5 wrong codes** release the hold, so the 6-digit code can't be brute-forced.
- **Rate limit:** 3 booking attempts per phone and 10 per IP address per hour (only requests that
  pass validation count). It's an in-process sliding window: fine for the single Fly machine; move
  it to Redis or Postgres before running more than one instance.
- The code and cancel token are never returned by the staff API or shown on any page.

### Rules (constants in [`app/restaurant.py`](app/restaurant.py))

| Rule | Value |
| --- | --- |
| Time zone | `America/Los_Angeles` |
| Bookable seating times | From opening until 1 hour before closing. Mon–Thu 11:00 AM – 7:30 PM, Fri 11:00 AM – 8:30 PM, Sat 8:30 PM last (Cerritos from 11:00 AM, Gardena from 9:30 AM), Sun 9:30 AM – 7:30 PM |
| Time steps | every 15 minutes |
| Earliest booking | 30 minutes from now |
| Furthest booking | 60 days ahead |
| Max online party | 12 (larger parties are asked to call) |
| Code lifetime / attempts | 15 minutes / 5 tries |
| Rate limits | 3 per phone per hour, 10 per IP per hour |

Edit opening and closing times per location in `OPENING_HOURS` (remove a weekday to close online
booking that day); `LAST_BOOKING_BEFORE_CLOSE_MIN` sets how late guests can book. Staff bookings
from `/host` aren't limited by these. Times are stored in UTC and shown in LA time; DST is handled by
`zoneinfo`.

### Reservation API

| Method | Path | Notes |
| --- | --- | --- |
| `POST` | `/api/reservations` | `{location, date: "YYYY-MM-DD", time: "HH:MM", party_size, name, phone}` (LA local) → 201 `{token, verify_url, expires_at}`. 422 with a guest-facing `detail` on rule violations, 429 when rate-limited. |
| `POST` | `/api/reservations/{token}/verify` | `{code}` → 200 confirmed. 400 wrong code (tries left), 410 expired, 429 too many tries, 409 no longer active, 404 unknown token. |
| `POST` | `/api/reservations/staff` | Staff (e.g. a phone booking): `{location, date, time, party_size, name, phone, send_text}` → 201, confirmed at once, no code. Any time of day, party 1–30; refused only if the time has passed or is over a year away. Texts the confirmation + cancel link only when `send_text` is true (even with `SMS_RESERVATION_CONFIRMED=false`, since staff asked for it). |
| `GET` | `/api/reservations?location=&date=` | Staff: confirmed reservations for one LA day (default today), earliest first. |
| `PUT` | `/api/reservations/{id}/seat` | Staff: confirmed → seated. 404 / 409 like the waitlist. |
| `PUT` | `/api/reservations/{id}/no-show` | Staff: confirmed → no_show. |

**Adding a reservation at the host stand.** The Reservations tab on `/host` has an *Add
reservation* form with two buttons: **Add & text guest** (they get the confirmation text with
a cancel link) and **✓ Add, no text** (just saved). Either way it's confirmed immediately and
shows in the list if it's for today.

Status rules: `pending → confirmed | cancelled`; `confirmed → seated | cancelled | no_show`;
everything else is final. Seat and no-show on reservations don't send texts.

## Configuration

All settings are environment variables (or a `.env` file; copy [`.env.example`](.env.example)).
`.env` is git-ignored; never commit real secrets.

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | prod | local compose DB | `postgres://` and `postgresql://` URLs are accepted and converted to the psycopg driver. |
| `PUBLIC_BASE_URL` | prod | `http://localhost:8000` | Used to build cancel links. **Must be the public HTTPS domain in production** or links won't open on guests' phones. |
| `TWILIO_ACCOUNT_SID` | for real SMS | — | |
| `TWILIO_AUTH_TOKEN` | for real SMS | — | |
| `TWILIO_FROM_NUMBER` | for real SMS | — | E.164, e.g. `+15625550000` |
| `STAFF_PIN` | prod | — | 4–12 digits. Unlocks `/host` and the staff API. With none set, the host side is open only when `PUBLIC_BASE_URL` is local; on a public address it returns 503. |
| `SECRET_KEY` | prod | — | Long random string that signs the tablet's sign-in cookie. |
| `SMS_WAITLIST_JOINED` | no | `true` | Join text with the guest cancel link. |
| `SMS_WAITLIST_NO_SHOW` | no | `true` | "We released your table" text. |
| `SMS_RESERVATION_CONFIRMED` | no | `true` | Confirmation text with the cancel link. When off, the confirmed page shows the cancel link and asks the guest to bookmark it. |

"Table ready" and the reservation code are always sent. A turned-off text is logged as
`SMS skipped (turned off): event=…`. [`fly.toml`](fly.toml) turns all three off to keep costs low.

**SMS sender selection:** if all three `TWILIO_*` values are set, the app uses `TwilioSender`;
otherwise `FakeSender`. The choice is logged at startup, and the app warns if real SMS is on while
`PUBLIC_BASE_URL` still points at localhost.

## Development

```bash
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev,twilio]"
docker compose up -d db           # just Postgres
alembic upgrade head
uvicorn app.main:app --reload
```

| Make target | What it does |
| --- | --- |
| `make up` / `make down` | Start / stop app + Postgres |
| `make logs` | Follow app logs (FakeSender SMS show up here) |
| `make test` | pytest + coverage on in-memory SQLite (no services needed) |
| `make test-pg` | Same suite against the compose Postgres, in a separate `elrocoto_test` database |
| `make migrate` | `alembic upgrade head` in the app container |
| `make revision m="..."` | New Alembic migration |
| `make lint` / `make fmt` | ruff check + format check / auto-fix |

On Windows without `make`, run the commands from the [Makefile](Makefile) directly.

## Testing

```bash
make test        # fast, SQLite
make test-pg     # Postgres (run `make up` first)
```

- **Unit:** phone normalization, waited-minutes math, status transition table, message wording,
  sender selection, config parsing.
- **API:** add → list → seat → no-show → cancel, location filter, validation errors, 404/409, the
  full customer cancel flow, bad and reused tokens, HTML escaping.
- **SMS:** a `FakeSender` spy asserts exactly which texts go to which number, that the join link
  opens the right cancel page, that rejected requests send nothing, and that endpoints still
  succeed when the sender raises.
- **Reservations:** a frozen, movable clock covers every booking rule (past, too soon, off-slot,
  outside hours, too far, party > 12), DST and LA-midnight edges, code expiry at 15 minutes, the
  5-try lockout, rate limits per phone and per IP, the day/location staff list, and the cancel pages.

CI runs the suite on Postgres and fails below 80% coverage (currently ~99%). The tests empty every
table, so they refuse to run against a database whose name doesn't end in `_test`.

## Architecture

```
 Host tablet ──/host, /api/waitlist, /api/reservations──┐
                                                        ▼
 Guest phone ──/c/{token}, /reserve, /r/{token}──▶  FastAPI app  ──SQLAlchemy──▶  Postgres
 Website ──"Reserve a table" link──▶ /reserve          │
       ▲                                                │
       └────────────── SMS ◀── Twilio ◀─────────────────┘  (BackgroundTasks, after commit)
```

```
app/
  main.py          app factory, logging, startup config log
  config.py        pydantic-settings (env vars)
  db.py            engine, session, FastAPI dependency
  models.py        WaitlistEntry, Reservation + their status enums, Location
  schemas.py       request/response models (Pydantic)
  waitlist.py      waitlist domain logic: create, list, status transitions, place in line
  reservations.py  reservation rules, holds, code verification, LA-time helpers
  restaurant.py    reservation constants: hours, time zone, limits
  ratelimit.py     in-process sliding-window rate limiter
  clock.py         "now" as a dependency (frozen in tests)
  phone.py         E.164 normalization
  sms.py           SmsSender protocol, FakeSender, TwilioSender, build_sender()
  messages.py      SMS wording
  notify.py        Notifier: events → SMS, failures logged, never raised
  api/waitlist.py  staff waitlist JSON API
  api/reservations.py  public booking + verify, staff list / seat / no-show
  web/host.py      /host dashboard page (Waitlist and Reservations tabs)
  web/cancel.py    waitlist cancel pages (/c/{token})
  web/reserve.py   /reserve form, code entry, reservation cancel (/r/{token})
  templates/, static/
migrations/        Alembic
tests/
```

Design decisions:

- **Status is a small state machine.** Only `waiting` can move (to `seated`, `cancelled` or
  `no_show`); everything else is final and the API returns 409. Rows are never deleted.
- **SMS is behind an interface** (`SmsSender`) chosen from config, so tests and local dev never hit
  Twilio, and swapping providers touches one file.
- **SMS never blocks or breaks a request.** Texts go out in FastAPI `BackgroundTasks` after the DB
  commit; any exception is logged (with a masked phone) and swallowed.
- **Cancel links are capability URLs.** 128-bit random tokens, looked up by token only. GET pages
  never mutate, so SMS link previews can't cancel anyone.
- **Enums are stored as VARCHAR + CHECK** rather than native Postgres enums, so adding a status is a
  plain migration.
- **Server-rendered pages + vanilla JS**, no build step: nothing to compile in CI or the image.

## CI/CD

[`.github/workflows/ci.yml`](.github/workflows/ci.yml), on every push and PR:

1. **lint**: `ruff check` and `ruff format --check`
2. **test**: Postgres service container; migrations up → down → up, then `alembic check` (fails if
   models and migrations drift); pytest with an 80% coverage floor
3. **docker**: builds the production image (after lint and test pass)

[`.github/workflows/deploy.yml`](.github/workflows/deploy.yml): after CI succeeds on `main`, deploys
to Fly.io and smoke-tests `/health`. It is a no-op until the `FLY_API_TOKEN` secret exists.

## Deploy to Fly.io

**Step-by-step, lowest-cost version (Fly + free Neon database + Twilio toll-free number):
[docs/low-cost-setup.md](docs/low-cost-setup.md).** The commands below are the short form.

One-time setup ([install flyctl](https://fly.io/docs/flyctl/install/) and `fly auth login` first):

```bash
# 1. Create the app (uses fly.toml; don't overwrite it)
fly launch --no-deploy --copy-config --name el-rocoto-waitlist --region lax

# 2. Postgres. Attaching sets DATABASE_URL as a secret automatically.
fly postgres create --name el-rocoto-db --region lax
fly postgres attach el-rocoto-db --app el-rocoto-waitlist

# 3. Twilio secrets (omit to run with FakeSender: SMS only logged)
fly secrets set TWILIO_ACCOUNT_SID=AC... TWILIO_AUTH_TOKEN=... TWILIO_FROM_NUMBER=+1...

# 4. Deploy. release_command runs `alembic upgrade head` before machines start.
fly deploy
```

**Custom domain.** `PUBLIC_BASE_URL` is set to `https://waitlist.elrocoto.app` in
[`fly.toml`](fly.toml). Point the domain at the app and get a certificate:

```bash
fly certs add waitlist.elrocoto.app
fly certs show waitlist.elrocoto.app   # shows the DNS records to create
```

Until DNS is ready, use the Fly hostname instead so cancel links still work:

```bash
fly deploy --env PUBLIC_BASE_URL=https://el-rocoto-waitlist.fly.dev
```

(or edit `[env]` in `fly.toml`). `PUBLIC_BASE_URL` must be the address guests' phones can reach.

**Continuous deploy.** `fly tokens create deploy` → add it as the `FLY_API_TOKEN` repository
secret. From then on every green CI run on `main` deploys.

`fly.toml` keeps one machine always running (`min_machines_running = 1`, auto-stop off) so the host
stand never waits on a cold start, and health-checks `/health`.

## Deploy to Render (alternative)

[`render.yaml`](render.yaml) is a Render Blueprint: a Docker web service plus a managed Postgres.

1. Push the repo to GitHub, then in Render: **New → Blueprint** and pick the repo.
2. Render creates the database and wires `DATABASE_URL` (a `postgres://` URL; the app converts it).
3. Fill in `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` when prompted.
4. `preDeployCommand` runs migrations; the health check uses `/health`.
5. Add the custom domain under the service's **Settings → Custom Domains**, and keep
   `PUBLIC_BASE_URL` equal to it (or to the `onrender.com` URL until DNS is ready).

Use a paid instance type: free instances sleep, which a host stand can't afford.

## Operations

- **Logs:** `fly logs` / `docker compose logs app`. Every SMS failure logs
  `SMS failed: event=… entry_id=… to=+1562***1234` with a traceback.
- **Health:** `GET /health`, used by the Docker `HEALTHCHECK`, Fly checks and the deploy smoke test.
- **Migrations:** `make revision m="..."`, commit it, deploy. CI's `alembic check` catches a model
  change without a migration.
- **Secrets:** only via env / `fly secrets` / Render dashboard. Phones are masked in logs.
