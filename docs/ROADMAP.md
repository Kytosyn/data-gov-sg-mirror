# sg-gov-data — Roadmap to production-ready

Owner: sg-gov-data (Others group, KS-5-B Hermes) · Mandate from Eddy, 1 Jan 2027
Repo: `Kytosyn/data-gov-sg-mirror` (public) · Last reviewed: 1 Jan 2027 (SGT)

## Mandate

Make Singapore government public data searchable and archived (contracts, tenders,
budgets and more) as a business-development tool. Today the product is a
self-contained HTML explorer over the data.gov.sg catalogue snapshot (5,628
datasets, 74 agencies, snapshot 2027-01-01) plus 20,613 row-level contract award,
tender and budget records, under the Singapore Open Data Licence. (The first
draft of this roadmap described the original 2026-11-06 snapshot of 4,665
datasets.)

## Current state (verified 1 Jan 2027, SGT)

| Item | State |
|---|---|
| Files | `index.html` (5.3 MB, data + UI in one file), `build.py`, `refresh.py`, `sources.py`, `templates/explorer.html`, `data/2027-01-01/` (catalogue + 4 source CSVs + manifest), `tests/` (suite + recorded API fixtures + headless-browser driver), `README.md`, `docs/` |
| History | mirror `4797de7` + roadmap `9ff5fea` on `master`; stages 1–4 on `bot/<card-id>` branches → PRs #2, #3, #4, #5 (open, stacked) |
| Tests | `tests/` — offline stdlib `unittest` suite (ingestion, snapshots, build, README consistency, deploy config/serving, docs consistency) + headless Chromium UI check; `python3 -m unittest discover -s tests -t .` (133 tests after stage 4) |
| Deploy | stage 3: `vercel.json` + `.vercelignore` + `verify_deploy.py` committed; upload set verified over local HTTP (15 checks); **no live URL yet** — Vercel project import is Eddy's dashboard step (no Vercel CLI login or token on the host) |
| Docs | `README.md` (with data dictionary), `docs/ARCHITECTURE.md`, `docs/AUDIT.md`, `docs/ROADMAP.md`, `LICENSE` (Singapore Open Data Licence v1.0 text), `NOTICE` (attribution + independence disclaimer) |
| Live API | reachable: `api-production.data.gov.sg/v2/public/api/datasets?page=1` → 200, **563 pages / 5,628 datasets** on 1 Jan 2027 (snapshot 2027-01-01 now matches this) |

Data facts re-computed from the 2027-01-01 snapshot are in `docs/AUDIT.md` §B (the
2026-11-06 figures quoted in the first draft of this roadmap described the old
snapshot: 4,665 datasets, 1,828 >2y, 52 duplicate rows/50 names, SingStat 2,314).
`AUDIT.md` §A also corrects two roadmap errors: `catalogue.json` does carry
`coverageStart`/`coverageEnd`, and the live listing returns them too (so no
per-dataset metadata calls are needed for a rebuild).

## Stage 1 (MVP) outcome — 1 Jan 2027

Done (card `t_2cb33529`, details in `docs/AUDIT.md` §E): reproducible pipeline
(`refresh.py` → `data/<date>/` → `build.py` → `index.html`, byte-identical on
re-run, `build.py --check`), refreshed snapshot `data/2027-01-01` (5,628 datasets),
and the mandate's scope gap closed with row-level public money records: 17,825
contract awards and 639 no-award tenders (GeBIZ), 589 state property tenders (SLA),
1,560 budget lines (MOF expenditure + fiscal position) — 20,613 records in one
searchable table with agency, category, date-range and SGD value filters, sorting
and 100-row paging.

Gaps below marked **fixed in MVP** are closed or materially reduced; the rest
carry into stage 2+.

## Stage 2 (Tests) outcome — 1 Jan 2027

Done (card `t_e405a87d`): offline stdlib `unittest` suite in `tests/` with
recorded data.gov.sg fixtures in `tests/fixtures/api/` — ingestion
(`test_ingestion.py`), archive snapshot integrity and build determinism
(`test_snapshots.py`), parsing/normalisation/classifier/escaping (`test_build.py`),
README figures recomputed from the data (`test_readme.py`) — plus a real
headless-Chromium check of the UI (`test_ui.py` + `ui_browser_check.mjs`, zero
npm dependencies, DevTools Protocol over Node's built-in WebSocket). One command,
no network: `python3 -m unittest discover -s tests -t .`; browser tests skip
cleanly when Node or Chromium is absent.

Failures the suite caught and fixed in this stage:
- `refresh.py` accepted a truncated catalogue listing (missing `pages`, empty
  page, `totalRowCount` mismatch) and silently wrote a partial snapshot — it now
  refuses and exits; a failed download mid-run left a half-updated snapshot —
  downloads are buffered and written only after every request succeeds; a failed
  replace left a `.tmp` file behind; retry backoff slept after the final attempt.
- `build.py --help` built the page instead of printing usage.
- `templates/explorer.html` interpolated the dataset `lastUpdatedAt` date cell
  unescaped; now escaped (verified in Chromium with a hostile-strings fixture).

## Stage 3 (Deploy) outcome — 1 Jan 2027

Done (card `t_2e2a4eed`): the deploy is configured and its upload set is
verified end to end, **but the production URL is not live yet**.

- `vercel.json` — static output, no build step: `framework: null`, empty
  `buildCommand`/`installCommand`, `outputDirectory: "."`; one header rule
  (`Cache-Control: public, max-age=0, must-revalidate`, `X-Content-Type-Options:
  nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`). Schema:
  https://openapi.vercel.sh/vercel.json.
- `.vercelignore` — the upload is `index.html`, `data/` (the dated archive),
  `README.md`, `vercel.json`, `.vercelignore`; `tests/`, `docs/`, `templates/`,
  `*.py`, `__pycache__`, `.git`, `.vercel` stay in Git only. (Docs stage: the
  root `NOTICE` and `LICENSE` are uploaded too, so attribution travels with the
  site; `tests/test_deploy.py` asserts it.)
- `verify_deploy.py` — `--local` stages that upload set and serves it over plain
  HTTP on 127.0.0.1, then checks: `GET /` 200 HTML, page byte-identical to the
  repo `index.html` (sha256), snapshot date `2027-01-01` and 5,628 datasets /
  17,825 contracts / 1,228 tenders / 1,560 budget lines in the page, title
  carrying snapshot + counts, `GET /index.html` identical to `/`, the archive
  `manifest.json` identical to the repo, and each of `catalogue.json` and the
  four source CSVs matching `manifest.json` sha256 and record count. The
  headless-Chromium check (`tests/ui_browser_check.mjs full`, now accepting an
  http(s) URL) runs 125 UI assertions against the served page — search, filters,
  sorting, paging, empty state, escaping. `--url` runs the same checks against a
  live deployment. Result on 1 Jan 2027: **15/15 checks pass locally**.
- `tests/test_deploy.py` — 11 tests: config shape, header rules, upload set,
  local serve passes, stale page flagged, corrupt archive flagged, CLI
  `--local` exit code/report, CLI `--url` pass and exit 1 on a stale site,
  browser check over HTTP. Suite: **112 tests OK** in ~23 s.

Blocked part: the Vercel project itself. No Vercel credential exists on KS-5-B
(`npx vercel whoami` → "Logged out", no `VERCEL_TOKEN` in any profile `.env`),
the `vercel_mcp` connector is not connected, and no project is linked to
`Kytosyn/data-gov-sg-mirror` in team `kytosyns-projects`; candidate hostnames
(`data-gov-sg-mirror`, `sg-gov-data-mirror`, `sg-gov-data`, `data-gov-sg`
`.vercel.app`) answer 404 `DEPLOYMENT_NOT_FOUND`. The single missing step is the
dashboard import (Eddy): import the repo into `kytosyns-projects`, preset
**Other**, root `.`, empty build/install commands. Then
`python3 verify_deploy.py --url https://<project>.vercel.app` is the post-deploy
check, and the URL goes into the README.

## Stage 4 (Docs) outcome — 1 Jan 2027

Done (card `t_cc27d239`): the documentation now matches what the code does.

- `LICENSE` — the Singapore Open Data Licence version 1.0 text, reproduced from
  https://data.gov.sg/open-data-licence on 1 Jan 2027, with a scope note: it
  governs the archived Government of Singapore datasets and does not state a
  licence for this repository's own code.
- `NOTICE` — the attribution notice in the licence's example form (data.gov.sg,
  accessed 2027-01-01, Singapore Open Data Licence version 1.0, licence URL),
  every archived source with dataset id, publisher, file and record count, the
  dataset catalogue (5,628 records across 563 listing pages, 74 agencies), the
  derived-data note, and the "not endorsed by, affiliated with, or officially
  connected to the Government of Singapore or GovTech" disclaimer.
- `docs/ARCHITECTURE.md` — sources and endpoints (catalogue listing, download
  initiate + presigned CSV, dataset pages), the source CSV columns, snapshot
  layout and `manifest.json` fields, the `refresh.py` and `build.py` pipelines,
  the explorer's search/filter/sort/paging features (100 rows per page, six
  sorts), refresh cadence (manual; snapshots dated and kept), API rate limits
  and failure handling (2 downloads / 10 s published, 429 observed, 10 s pause +
  8 s × attempt backoff, partial-snapshot refusal), deploy notes and known
  limits.
- `README.md` — new Data dictionary section: every dataset field (`dataset_id`,
  `name`, `agency`, `format`, `updated`, `age`, `coverage_start`,
  `coverage_end`, `description`, `deprecated`, plus raw `catalogue.json` names
  for `createdAt`/`status`) and every record field, with the fixed `D`/`R` row
  order `build.py::encode_payload` emits; refresh-cadence note; links to
  `NOTICE`/`LICENSE`/`docs/ARCHITECTURE.md`; the deploy upload set now includes
  `NOTICE` and `LICENSE` so attribution travels with the site. The deploy URL
  itself stays pending (G5, `t_38e6feba`).
- `tests/test_docs.py` — 21 tests asserting the above against the repo and the
  code: licence and attribution phrases, every source id/publisher/file/record
  count from `manifest.json`, ARCHITECTURE's rate-limit numbers against
  `refresh.py` constants, page size and sort options against
  `templates/explorer.html`, the search haystack fields, documented row order
  against `build.py`, relative Markdown links resolve, and no unpublished site
  URL is claimed live. Suite: **133 tests OK**.

Fixed in this stage while documenting: the deploy `upload` list (README and
`.vercelignore` comment) now names `NOTICE` and `LICENSE`, which sit at the repo
root and were already uploaded; the roadmap's mandate paragraph no longer
describes the superseded 2026-11-06 snapshot.

## Current gaps

Priority: P0 blocks production-ready, P1 required for quality, P2 backlog.

| # | Gap | Evidence | Pri |
|---|---|---|---|
| G1 | **The build is not reproducible.** `refresh.py` pulled `catalogue.json` and then printed "now regenerate index.html from catalogue.json" — nothing regenerated the HTML. (Audit correction: `catalogue.json` does carry `coverageStart`/`coverageEnd`, so only the build step was missing, not the data.) **Fixed in MVP:** `build.py` rebuilds `index.html` byte-identically; `build.py --check` verifies it. | `refresh.py:40-45`; `docs/AUDIT.md` §A | P0 |
| G2 | **Snapshot is stale and unversioned.** Live listing reports 563 pages / 5,628 datasets on 1 Jan 2027 vs 467 pages / 4,665 at snapshot 2026-11-06 (+982 added, −19 removed), and the live listing also returns `coverageStart`/`coverageEnd` and `isDeprecated` (158 true) which the old snapshot lacked. **Fixed in MVP (partly):** `data/2027-01-01/` snapshot committed and built; `refresh.py` writes dated `data/<date>/` snapshots. Scheduled cadence + snapshot diff remain backlog. | live API probe; `data/2027-01-01/manifest.json` | P0 |
| G3 | **No tests.** No test suite, no data-integrity check, no assertion that README numbers match the data. **Fixed in Tests (stage 2):** `tests/` suite (ingestion against recorded fixtures, snapshot integrity, build determinism, README-vs-data figures, hostile-string escaping, headless-Chromium UI check), `python3 -m unittest discover -s tests -t .`. | `tests/`; `README.md` Tests | P0 |
| G4 | **README overclaims.** The old README claimed "Change history — ✅ snapshot-dated" (no such feature) and "29% missing both" coverage dates (actually 1,610 = 34.5%). **Fixed in MVP:** README rewritten from the 2027-01-01 snapshot, the change-history claim removed (listed as not yet), all figures recomputed (`docs/AUDIT.md` §A–B); change history / snapshot diff stays backlog. | `README.md`; `docs/AUDIT.md` §A | P1 |
| G5 | **No deploy.** Nothing is published; the repo has no Vercel project in team `kytosyns-projects`. **Prepared in Deploy (stage 3):** `vercel.json` (static, no build step), `.vercelignore` (upload = explorer + archive + README + config), `verify_deploy.py --local` proves the upload set serves the explorer and archive over HTTP (15 checks, incl. 125 Chromium assertions). Still open: the Vercel import (dashboard, Eddy) — no CLI login or `VERCEL_TOKEN` on KS-5-B; probing `data-gov-sg-mirror.vercel.app`, `sg-gov-data-mirror.vercel.app`, `sg-gov-data.vercel.app` and `data-gov-sg.vercel.app` on 1 Jan 2027 returns 404 `DEPLOYMENT_NOT_FOUND`. | `vercel.json`, `.vercelignore`, `verify_deploy.py`, `tests/test_deploy.py` | P0 |
| G6 | **Theme and accessibility.** Hard-coded dark palette only: no `prefers-color-scheme` (Eddy 30 Dec decision: follow device setting, dark default), no Kytosyn design-system tokens (v1.2), no `<label>`s on the 5 controls, no `aria-live` on the result count, no `theme-color`, no favicon/description/OG tags. | `index.html` counts: `prefers-color-scheme` 0, `aria-` 0, `<label` 0, `kyt-` 0 | P1 |
| G7 | **Unescaped data interpolation.** Agency option list is built with `innerHTML` from raw dataset strings; `format` is interpolated into a class name unvalidated (`esc()` is only used for name/agency in rows). All values originate from the external API, so this is a hardening item, not a live exploit. **Partly fixed:** agency/category options use `textContent`, row strings are escaped and the dataset date cell (`lastUpdatedAt`) is escaped too (Tests fixture), `kind` is validated by `esc()`. Full design/ARIA/contrast pass is stage 5. | `index.html` script section; `tests/test_ui.py` | P1 |
| G8 | **Explorer usability limits.** The old view truncated at 3,000 of 4,665 rows with only a text hint and no paging; search covered name + agency only; `covStart`/`covEnd` were embedded but never displayed. **Partly fixed in MVP:** 100-row paging over the whole 26,241-row archive, coverage dates rendered under the dataset title, descriptions searched for contract/tender rows, deprecated flag shown. Dataset description search and a full design pass are stage 5. | `index.html` `render()`; payload measurement | P1 |
| G9 | **Licence/attribution hygiene.** Attribution is in README and page footer, but there is no `LICENSE`/`NOTICE` file and `catalogue.json` carries no retrieval date/licence field. **Fixed in Docs (stage 4):** `LICENSE` holds the Singapore Open Data Licence v1.0 text, `NOTICE` holds the attribution notice, every source id/publisher/record count and the independence disclaimer, and `tests/test_docs.py` pins both; the page footer, README and `manifest.json`/page `META` carry the licence name and URL. `catalogue.json` still has no per-record retrieval date or licence field — the snapshot date and licence live in `manifest.json` (per-record fields would change the snapshot format). | repo root; `tests/test_docs.py` | P1 |
| G10 | **Mandate scope gap.** The mirror covered the data.gov.sg catalogue's *metadata* only. **Addressed in MVP:** row-level public money records archived from four data.gov.sg datasets and searchable in the same explorer — 17,825 contract awards + 639 no-award tenders (Government Procurement via GeBIZ), 589 state property tenders (SLA), 1,560 budget lines (MOF Total Expenditure + Fiscal Position) — with agency, category, date-range and SGD value filters. Not covered: dataset *downloads* (contents), and non-API sources (GeBIZ portal, budget PDFs) — backlog/Eddy decision. | `data/2027-01-01/sources/`; `docs/AUDIT.md` §C | P2 → done in MVP |

## Stages and acceptance checks

Each stage is its own card and lands in order; a stage is done when its checks can
be run and pass.

### 1. MVP — `t_2cb33529`
One reproducible pipeline: `catalogue.json` (+ coverage metadata) → `index.html`,
and a `refresh.py` that really rebuilds both in one command.
Acceptance checks:
- A build script regenerates the committed `index.html` byte-identically from the
  in-repo data (determinism: run twice, same sha256).
- `refresh.py` fetches listing + metadata, writes a dated snapshot, rebuilds the
  explorer and prints counts; re-run against the live API is idempotent.
- `catalogue.json` carries `coverageStart`/`coverageEnd` (or the snapshot is a
  separate dated file with them) so the explorer derives from repo data alone.
- Snapshot header/date in the page is generated, not hand-typed.
- Search still covers the refreshed catalogue, with every agency listed in the
  dropdown.

### 2. Tests — `t_e405a87d`
A stdlib/unittest (or pytest) suite runnable offline against committed data, with
a small recorded API fixture for the fetch path.
Acceptance checks:
- Green on a clean checkout with no network.
- Asserts: record schema and required fields; counts and bucket totals quoted in
  README match the data; duplicate-name count; every agency in the dropdown;
  HTML escapes dataset strings (fixture with `<>&"` in a name renders escaped);
  `index.html` is byte-identical to a fresh build of the committed data.
- One command documented in the README; exits non-zero on failure.

### 3. Deploy — `t_2e2a4eed`
Publish the static site (no server needed) on Vercel team `kytosyns-projects`, no
paid add-ons.
Acceptance checks:
- `vercel.json` (static output, no build step at serve time) committed.
- Production URL returns 200 and serves the explorer; dataset count and snapshot
  date in the live page match the repo.
- URL and deploy command recorded in README; a redeploy after a data refresh
  updates the live page.

### 4. Docs — `t_cc27d239`
Docs that match what the code does.
Acceptance checks:
- `README.md` corrected: remove unsupported claims, fix the coverage-gap figure,
  add deploy URL, build/test commands, data dictionary (`dataset_id`, `name`,
  `agency`, `format`, `updated`, `age`, `coverage_start/end`, `description`).
- `LICENSE`/`NOTICE` with Singapore Open Data Licence attribution and the
  "not affiliated with the Government of Singapore" disclaimer.
- `docs/ARCHITECTURE.md`: sources, pipeline, snapshot files, refresh cadence,
  limits/rate limits.

### 5. Polish — `t_cdf0e782`
Design-system and accessibility pass, plus the P1 hardening items.
Acceptance checks:
- Kytosyn design system v1.2 copied in (`tokens.css`,
  `kytosyn-components.css`, `--kyt-btn--secondary` uses `--kyt-border-control`),
  prefers-color-scheme light/dark with dark default, no manual toggle, no raw
  hex in the product stylesheet.
- Labelled controls, `aria-live` result count, visible focus, contrast checked
  (including badge text on translucent fills).
- All dataset-derived strings escaped, including the agency list and format tag.
- Rows beyond the first page reachable (paging or progressive load); no silent
  3,000-row truncation.
- Description search and/or coverage dates shown, so the embedded payload is used.

### Backlog (P2, beyond this roadmap)
- Scheduled refresh (dated snapshots kept, diff between snapshots = change
  history the README claims today).
- Scope expansion toward "contracts, tenders, budgets": GeBIZ tender notices and
  budget documents are not in the data.gov.sg catalogue; dataset *downloads*
  (archive of contents) are a separate volume/size project.
