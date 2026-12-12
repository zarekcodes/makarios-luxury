# Makarios Luxury

[![CI](https://github.com/zarekcodes/makarios-luxury/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zarekcodes/makarios-luxury/actions/workflows/ci.yml)

Website for Makarios Luxury, a reseller of authenticated pre-owned luxury watches. Buyers browse
inventory and send inquiries; the owner manages listings from an admin area.

Built as a semester project for Development Processes & Methodologies using Agile (Scrum-style,
1–2 week sprints).

**Live:** https://makarios-luxury-production.up.railway.app

## Project status (end of the sprints, 2026-11-19)

Six sprints ran, from 2026-09-14 to 2026-11-18. The roadmap had planned eight, so the last two,
the watch detail page and the inquiry stories, didn't happen in the sprints.

| Built and live | Not built |
| --- | --- |
| Landing page with featured watches, a real hero photo, the trust section and contact links | Inquiry form (#31), and inquiries in the admin (#33): shipped after the sprints, see below |
| Catalog of every watch in stock at `/watches` | The owner's email notification of an inquiry (#32) |
| Inquiry by email: each card's Inquire link opens a message with the watch's name and reference | Watch detail page (#27): shipped after the sprints, see below |
| Admin at `/admin`: per-owner accounts, adding and editing watches, status, photo upload with an image pipeline | Catalog filters (#26), removing watches (#69), two-factor login (#65) |
| Postgres on Railway, migrations on every deploy, CI on every push | |

Both public pages score 100 on mobile PageSpeed Insights (Performance, Accessibility, Best
Practices, SEO).

**Since the sprints (2026-11-30):** the watch detail page shipped (#27). Every card links to
`/watches/<slug>`, which has a photo gallery and a full-screen photo viewer (#86), every detail,
and an inquiry by email or Instagram; a sold watch's page stays up and offers to source another.
Its mobile PageSpeed score is still to measure.

**Since the sprints (2026-12-01):** the inquiry form shipped (#31), with inquiries in the admin
(#33). A watch's page has a form for a name, an email or a phone, a message and an offer; the
owners see each inquiry at `/admin` under Inquiries, newest first, and mark it Contacted or
Closed with private notes. The owners aren't emailed about a new one yet (#32). The full story is in [the backlog](docs/BACKLOG.md#end-of-the-sprints) and the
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

## Common commands

```bash
uv run pytest                    # run tests (on SQLite; see docs/DEPLOY.md for Postgres)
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
