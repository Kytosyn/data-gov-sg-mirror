# Architecture — how the archive is fetched, stored, built and served

Card: `t_cc27d239` (Docs, stage 4/5) · Verified 1 Jan 2027 (SGT)
Repo: `Kytosyn/data-gov-sg-mirror`

This is the operator's reference: where the data comes from, how a snapshot is
laid out, how `refresh.py` and `build.py` turn it into `index.html`, what the
explorer can search, what the API limits are, and how the site is deployed.
Attribution and the licence are in [`../NOTICE`](../NOTICE) and
[`../LICENSE`](../LICENSE).

---

## 1. Development and production are the same files

Everything is plain files in this repository. There is no server, database or
build service:

| Piece | File | Reads | Writes |
|---|---|---|---|
| Source registry | `sources.py` | — | — (constants only) |
| Ingest | `refresh.py` | data.gov.sg public API | `data/<YYYY-MM-DD>/` and `index.html` |
| Build | `build.py` | `data/<YYYY-MM-DD>/` + `templates/explorer.html` | `index.html` |
| Template | `templates/explorer.html` | placeholders filled by `build.py` | — |
| Static config | `vercel.json` | — | headers for the deployed site |
| Upload filter | `.vercelignore` | — | what Vercel does not upload |
| Deploy verification | `verify_deploy.py` | upload set or live URL | — |
| Tests | `tests/` | committed snapshot + recorded API fixtures | — |

Pipeline:

```
data.gov.sg public API
        │  refresh.py   (network, no API key)
        ▼
data/<YYYY-MM-DD>/catalogue.json
data/<YYYY-MM-DD>/manifest.json
data/<YYYY-MM-DD>/sources/<source>.csv
        │  build.py     (offline, deterministic)
        ▼
index.html            (single self-contained file: data + UI)
        │  vercel.json + .vercelignore + git push
        ▼
Vercel static hosting (team kytosyns-projects)
```

---

## 2. Sources and licences

All sources are published by the Government of Singapore on
[data.gov.sg](https://data.gov.sg) and are covered by the **Singapore Open Data
Licence version 1.0** (https://data.gov.sg/open-data-licence) — see
[`../LICENSE`](../LICENSE) and [`../NOTICE`](../NOTICE). Only the public,
key-less API is used: no account, key or payment.

### 2.1 Catalogue (dataset metadata)

- Endpoint: `GET https://api-production.data.gov.sg/v2/public/api/datasets?page={page}`
  (`sources.CATALOGUE_PAGE_URL`; the base is
  `https://api-production.data.gov.sg/v2/public/api`).
- Ten dataset records per page; `data.pages` is the last page and
  `data.totalRowCount` the reported total.
- Snapshot 2027-01-01: **563 pages**, **5,628 datasets**, 74 agencies.
- Only the listing endpoint is needed: each record already carries
  `coverageStart`, `coverageEnd` and `isDeprecated`, so no per-dataset
  `/metadata` calls are made.
- Archive: `data/<snapshot>/catalogue.json` (canonical key order, sorted by
  `datasetId`).

### 2.2 Row-level datasets (contracts, tenders, budgets)

Each source is downloaded whole, verbatim, through the public download API and
filed under `data/<snapshot>/sources/`:

| Key | Dataset (publisher) | data.gov.sg id | Archived file | Rows (2027-01-01) | What a row is |
|---|---|---|---|---|---|
| `gebiz_procurement` | Government Procurement via GeBIZ (Ministry of Finance) | `d_acde1106003906a75c3fa052592f2fcb` | `sources/gebiz_procurement.csv` | 18,464 | open government tender: agency, description, award date, award status, supplier, awarded amount (SGD) |
| `sla_tender_results` | SLA Tender and Bidding Results Information (Singapore Land Authority) | `d_2057d332317dd0d045e392fe4e9aca57` | `sources/sla_tender_results.csv` | 589 | state property tender result: location, uses, mode, dates, successful bidder, monthly rent |
| `government_total_expenditure` | Government Total Expenditure (Ministry of Finance) | `d_00f95040967791729d51bd7cd6af2355` | `sources/government_total_expenditure.csv` | 1,200 | expenditure by FY × sector × ministry × type (Operating / Development), S$ millions |
| `government_fiscal_position` | Government Fiscal Position (Ministry of Finance) | `d_0f0800a6b2b4b391daffcd88b2cc97fd` | `sources/government_fiscal_position.csv` | 360 | revenue, expenditure and balance lines per year (Actual / Revised / Estimated), S$ millions |

Dataset pages: `https://data.gov.sg/datasets/{dataset_id}/view`.

Download endpoint (two steps):

```
GET https://api-open.data.gov.sg/v1/public/api/datasets/{dataset_id}/initiate-download
    -> {"data": {"url": "<short-lived presigned S3 CSV url>"}}
GET <that url> -> CSV bytes
```

The literal template is `https://api-open.data.gov.sg/v1/public/api/datasets/{dataset_id}/initiate-download`
(`sources.DOWNLOAD_INITIATE_URL`). `api-production.data.gov.sg/v2/.../initiate-download`
does not exist (404), and `datastore/search` is 404 for these datasets: they are
file datasets, so the CSV download is the only way to get the rows.

Not covered, deliberately: GeBIZ's own portal (`gebiz.gov.sg`) and the
Singapore Budget site (`singaporebudget.gov.sg`) publish HTML/PDF with no public
API — scraping them is a separate decision. Dataset file *contents* (the other
5,624 catalogue entries) are not downloaded either.

### 2.3 Source CSV columns (verbatim)

| Key | Columns as published |
|---|---|
| `gebiz_procurement` | `tender_no`, `tender_description`, `agency`, `award_date`, `tender_detail_status`, `supplier_name`, `awarded_amt` |
| `sla_tender_results` | `year`, `property_location`, `mode_of_allocation`, `land_area`, `gross_floor_area`, `tendered_uses`, `tenure`, `closing_date`, `award_date`, `awarded_usage`, `award_value_per_month_for_the_first_term_tenancy`, `successful_bidder` |
| `government_total_expenditure` | `financial_year`, `actual_revised_estimated`, `sector`, `ministry`, `type`, `amount_in_millions`, `percent_of_gdp` |
| `government_fiscal_position` | `year_of_balance`, `actual_revised_estimated`, `category`, `item`, `amount_in_millions`, `percent_of_GDP` |

---

## 3. Snapshot layout

```
data/<YYYY-MM-DD>/                 the snapshot date, Asia/Singapore
├── catalogue.json                 5,628 dataset records (4.0 MB)
├── manifest.json                  counts + sha256 per file, licence, URLs
└── sources/
    ├── gebiz_procurement.csv              18,464 rows
    ├── sla_tender_results.csv                589 rows
    ├── government_total_expenditure.csv    1,200 rows
    └── government_fiscal_position.csv        360 rows
```

`manifest.json` is written by `refresh.py` and is the integrity record for the
snapshot:

| Field | Meaning |
|---|---|
| `snapshot` | the snapshot date (`YYYY-MM-DD`) |
| `generatedBy` | `refresh.py` |
| `licence`, `licenceUrl` | `Singapore Open Data Licence version 1.0`, https://data.gov.sg/open-data-licence |
| `catalogue.url`, `catalogue.pages`, `catalogue.records`, `catalogue.file`, `catalogue.sha256` | listing endpoint, page count (563), record count (5,628), file name and hash |
| `sources.<key>.datasetId`, `.title`, `.publisher`, `.file`, `.url`, `.records`, `.sha256` | per source: origin id, title, publisher, path relative to the snapshot, download endpoint, row count and hash |

A snapshot contains no wall-clock timestamps, so re-running `refresh.py` on
unchanged upstream data reproduces the same `catalogue.json`, source CSVs,
`manifest.json` and `index.html` byte for byte.

`catalogue.json` keeps the API's field names: `datasetId`, `name`, `description`,
`format`, `lastUpdatedAt`, `managedByAgencyName`, `createdAt`, `status`,
`isDeprecated`, `coverageStart`, `coverageEnd` (see the data dictionary in the
[README](../README.md#data-dictionary)).

---

## 4. The refresh pipeline (`refresh.py`)

`python3 refresh.py` (today's date, SGT) or `python3 refresh.py --date 2027-01-01`
does, in order:

1. **Fetch the catalogue** page by page (`fetch_catalogue`). It refuses to
   write a partial snapshot: the page count must be reported (`pages >= 1`),
   every page up to it must carry records, and the total must match
   `totalRowCount` when the API reports one. Records are reduced to
   `refresh.CATALOGUE_KEYS` first (`datasetId`, `name`, `description`, `format`,
   `lastUpdatedAt`, `managedByAgencyName`, `createdAt`, `status`, `isDeprecated`,
   `coverageStart`, `coverageEnd`), any extra keys follow sorted, and the list is
   sorted by `datasetId`.
2. **Buffer every download in memory** (`fetch_source_csv`): for each source in
   `sources.SOURCES`, `initiate-download` then the presigned CSV URL. A download
   that is empty or has no newline in its first 2,000 bytes is rejected as "not
   CSV". Because everything is buffered first, a failed request leaves the
   previous snapshot and manifest untouched.
3. **Write the snapshot** with `.tmp` + `os.replace` per file: `catalogue.json`,
   then `sources/*.csv`, then `manifest.json` (counts, sha256, licence, URLs).
4. **Rebuild `index.html`** from that snapshot (`build.render_html`), again via
   `.tmp` + rename.

`python3 refresh.py --build-only` (optionally with `--date`) skips the network
and only runs step 4. Any transport or decode error is retried with exponential
backoff; if every attempt fails the script exits non-zero and writes nothing.

---

## 5. The build pipeline (`build.py`)

`python3 build.py` builds from the latest `data/<date>/`; `python3 build.py
data/2027-01-01` from a specific snapshot; `python3 build.py --check` exits 1
if the committed `index.html` differs from a fresh build.

Steps:

1. **Read** `catalogue.json`, `manifest.json` and the four CSVs (UTF-8, BOM
   tolerated).
2. **Normalise** into one row shape per record:
   - Datasets: `id` (`datasetId`), `name`, `agency` (`managedByAgencyName`,
     trimmed), `category` (the dataset `format`), `updated` (`lastUpdatedAt`),
     `age` (days from the update date to the snapshot date, blank when the date
     is missing or invalid), `covStart` / `covEnd` (`coverageStart` /
     `coverageEnd`), `deprecated` (`isDeprecated`). Sorted by folded name, then
     id.
   - GeBIZ rows: `award_date` is `d/m/yyyy` (day first) → ISO date;
     `tender_detail_status == "Awarded to No Suppliers"` becomes a **tender**
     with no value and note `No award`, every other row a **contract** with the
     awarded amount (SGD) and supplier; `category` is the keyword classifier.
   - SLA rows: award date in any of the three published shapes — `m/d/yyyy`
     (month first), `d m yyyy`, `d m yy` — falling back to `closing_date`, then
     `year-01-01`; value is the **monthly** rent (`SGD/month`) when numeric, else
     blank; category `State property`; `successful_bidder` values like `na` /
     `No Award` become an empty party.
   - Expenditure rows: title `"<ministry>: <type> expenditure, FY<year> (<basis>)"`,
     date `<FY>-04-01` (Singapore's financial year starts 1 April), category =
     source `sector`, value = S$ millions × 1,000,000.
   - Fiscal rows: title `"<item>: <category>, <year> (<basis>)"`, date
     `<year>-01-01`, category = source `category`, value = S$ millions ×
     1,000,000.
   - Records are sorted by kind order (`contract`, `tender`, `budget`), date,
     reference, title, value.
3. **Derive the procurement category** with `build.py::CATEGORY_RULES`: the
   first keyword group that matches the tender description (case-insensitive,
   whole words), else `Others`. This is a deterministic business-development
   aid, not an official taxonomy.
4. **Encode the compact payload** embedded in the page (`build.encode_payload`):
   `META` (snapshot, licence, counts, source list), `AG` (agencies), `CAT`
   (categories), `NOTE`, `UNITS` (`SGD`, `SGD/month`), `KINDS`, `D` (dataset
   rows) and `R` (record rows), with agencies/categories/notes/units/kinds
   stored as indexes into the string tables.
5. **Render** `templates/explorer.html`: title, subtitle, source list, snapshot
   date and the payload block. JSON is inlined with `</` → `<\/` and U+2028 /
   U+2029 escaped (`build.js_json`) so data strings cannot break out of the
   `<script>` element; row strings are HTML-escaped at render time.

Determinism: no wall-clock time is read, ordering is fixed and JSON separators
are fixed, so the same snapshot directory always produces the same
`index.html` bytes. `index.html` is the only build artifact and is committed.

---

## 6. The explorer — search features

`index.html` is one self-contained file (no network, no server): the payload is
inline and the UI is vanilla JavaScript in the page.

- **Rows**: 26,241 in total — 5,628 datasets plus 20,613 contract, tender and
  budget records.
- **Search** (`q`): every whitespace-separated term must match (case-insensitive
  substring) anywhere in `title`, `agency`, `category`, `party`, `ref`, `note`.
  Dataset rows search their name and agency; contract/tender/budget rows also
  search supplier/bidder, tender reference and the note/status.
- **Filters**: collection `kind` (`dataset`, `contract`, `tender`, `budget`),
  `agency`, `cat` (category — formats for dataset rows, classifier/sector for
  record rows), date range `dfrom` / `dto` (ISO date comparison), and SGD value
  range `vmin` / `vmax` (numeric rows only; blanks are excluded when a value
  filter is active).
- **Sort** (`sort`): `date-desc` (default, newest first), `date-asc`,
  `value-desc`, `value-asc`, `title-asc`, `agency-asc`.
- **Paging**: 100 rows per page, `Prev` / `Next` buttons with a "Showing X–Y of
  Z · page N of M" line; no row cutoff.
- **Display**: title cell (dataset rows link to data.gov.sg and show coverage
  dates and a `deprecated` badge; record rows show reference · party · note
  underneath), collection badge, agency, category, date (dataset rows also show
  an age badge: ≤ 90 days ok, ≤ 2 years warn, older bad), value (S$ B / M /
  whole, `/mo` for SLA, `−` for blanks).
- **Stat tiles**: matching count, per-collection counts, agencies seen, total
  records in the archive (`aria-live="polite"`).
- **Not in the explorer yet**: dataset `description` search and display
  (archived in `catalogue.json`, stage 5), snapshot diff / change history,
  manual theme toggle (theme follows the device setting from stage 5).

---

## 7. Refresh cadence and operations

- **Cadence: manual today.** There is no scheduler: a snapshot is taken when
  `python3 refresh.py` is run (default date = today, Asia/Singapore). The
  backlog item is a scheduled refresh plus a snapshot diff; until then the
  snapshot date is always stated next to every figure.
- **Snapshots are kept.** Each run writes a new `data/<date>/` directory; old
  snapshots are never overwritten by a later date and are all committed. The
  explorer is always built from the latest one.
- **Rebuild without network**: `python3 refresh.py --build-only` (or
  `python3 build.py`), then `python3 build.py --check` to confirm
  `index.html` matches the snapshot.
- **Redeploy after a refresh**: run `python3 refresh.py`, commit the new
  `data/<date>/` and `index.html`, push; the Vercel Git integration deploys the
  new snapshot (see §9).
- **Verify before pushing**: `python3 -m unittest discover -s tests -t .` and
  `python3 verify_deploy.py --local`.

---

## 8. Limits, rate limits and failure handling

| Limit | Value | Handling in this repo |
|---|---|---|
| Download endpoint (unkeyed, published) | 2 downloads / 10 s | `refresh.py` pauses 10 s between downloads (`DOWNLOAD_PAUSE_SECONDS`) |
| Download endpoint (observed, unkeyed) | HTTP 429 even after short pauses | `initiate-download` is retried up to 5 attempts with 8 s × attempt backoff (`DOWNLOAD_RETRY_BASE_SECONDS`); works without an API key |
| Catalogue listing | ~3 min 20 s for 563 pages, no throttling observed | `_get_json` retries 4 attempts with 2 s × attempt backoff |
| Request timeouts | 60 s for JSON, 300 s for CSV bytes | `urllib.request.urlopen(..., timeout=...)` |
| Presigned CSV URL | short-lived S3 URL | fetched immediately after `initiate-download` |
| Partial snapshot | never written | catalogue completeness checks + all downloads buffered in memory before any write; every file written `.tmp` → `os.replace` |
| Credentials | none | no API key, account or token is used anywhere in the pipeline |

---

## 9. Deploy

The site is a static tree for Vercel (team **kytosyns-projects**, free plan, no
paid add-ons):

- `vercel.json` — `framework: null`, empty `buildCommand` and `installCommand`,
  `outputDirectory: "."`; one header rule for `/(.*)`:
  `Cache-Control: public, max-age=0, must-revalidate`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`.
- `.vercelignore` — uploads `index.html`, the dated `data/` archive, `README.md`,
  `NOTICE`, `LICENSE`, `vercel.json` and `.vercelignore`; keeps `tests/`,
  `docs/`, `templates/`, `__pycache__/`, `*.py`, `.git`, `.vercel` in Git only.
- `verify_deploy.py` — `--local` stages that upload set and serves it over HTTP
  on 127.0.0.1; `--url https://<project>.vercel.app` runs the same checks
  against a live site. Checks: HTTP 200, served page byte-identical to the repo
  `index.html`, snapshot date and dataset/record counts in the page, archive
  `manifest.json` identical to the repo, every archive file matching manifest
  sha256 and record count, plus the 125-assertion headless-Chromium UI check
  over HTTP.
- **Status (1 Jan 2027):** configuration and local verification pass
  (`verify_deploy.py --local` → 15/15); the Vercel project import is the one
  outstanding step (see the README Deploy section and `docs/ROADMAP.md` G5).
  There is no Vercel credential on this host.

Commands: `python3 verify_deploy.py --local`; the live check is
`python3 verify_deploy.py --url https://<project>.vercel.app`; the suite is
`python3 -m unittest discover -s tests -t .`.

---

## 10. Known limits

- The catalogue archive is **metadata**, not dataset contents: only the four
  public-money datasets are archived row by row.
- No snapshot diff or change history yet (backlog); two snapshots can be
  compared with `diff` on `data/<date>/catalogue.json` by hand.
- Procurement categories are a keyword heuristic, not the publisher's taxonomy.
- Coverage dates are missing for much of the catalogue (see the README data
  quality findings); where a source leaves a date missing or unparseable the
  row keeps an empty date and drops out of date-filtered views.
- Values are not comparable across collections: contract awards are totals,
  SLA figures are monthly rent (`SGD/month`), budget lines are S$ millions
  scaled to SGD, and fiscal balance lines can be negative.
- See [`AUDIT.md`](AUDIT.md) for the data-quality evidence and
  [`ROADMAP.md`](ROADMAP.md) for what is planned.
