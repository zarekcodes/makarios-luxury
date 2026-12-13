# Makarios Luxury

[![CI](https://github.com/zarekcodes/makarios-luxury/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zarekcodes/makarios-luxury/actions/workflows/ci.yml)

Website for Makarios Luxury, a reseller of authenticated pre-owned luxury watches. Buyers browse
inventory and send inquiries; the owner manages listings from an admin area.

Built as a fall 2026 semester project and used as the final project in three courses:
Development Processes & Methodologies (SDEV 3330, Agile with 1–2 week sprints), API design
(SDEV 3310), and software testing and automation (SDEV 3320).

**Live:** https://makarios-luxury-production.up.railway.app

## Project status (2026-12-13)

Six sprints ran, from 2026-09-14 to 2026-11-18. The roadmap had planned eight; the two stories left
over, the watch detail page and the inquiry form, shipped after the sprints ended.

| Built and live | Not built |
| --- | --- |
| Landing page with featured watches, a real hero photo, the trust section and contact links | The owners' email notification of a new inquiry (#32) |
| Catalog of every watch in stock at `/watches` | Catalog filters on the page (#26); the price filter logic is built and tested in `app/services/catalog.py` |
| Watch detail page at `/watches/<slug>` (#27), with a photo gallery and a full-screen viewer (#86); a sold watch's page stays up and offers to source another | Removing watches (#69) |
| Inquiry form on each watch's page (#31): name, email or phone, message and an optional offer, with a rate limit and a spam trap | Two-factor admin login (#65) |
| Admin at `/admin`: per-owner accounts, adding and editing watches, status, photo upload with an image pipeline, and an inquiries inbox (#33) | |
| Inquiry logging and metrics (see [Telemetry](#telemetry)) | |
| Postgres on Railway, migrations on every deploy, CI on every push, deploys only after CI passes | |

The landing page and the catalog score 100 on mobile PageSpeed Insights (Performance,
Accessibility, Best Practices, SEO); the watch detail page hasn't been measured yet. The full
story is in [the backlog](docs/BACKLOG.md#end-of-the-sprints) and the
[sprint notes](docs/sprints/).

**Stack:** FastAPI · Jinja2 · htmx · Tailwind CSS · SQLAlchemy + Alembic · pytest · GitHub Actions

## Getting started

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                          # install dependencies into .venv
cp .env.example .env             # local settings
uv run alembic upgrade head      # create the local SQLite database, makarios.db
uv run python -m app.cli seed    # load the placeholder watches
uv run fastapi dev app/main.py   # start with auto-reload at http://127.0.0.1:8000
```

While working on templates or styles, run the Tailwind watcher in a **second terminal** so the CSS
rebuilds every time you save:

```bash
./scripts/tailwind.sh --watch
```

The script downloads the pinned Tailwind standalone binary into `bin/` (gitignored) on first use.
There is no Node.js and no `package.json` in this project.

API docs are auto-generated at http://127.0.0.1:8000/docs (development only; production hides
them).

To see the routes answer, import
[`docs/postman/makarios-api-demo.postman_collection.json`](docs/postman/makarios-api-demo.postman_collection.json)
into Postman and run it against the local server. Its ten requests cover every response the
inquiry route can give (303, 409, 422, 429, the htmx fragment, the honeypot) plus the health check,
a watch page and a 404, each with a test for its status code. The collection's description lists
the setup.

## Testing

```bash
uv run pytest                          # the whole suite (358 tests, about 45 s, on SQLite)
uv run pytest tests/test_inquiries.py  # one file
uv run pytest -k limit                 # only tests whose names contain a word
```

To run the same suite against Postgres, the database production uses, start a throwaway one in
Docker (the suite drops every table in it):

```bash
docker run -d --rm --name makarios-pg -p 5433:5432 -e POSTGRES_PASSWORD=test postgres:18
MAKARIOS_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:5433/postgres uv run pytest
docker stop makarios-pg
```

Each test gets a fresh in-memory database, so the tests need no setup and leave nothing behind.

**CI** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs on every push to `main`
and on every pull request, in three jobs:

| Job | What it does |
| --- | --- |
| `test (Python 3.12)`, `test (Python 3.14)` | Lint, format check and the whole suite, on the oldest supported Python and on the one production runs |
| `test-postgres` | The whole suite against Postgres 18, the production database |
| `css` | Rebuilds the stylesheet and fails if the committed one is out of date |

All of them must pass before a pull request can merge into `main`, and Railway deploys `main` only
after they pass ([docs/DEPLOY.md](docs/DEPLOY.md)).

Where to look in the suite:

- `tests/test_catalog.py`: the price filter, with cases chosen by equivalence partitioning and
  boundary value analysis; each test's docstring names its technique.
- `tests/test_inquiries.py`: the inquiry form's rules, its rate limit (with a fake clock), the
  route, and its logging and metrics.
- `tests/test_home_page_nfr.py`: a functional test of the home page, and a performance test
  (95th-percentile response time under 100 ms across 50 requests).
- `tests/test_slugs.py`: written test-first; the `(red)` and `(green)` commits show each step.
- `tests/test_migrations.py`: a model change without its migration fails here.

## Telemetry

Every inquiry ends in one outcome (`saved`, `invalid`, `spam`, `sold`, `rate_limited` or
`failed`), and each writes one line to the `makarios.inquiries` log. No line carries a buyer's
name, email, phone or offer.

Two metrics, in Prometheus format at `/api/metrics`:

- `makarios_inquiries_total{outcome}`: a counter of inquiries by outcome.
- `makarios_inquiry_save_seconds`: a histogram of how long saving an inquiry takes.

The endpoint is a 404 unless `MAKARIOS_METRICS_TOKEN` is set. With it set, send the token as a
bearer token:

```bash
curl -H "Authorization: Bearer $MAKARIOS_METRICS_TOKEN" http://127.0.0.1:8000/api/metrics
```

Counts start from zero when the app restarts, including on every deploy.

## Common commands

```bash
uv run pytest                    # run tests (see Testing above)
uv run ruff check .              # lint
uv run ruff format .             # auto-format
./scripts/tailwind.sh            # rebuild the CSS (commit the result)
```

The database schema changes only through migrations in `migrations/versions/`:

```bash
uv run alembic upgrade head                           # apply new migrations (after a pull, too)
uv run alembic revision --autogenerate -m "<change>"  # after changing a model; review the file
```

A test fails if a model changes without its migration. See `migrations/README` for what to check
in a generated file.

The owners manage watches at http://127.0.0.1:8000/admin. Create a local account first:

```bash
uv run python -m app.cli admin-password <name>    # prompts for the password; also resets it
uv run python -m app.cli admin-remove <name>      # delete an account
```

A watch's status can also be set from the command line:

```bash
uv run python -m app.cli status aurelian-meridian-chronograph on-hold   # or available, or sold
```

`app/static/css/app.css` is generated but committed, because the deployed server has no Tailwind
binary. CI rebuilds it and fails if the committed file is out of date, so run the command above and
commit the result whenever you change a template or `input.css`.

The output is always minified, in watch mode too, so the file on disk is the same whichever command
produced it. Without that, an ordinary development session would leave an unminified stylesheet
staged and CI would reject it.

Asset generators, only needed when the source material changes:

```bash
uv run python scripts/build_brand_assets.py        # logo badge + favicons from design/
uv run python scripts/build_hero_image.py <photo>  # the six hero files (docs/BRAND.md, Photography)
uv run python scripts/generate_placeholder_images.py  # the development stand-in card photos
```

## Documentation

- [Brand](docs/BRAND.md): palette, type, layout rules, and how to swap in a new logo
- [MVP definition](docs/MVP.md): vision, users, and what's in and out of scope
- [Architecture](docs/ARCHITECTURE.md): stack choices, structure, and open decisions
- [Deploying](docs/DEPLOY.md): Railway setup, production variables, migrations, rollback
- [Workflow](docs/WORKFLOW.md): sprint process, board, branching, Definition of Done
- [Roadmap and epics](docs/BACKLOG.md): the sprint-by-sprint plan; the backlog itself is the
  [project board](https://github.com/users/zarekcodes/projects/2)
- [Sprint notes](docs/sprints/): per-sprint goals, reviews, and retrospectives
- [API design reflection](API_DESIGN_REFLECTION.md): the API's design decisions and tradeoffs
  (SDEV 3310 final)
