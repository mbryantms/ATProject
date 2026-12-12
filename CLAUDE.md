# ATProject

Personal publishing platform built with Django 6.1, PostgreSQL, and modern frontend tooling.

## First-time local setup

```bash
docker compose up -d                              # start Postgres + Redis (see compose.yaml)
cp .env.example .env                              # then edit secrets as needed
uv sync                                           # install Python deps
npm install                                       # install JS deps
uv run python manage.py migrate                   # apply migrations
uv run python manage.py collectstatic --noinput   # populate Whitenoise manifest (required before tests)
uv run python manage.py createsuperuser           # optional, for admin access
```

`compose.yaml` brings up Postgres (`pgdata` volume) and Redis (`redisdata` volume) — both persist across `docker compose stop`/`start`. Use `docker compose down -v` to nuke them. Production Postgres is Neon and production Redis is Railway-managed (see [DEPLOYMENT.md](DEPLOYMENT.md)).

If Docker isn't available on your host (broken daemon, restricted sandbox), run native Postgres + Redis instead — the app only cares that the `DATABASE_URL` and `REDIS_URL` env vars resolve to reachable services.

**CI:** [.github/workflows/ci.yml](.github/workflows/ci.yml) runs on every push to `main` and every PR — `uv lock --check`, tests (Postgres + Redis services), ruff lint/format, migration-drift check, `check --deploy`, the frontend build, Prettier/ESLint, `pip-audit`/`npm audit` (both npm trees), and a Docker image build. The audit job also runs on a weekly cron. Dependency updates are automated — see "Dependency management" below. Railway deploys via its native GitHub integration gated on these checks ("Wait for CI" — see [DEPLOYMENT.md](DEPLOYMENT.md) → "CI/CD"). Still run tests locally before pushing for a fast signal.

## Daily commands

```bash
# Run the app
docker compose up -d                 # ensure Postgres + Redis are up
uv run python manage.py runserver    # Django dev server
npm run dev                          # Watch CSS/JS (run in parallel terminal)
uv run celery -A ATProject worker    # Task worker (optional — signals use .delay() but fall back to sync)

# Database
uv run python manage.py migrate      # Apply new migrations
uv run python manage.py makemigrations

# Tests (require Postgres running + collectstatic having been run at least once)
# Redis is NOT required — settings.py flips CELERY_TASK_ALWAYS_EAGER=True when
# ``manage.py test`` is detected, so signal handlers that call ``.delay()``
# run inline instead of blocking on a broker connection.
uv run python manage.py test
uv run python manage.py test engine.tests.test_feeds   # single module

# Frontend builds (dist files are gitignored, built in Docker for deploy)
npm run build                        # Production CSS/JS bundle
npm run format                       # Prettier formatting

# Code quality
uv run pre-commit run --all-files    # Run all checks
uv run ruff check --fix .            # Python linting
uv run ruff format .                 # Python formatting
npm run lint:js                      # JavaScript linting
```

## Project Structure

```
ATProject/              # Django project settings
engine/                 # Primary Django app
  models/               # Domain models (post, asset, taxonomy)
  admin/                # Admin customizations
  api/                  # REST API (presigned uploads)
  markdown/             # Markdown processing pipeline
  bibliography/         # Citation system (citeproc-js bridge, formatter)
  links/                # Internal link/backlinks system
  management/commands/  # Custom management commands
templates/              # Global templates
static/
  css/src/              # PostCSS source files
  css/dist/             # Compiled CSS
  js/                   # JavaScript modules
  js/dist/              # esbuild bundles
posts-md/               # Markdown content files
```

## Tech Stack

- **Backend**: Django 6.1, PostgreSQL (Neon in prod, Docker locally), Celery + Redis
- **Content**: Pandoc via pypandoc, BeautifulSoup4, Bleach + nh3 (sanitization)
- **Storage**: Cloudflare R2 via django-storages (S3-compatible)
- **Frontend**: PostCSS, esbuild (ES2017), @floating-ui/dom
- **Citations**: citeproc-js via Node.js subprocess, CSL styles
- **Observability**: Sentry SDK (Django + Celery integrations); see [SENTRY.md](SENTRY.md)
- **Deployment**: Railway, Docker (multi-stage: Node builder + Python 3.15-slim), Gunicorn, WhiteNoise

## Key Patterns

### Model Conventions

- Models inherit `TimeStampedModel` (created_at, updated_at) and `SoftDeleteModel`
- Default manager returns only non-deleted objects; use `all_objects` for everything
- Custom QuerySets provide domain filtering: `Post.objects.public().published()`

### Post Status/Visibility

```python
# Status: DRAFT, SCHEDULED, PUBLISHED, ARCHIVED
# Visibility: PUBLIC, UNLISTED, PRIVATE
# Completion: FINISHED, IN_PROGRESS, NOTES, DRAFT, ABANDONED
```

### Markdown Pipeline

Located in `engine/markdown/`. Processing order:
1. Preprocessors (asset resolution)
2. Pandoc conversion with Lua filters
3. 20+ postprocessors (sanitization, enhancement, TOC, footnotes, etc.)

### Image galleries

Several images can share one spot via a Pandoc fenced div; each image is a normal asset reference on its own paragraph, and an optional last paragraph becomes the gallery caption:

```markdown
::: {.gallery .wall row-height=tall captions=hover}

![Alt](@asset:key-one)

![Alt](@asset:key-two)

**Point Reyes, February.** One walk, eight frames.

:::
```

- Layouts: `.wall` (justified rows, default), `.grid columns=3` (4:3 tiles cropped to the asset focal point), `.strip` (scroll-snap row).
- `row-height=auto|short|medium|tall|<px>`; the site default is `GALLERY_ROW_HEIGHT` in settings. `captions=hover|under|viewer`.
- Tile title/caption come from the asset (or `PostAsset.custom_caption`); both optional. `engine/markdown/postprocessors/gallery_enhancer.py` builds the block after the image enhancer; `static/css/src/gallery.css` and `static/js/gallery-wall.js` (wall row packing) render it; the image-focus viewer scopes previous/next to the gallery.
- Attribute names avoid `rows`/`cols`: Pandoc passes real HTML attribute names through verbatim and the sanitizer strips them.

### Dropcaps

Off by default. `SiteSettings.default_dropcap_style` turns them on site-wide; `Post.dropcap_style` / `Page.dropcap_style` override per document (`inherit`, `none`, or a style key). The document-level style is a `dropcap-<key>` class on the `.markdownBody` wrapper set at request time, so changing a setting never needs a re-render. In markdown:

```markdown
::: {.dropcap-cinzel lines=2}
Any paragraph, in a named style. `lines=` is 2–6.
:::

::: {.dropcap}
Reuse the document's style on an extra paragraph.
:::

::: {.dropcap-not}
No automatic dropcap on this opening paragraph.
:::
```

- Registry: `engine/markdown/dropcaps.py` (keys, families, per-face `scale`/`nudge` tuning, licence). Model choices, the cheatsheet and the stylesheet all read from it.
- Postprocessor: `engine/markdown/postprocessors/dropcap_enhancer.py` hoists the opening letter into `span.dropcap-letter` (inert until a style class is present) and moves block classes onto the paragraph.
- Stylesheet: `static/css/src/dropcaps.css` is **generated** — run `uv run python manage.py generate_dropcaps_css` after editing the registry (the test suite runs `--check`). Faces live in `static/font/dropcap/<key>/` as Latin-only woff2 subsets with their `OFL.txt`; `unicode-range` means a face is only fetched on pages that use it.
- Adding or removing a style: `uv run python manage.py dropcap_fonts add "Family Name" --group classic|blackletter|calligraphic|script|display [--description "…"]` fetches the face from the Google Fonts repo (OFL/Apache/UFL only), subsets it, writes the licence, inserts the registry entry and regenerates the CSS; `--source file.ttf --license LICENSE.txt` for a font you obtained elsewhere; `--file X.ttf` to pick a specific weight. `dropcap_fonts remove <key>` reverses it (refuses while posts/pages/site default use the key unless `--force`); `dropcap_fonts list` shows files and usage. Then tune `scale`/`nudge`/`gap` on the admin gallery page and commit the registry, the font folder and `dropcaps.css` together.
- Choosing: the three admin fields use `DropcapPickerSelect` (a grouped select plus a tile popover in the real faces; `engine/admin/widgets.py`, `static/js/admin-widgets.js`, `static/css/admin-widgets.css`). Site settings → "See every style in body text" opens `admin:engine_sitesettings_dropcap_gallery`, a standalone page on the site CSS. The editor completes `::: {.dropcap…}` fences and `{.dropcap-<key>` classes from the registry.

### Asset System

- Assets stored in R2 with automatic rendition generation (400, 800, 1200, 1600px widths)
- Presigned upload API for large files (>100MB direct to R2)
- Metadata extraction via EXIF/mutagen for images/audio

**File deletion behavior:**
- Soft delete (`is_deleted=True`) preserves R2 files for recovery
- `cleanup_assets` command deletes DB records only by default
- Use `--delete-files` flag to also remove files from R2 storage
- Recommendation: Always use `--dry-run` first, then `--delete-files --days 30` for production cleanup

### Internal Links

`InternalLink` model tracks bidirectional links between posts. Rebuilt via:
```bash
uv run python manage.py rebuild_backlinks
```

### Syndication Feeds

`engine/feeds.py` exposes RSS 2.0 and Atom 1.0 for: global (`/feed/`), featured (`/feed/featured/`), per-tag (`/feed/tag/<slug>/`, alias-aware), per-category (`/feed/category/<slug>/`), and per-series (`/feed/series/<slug>/`). All share `BasePostFeed`; subclasses override `items()` and channel metadata. Items carry full HTML content (`content_html_cached`), stable `post:<pk>` GUIDs, both tag and category names, and a hero-image enclosure when available.

## Management Commands

```bash
uv run python manage.py rebuild_backlinks          # Rebuild InternalLink records
uv run python manage.py generate_renditions        # Generate image variants
uv run python manage.py generate_video_renditions  # Transcode videos + extract posters
uv run python manage.py regenerate_html_cache      # Re-render cached post HTML
uv run python manage.py cleanup_assets             # Remove orphaned assets (DB only)
```

### Video Rendition Generation

**Via management command:**
```bash
# Preview which videos would be processed
uv run python manage.py generate_video_renditions --dry-run

# Process a single asset by key
uv run python manage.py generate_video_renditions --asset-key vid-nyt-analysis

# Custom resolution set (default: 720,1080; heights in px, never upscales)
uv run python manage.py generate_video_renditions --resolutions 720

# Only (re-)grab posters; skip MP4/WebM transcoding
uv run python manage.py generate_video_renditions --skip-renditions

# Only transcode; skip poster extraction
uv run python manage.py generate_video_renditions --skip-poster
```

The command runs synchronously (per-asset output) — useful for backfills and debugging. For production/async, call `engine.tasks.generate_video_renditions_async.delay(asset.pk)` which has a 30-minute time limit and runs on the Celery worker.

**What it emits per asset:**
- Poster: `preset="poster"`, two AssetRendition rows (format `webp` + `auto`/JPEG fallback). Also populates `AssetMetadata.lqip_data_url` + `average_color` + `dominant_colors` from the poster frame.
- Video: for each requested resolution ≤ source height, two AssetRendition rows (H.264 MP4 via libx264/AAC, VP9 WebM via libvpx-vp9/Opus), with `preset="video-720p"` etc. and `codec` populated.

**After running**: execute `regenerate_html_cache` for posts embedding the video so `asset_video_enhancer` picks up the new renditions in `content_html_cached` and emits the multi-`<source>` tags.

### Asset Cleanup

**Via management command:**
```bash
# Preview what would be deleted
uv run python manage.py cleanup_assets --orphaned-renditions --dry-run
uv run python manage.py cleanup_assets --unused-assets --days 30 --dry-run

# Delete DB records only (R2 files remain - useful for debugging)
uv run python manage.py cleanup_assets --soft-deleted --unused-assets --days 30

# Delete DB records AND R2 files (recommended for production)
uv run python manage.py cleanup_assets --soft-deleted --unused-assets --days 30 --delete-files
```

**Via Django admin:**
- Go to Assets > "Cleanup Assets" button
- Preview changes before executing
- Option to run sync or async (via Celery)

**Scheduled cleanup (Celery Beat):**
- Task: `engine.tasks.cleanup_orphaned_assets`
- Recommended schedule: Weekly (e.g., Sunday 3am)
- Kwargs: `{"delete_files": true, "days_old": 30}`
- Configure at `/admin/django_celery_beat/periodictask/`

## Dependency management

Every dependency source is tracked by Dependabot ([.github/dependabot.yml](.github/dependabot.yml)) and audited in CI; nothing needs a manual "check for updates" pass.

| Source | Manifest | Updated by |
|--------|----------|------------|
| Python | `pyproject.toml` + `uv.lock` (the Dockerfile installs with `uv sync --locked`; there is no `requirements.txt`) | Dependabot `uv` ecosystem, weekly, patch/minor grouped |
| Frontend toolchain + CodeMirror | `package.json` + `package-lock.json` | Dependabot `npm`, weekly; `@codemirror/*` + `@lezer/*` grouped |
| citeproc-js runtime | `engine/bibliography/package.json` | Dependabot `npm`, weekly |
| GitHub Actions | `.github/workflows/*.yml` | Dependabot `github-actions`, weekly, grouped |
| Docker base images (`node`, `python`, `uv`) | `Dockerfile` | Dependabot `docker`, weekly |
| Local-dev images (`postgres`, `redis`) | `compose.yaml` | Dependabot `docker-compose`, weekly |
| pre-commit hooks | `.pre-commit-config.yaml` (all `local` hooks) | Dependabot `uv` / `npm` — `pre-commit-hooks`, `ruff` and `prettier` are ordinary dev dependencies |

- **Security:** Dependabot alerts + security-update PRs are enabled in the repo settings, and the CI `security` job runs `pip-audit` and `npm audit --audit-level=high` on every PR and weekly on `main`.
- **Auto-merge:** [dependabot-auto-merge.yml](.github/workflows/dependabot-auto-merge.yml) enables GitHub auto-merge on Dependabot PRs for patch/minor bumps; they merge once the required CI checks pass. Major bumps wait for review. Merging to `main` deploys via Railway, so narrow the allowed update types there if that is ever too aggressive.
- **Version pins live in one place:** every pre-commit hook is a `local` hook running the project-pinned tool (`pre-commit-hooks` and `ruff` from `uv.lock`, `prettier` from `package-lock.json`), so pre-commit, CI and editors always agree and there are no remote hook revs to refresh.
- **Django cap override:** `django-celery-beat` 2.9.0 declares `Django<6.1`, but works on 6.1 (tests, its migrations, admin and the `DatabaseScheduler` all pass). `[tool.uv] override-dependencies` in `pyproject.toml` replaces that cap so the project can track current Django. The override also replaces the project's own `django` requirement, so edit both together, and delete the override once a django-celery-beat release lifts the cap.
- **Sentry options:** `SENTRY_INIT_OPTIONS` in settings is validated against the installed SDK by `engine/tests/test_sentry_config.py` — `sentry_sdk.init` raises on unknown options, and only when `SENTRY_DSN` is set (i.e. in production).

Manual refresh, if ever needed:

```bash
uv lock --upgrade && uv sync --all-extras    # Python (then bump floors in pyproject.toml)
npx npm-check-updates -u && npm install      # npm (root; repeat in engine/bibliography)
```

## Environment Variables

Required in `.env` (see `.env.example`):

```ini
SECRET_KEY=...
DATABASE_URL=postgresql://...
REDIS_URL=redis://...
R2_ACCESS_KEY_ID=...
R2_SECRET_ACCESS_KEY=...
R2_BUCKET_NAME=...
R2_S3_ENDPOINT_URL=...
R2_CUSTOM_DOMAIN=...
```

## Code Style

- Python: Ruff (linting + formatting, configured in pyproject.toml)
- JavaScript: Prettier + ESLint
- Templates: djlint
- Pre-commit hooks enforce formatting

## Testing

```bash
uv run python manage.py test
```

Requires:
- Postgres running (`docker compose up -d`).
- `collectstatic` to have been run at least once. Templates extend `base.html` which references `{% static 'img/favicon.ico' %}` resolved through Whitenoise's `CompressedManifestStaticFilesStorage`; without a populated manifest, any test that renders the 404 page (or any base-extending template) raises `ValueError: Missing staticfiles manifest entry`.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — system architecture overview
- [DEPLOYMENT.md](DEPLOYMENT.md) — Neon + Railway deployment guide
- [SENTRY.md](SENTRY.md) — Sentry setup
- [BIBLIOGRAPHY.md](BIBLIOGRAPHY.md) — citation system usage
- [bibliography-design.md](bibliography-design.md) — citation system design notes
