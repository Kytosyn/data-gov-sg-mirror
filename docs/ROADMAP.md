# sg-gov-data — Roadmap to production-ready

Owner: sg-gov-data (Others group, KS-5-B Hermes) · Mandate from Eddy, 1 Jan 2027
Repo: `Kytosyn/data-gov-sg-mirror` (public) · Last reviewed: 1 Jan 2027 (SGT)

## Mandate

Make Singapore government public data searchable and archived (contracts, tenders,
budgets and more) as a business-development tool. Today the product is one
self-contained HTML explorer over a catalogue snapshot of data.gov.sg
(4,665 datasets, 74 agencies, snapshot 2026-11-06) under the Singapore Open Data
Licence.

## Current state (verified 1 Jan 2027, SGT)

| Item | State |
|---|---|
| Files | `index.html` (1.37 MB, data + UI in one file), `catalogue.json` (4,665 records), `refresh.py`, `README.md` |
| History | 1 commit (`4797de7`), branch `master` |
| Tests | none |
| Deploy | none — no `vercel.json`, no Vercel project, no Vercel CLI on the host |
| Docs | README only; no `docs/`, no LICENSE/NOTICE, no data dictionary |
| Live API | reachable: `api-production.data.gov.sg/v2/public/api/datasets?page=1` → 200, **563 pages / 5,628 datasets** (vs 4,665 in the snapshot) |

Data facts re-computed from the repo (all match README unless noted): formats CSV
4,048 / GEOJSON 566 / XLSX 27 / API 22 / PDF 2; 1,828 datasets (39.2%) older than
2 years at the snapshot date; 50 duplicate names; 74 agencies, SingStat 2,314
(49.6%); 535 records with an empty description.

## Current gaps

Priority: P0 blocks production-ready, P1 required for quality, P2 backlog.

| # | Gap | Evidence | Pri |
|---|---|---|---|
| G1 | **The build is not reproducible.** `refresh.py` pulls `catalogue.json` (listing endpoint only) and then prints "now regenerate index.html from catalogue.json" — nothing regenerates the HTML. Also `index.html`'s embedded `DATA` carries `covStart`/`covEnd`, which do not exist in `catalogue.json` (they come from the per-dataset `/metadata` endpoint), so the explorer cannot be rebuilt from the repo as it stands. | `refresh.py:40-45`; embedded record keys vs `catalogue.json` keys | P0 |
| G2 | **Snapshot is stale and unversioned.** Live listing reports 563 pages / 5,628 datasets (1 Jan 2027) vs 467 pages / 4,665 at snapshot 2026-11-06 — a ~20% growth in 8 weeks. The live listing also now returns an `isDeprecated` field the snapshot does not carry (schema drift). Only one snapshot exists; no dated archive. | live API page 1 probe; `catalogue.json` keys | P0 |
| G3 | **No tests.** No test suite, no data-integrity check, no assertion that README numbers match the data. | repo tree | P0 |
| G4 | **README overclaims.** "Change history — ✅ snapshot-dated" describes a feature that does not exist in `index.html` (no history/diff view; "snapshot" appears once, in the header line). Also "29% missing both" coverage dates does not match the embedded data: 1,610 records (34.5%) have both `covStart` and `covEnd` empty. | `index.html` code section; `DATA` recount | P1 |
| G5 | **No deploy.** Nothing is published; the repo has no Vercel project in team `kytosyns-projects`. | `vercel` not installed; no `vercel.json` | P0 |
| G6 | **Theme and accessibility.** Hard-coded dark palette only: no `prefers-color-scheme` (Eddy 30 Dec decision: follow device setting, dark default), no Kytosyn design-system tokens (v1.2), no `<label>`s on the 5 controls, no `aria-live` on the result count, no `theme-color`, no favicon/description/OG tags. | `index.html` counts: `prefers-color-scheme` 0, `aria-` 0, `<label` 0, `kyt-` 0 | P1 |
| G7 | **Unescaped data interpolation.** Agency option list is built with `innerHTML` from raw dataset strings; `format` is interpolated into a class name unvalidated (`esc()` is only used for name/agency in rows). All values originate from the external API, so this is a hardening item, not a live exploit. | `index.html` script section | P1 |
| G8 | **Explorer usability limits.** Default view truncates at 3,000 of 4,665 rows with only a text hint and no paging; search covers name + agency only (4,130 records have a description that is not searched; column metadata available from the API is unused); `covStart`/`covEnd` are embedded for all rows (262 KB of the 1.36 MB payload) but never displayed. | `index.html` `render()`; payload measurement | P1 |
| G9 | **Licence/attribution hygiene.** Attribution is in README and page footer, but there is no `LICENSE`/`NOTICE` file and `catalogue.json` carries no retrieval date/licence field. | repo root | P1 |
| G10 | **Mandate scope gap.** The mirror covers the data.gov.sg catalogue's *metadata* only. "Contracts, tenders, budgets" as data (GeBIZ tender notices, budget documents and other non-data.gov.sg sources) and archived dataset *contents* are not covered yet. | mandate vs repo | P2 |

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
