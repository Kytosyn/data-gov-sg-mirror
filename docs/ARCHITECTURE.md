# Architecture — how the archive is fetched, stored, built and served

Card: `t_cdf0e782` (Polish, stage 5/5) · Verified 1 Jan 2027 (SGT)
Repo: `Kytosyn/data-gov-sg-mirror`

This is the operator's reference: where the data comes from, how a snapshot is
laid out, how `refresh.py` and `build.py` turn it into `index.html`, what the
explorer can search and export to CSV, how the design system is embedded, what
the API limits are, and how the site is deployed. Attribution and the licence
are in [`../NOTICE`](../NOTICE) and [`../LICENSE`](../LICENSE).

---

## 1. Development and production are the same files

Everything is plain files in this repository. There is no server, database or
build service:

| Piece | File | Reads | Writes |
|---|---|---|---|
| Source registry | `sources.py` | — | — (constants only) |
| Ingest | `refresh.py` | data.gov.sg public API | `data/<YYYY-MM-DD>/` and `index.html` |
| Build | `build.py` | `data/<YYYY-MM-DD>/`, `templates/explorer.html`, `templates/explorer.css`, `templates/kytosyn/` | `index.html` |
| Template | `templates/explorer.html` | placeholders filled by `build.py` | — |
| Product stylesheet | `templates/explorer.css` | design tokens (`var(--kyt-*)`) | — (inlined at build) |
| Design-system copies | `templates/kytosyn/` | written by `sync_design.py`; never hand-edited | — (inlined at build) |
| Design-system sync | `sync_design.py` | `/home/hermes/kytosyn-design-system` | `templates/kytosyn/` + `MANIFEST.json` |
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

`python3 refresh.py --check-drift` (and `--check-drift --json`) is the
read-only pre-flight that runs before a refresh: one request to catalogue
listing page 1, compared with the latest snapshot's `manifest.json` — see §7
and [`REFRESH.md`](REFRESH.md). It writes nothing and downloads nothing.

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
     `coverageEnd`), `deprecated` (`isDeprecated`), `description`
     (whitespace-normalised — runs of whitespace collapse to one space and the
     ends are trimmed; the verbatim text stays in `catalogue.json`). Sorted by
     folded name, then id.
   - GeBIZ rows: `award_date` is `d/m/yyyy` (day first) → ISO date;
     `tender_detail_status == "Awarded to No Suppliers"` becomes a **tender**
     with no value and note `No award`, every other row a **contract** with the
     awarded amount (SGD) and supplier; `category` is the keyword classifier;
     **`agency` and `party` (supplier) are trimmed** (leading/trailing
     whitespace, including the trailing TAB on 40
     `"Anglo-Chinese School (Independent)\t"` rows, is dropped so no option
     label carries invisible whitespace), and `parent` is the derived parent
     agency (next step).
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
4. **Derive the parent agency** of every GeBIZ procurement row (18,464 rows)
   with `build.py::parent_agency()`: the documented `AGENCY_PARENT_MAP` table
   maps the 35 sub-unit strings of this snapshot (`Ministry of Finance - Vital`,
   `Ministry of Finance-Ministry Headquarter`, `Judiciary-State Courts`, the
   nine `Prime Minister's Office-…` strings, …) to their parent agency; the
   `<Parent> - <Sub-unit>` / `<Parent>-<Sub-unit>` rule resolves any other
   string whose head is one of the canonical `PARENT_AGENCIES`; every other
   string stands alone (`Attorney-General's Chambers`, `ISEAS - Yusof Ishak
   Institute`, `Anglo-Chinese School (Independent)`). The 113 distinct GeBIZ
   agency strings therefore roll up to **90 parent agencies** (35 strings /
   3,049 rows roll up; 78 stand alone). The raw `agency` string is never
   rewritten — it stays verbatim (trimmed) in the row and in `AG`, and the
   catalogue's 74 `managedByAgencyName` values are untouched. Catalogue
   datasets, SLA tenders and MOF budget lines carry `parent = ""`.
5. **Encode the compact payload** embedded in the page (`build.encode_payload`):
   `META` (snapshot, licence, counts, source list), `AG` (agencies), `PARENTS`
   (parent agencies), `CAT` (categories), `NOTE`, `UNITS` (`SGD`, `SGD/month`),
   `KINDS`, `D` (dataset rows: `id`, `name`, agency index, format index,
   `updated`, `age`, `covStart`, `covEnd`, `deprecated`, `description`) and `R`
   (record rows: kind index, title, agency index, category index, date, value,
   unit index, party, ref, note index, **parent index** into `PARENTS`, `-1`
   when the row has no parent), with agencies/parents/categories/notes/units/
   kinds stored as indexes into the string tables.
6. **Assemble the stylesheet and render** `templates/explorer.html`:
   - the page's single `<style>` block is the inlined Kytosyn design tokens
     (each `@font-face` `url("./brand/fonts/…")` is replaced by a
     `data:font/woff2;base64,…` URI read from `templates/kytosyn/fonts/`), then
     `kytosyn-components.css`, then the product layer `templates/explorer.css`;
   - the title, Open Graph title, subtitle, source list, snapshot date and the
     inline SVG favicon (`data:image/svg+xml,…`) are HTML-escaped/interpolated
     from the payload;
   - the payload block is inlined with `</` → `<\/` and U+2028 / U+2029
     escaped (`build.js_json`) so data strings cannot break out of the
     `<script>` element; row strings are HTML-escaped at render time.

Determinism: no wall-clock time is read, ordering is fixed and JSON separators
are fixed, so the same snapshot directory always produces the same
`index.html` bytes. `index.html` is the only build artifact and is committed.

---

## 6. The explorer — search features

`index.html` is one self-contained file (no network, no server; 7.5 MB raw,
~1.7 MB gzipped): the payload and the stylesheet are inline and the UI is
vanilla JavaScript in the page.

- **Rows**: 26,241 in total — 5,628 datasets plus 20,613 contract, tender and
  budget records.
- **Search** (`q`): every whitespace-separated term must match (case-insensitive
  substring) anywhere in `title`, `agency`, `category`, `party`, `ref`, `note`,
  `desc` (the dataset `description`; record rows have no `desc`). Dataset rows
  search their name, agency, format and description; contract/tender/budget
  rows also search supplier/bidder, tender reference and the note/status.
- **Filters**: collection `kind` (`dataset`, `contract`, `tender`, `budget`),
  dataset freshness `fresh` (`fresh` ≤ 30 days, `recent` 31–90, `aging` 91–365,
  `old` 1–2 years, `stale` > 2 years; records have no age and drop out when a
  bucket is selected), `agency`, `parent` (parent agency — the GeBIZ sub-units
  rolled up to their ministry by `build.py::parent_agency()`; datasets, SLA
  tenders and budget lines have no parent and drop out while a parent filter is
  active), `cat` (category — formats for dataset rows, classifier/sector for
  record rows), date range `dfrom` / `dto` (ISO date comparison), and SGD value
  range `vmin` / `vmax` (numeric rows only; blanks are excluded when a value
  filter is active).
- **Sort** (`sort`): `date-desc` (default, newest first), `date-asc`,
  `value-desc`, `value-asc`, `title-asc`, `agency-asc`. Title and agency sorts
  compare precomputed lower-cased keys.
- **Paging**: 100 rows per page, `Prev` / `Next` buttons with a "Showing X–Y of
  Z · page N of M" line; no row cutoff.
- **Shareable links**: the view (filters, sort, page) is mirrored into
  `location.hash` as URL-encoded `key=value` pairs joined with `&`, in the
  order `q`, `kind`, `agency`, `parent`, `cat`, `fresh`, `dfrom`, `dto`, `vmin`,
  `vmax`, `sort`, `page` — so a filtered view can be copied, shared and
  reloaded (see §6.3).
- **CSV export**: the `#export` button ("Export CSV", on the pager row beside
  `#pinfo`, disabled when no rows match) serialises `state.rows` — the whole
  filtered and sorted result set across every page (the current deep-link
  state included) — into a CSV download (see §6.2).
- **Display**: title cell (dataset rows link to data.gov.sg, show coverage
  dates, a clamped description line whose tooltip carries the full text, and a
  `deprecated` badge; record rows show reference · party · note underneath),
  collection badge, agency (a rolled-up GeBIZ row shows its parent agency with
  the raw published string in the subline), category (dataset rows render the
  format as a badge), date (dataset rows also show an age badge whose tooltip
  states the update date and the snapshot date: ≤ 90 days ok, ≤ 2 years warn,
  older bad), value (S$ B / M / whole, `/mo` for SLA, `−` for blanks).
- **Freshness indicators**: the header freshness strip shows a badge per age
  bucket with its dataset count (`#freshness`), the freshness filter options
  repeat those counts, and every dataset row's age badge explains itself on
  hover/focus.
- **Stat tiles**: matching count, per-collection counts, agencies seen, total
  records in the archive (`role="status"`, `aria-live="polite"`,
  `aria-atomic="true"`).
- **Keyboard**: every control is labelled and reachable, focus is visible, and
  `/` focuses the search box when focus is not already inside a control.
- **Not in the explorer yet**: snapshot diff / change history (backlog).

### 6.1 Design system, theme and accessibility

- `templates/kytosyn/` holds verbatim copies of the Kytosyn design system
  v1.3.0 (`tokens.css`, `kytosyn-components.css`, `tokens.json`, the five WOFF2
  faces — 275,032 bytes — and their licence/source notes) plus a sha256
  `MANIFEST.json`. `python3 sync_design.py` refreshes them; `--check` verifies
  the copies (and the originals when the design system is on the host);
  `--verify-src` proves the shared originals were never written to.
- The single `<style>` block is tokens (fonts embedded as data URIs) +
  components + the product layer `templates/explorer.css`. The product layer
  holds page furniture only and **zero colour literals**; every `var(--kyt-*)`
  it uses is defined in the tokens and every `kyt-*` class it names is defined
  in the components or itself (`tests/test_polish.py`).
- **Theme**: `tokens.css` sets dark as the unconditional default and overrides
  through `@media (prefers-color-scheme: light) { :root:not([data-theme]) }`.
  The page never sets `data-theme` and has no toggle, so it follows the device
  setting and falls back to dark.
- **Contrast** (`tests/test_polish.py`, WCAG 2.2): text pairs ≥ 4.5:1; status
  and accent badge text on its translucent soft fill ≥ 4.5:1 composited over
  the page background, card surface and row-hover surface; control borders
  (`--kyt-border-control`) and focus rings ≥ 3:1. `--kyt-border-strong` is an
  emphasis border, not a control boundary, and is not used on inputs or the
  secondary button.
- **Markup**: every input/select has a `<label for>`; the table has a `<caption>`
  and `scope="col"` headers; buttons carry text; a `<noscript>` fallback
  explains the page needs JavaScript; `theme-color` `#0c0f12`, an inline
  `data:` URI SVG favicon and Open Graph tags live in the head.
- **Search speed**: filter + sort + the 100-row render run synchronously in one
  task; measured in headless Chromium over all 26,241 rows, the slowest case
  (agency sort) is ~53 ms and a typical search is 7–13 ms.
- **Escaping**: option lists are built with `textContent`; the format tag picks
  its badge modifier from a fixed `FMT_BADGE` lookup and renders the text with
  `esc()`; titles, agencies, categories, dates, coverage, descriptions, party,
  reference and note are escaped; `build.py` escapes the page title, subtitle,
  source list and snapshot date too. The CSV export is serialised as data into a
  `Blob` string and never written into the page's HTML (`tests/test_export.py`
  pins the two `innerHTML` writes to the rows and stats cells only).

### 6.2 CSV export

`Export CSV` (`#export`) downloads the current result set as
`sg-gov-data-<snapshot>-<rowcount>rows.csv` — e.g.
`sg-gov-data-2027-01-01-17825rows.csv` for all contract awards. It exports
**all of `state.rows`** (the filtered + sorted set, every page), not the 100
rendered rows, in the current sort order. The button is disabled when no rows
match, sits on the pager row (`<nav class="pager">`) beside `#pinfo`, and uses
the existing `kyt-btn kyt-btn--secondary kyt-btn--sm` classes — no new
dependency and no inline colour.

- **Columns**, in fixed order: `title`, `collection`, `agency`, `category`,
  `date`, `value`, `unit`, `party`, `reference`, `note`, `dataset_id`,
  `description`.
- **Cell rules**: `collection` is the Collection label (`Datasets`, `Contract
  awards`, `Tenders`, `Budget lines`); `value` is the raw number with no
  currency symbol and no thousands separators (empty when the row has no
  value); `unit` is `SGD`, `SGD/month` or empty; `dataset_id` is the
  data.gov.sg dataset id for dataset rows and empty for contract/tender/budget
  rows; `reference` is the tender number and empty for dataset, SLA and budget
  rows; fields not applicable to a row are empty. `date` is the ISO
  (`YYYY-MM-DD`) date shown in the table.
- **Encoding**: UTF-8 BOM (`\uFEFF`) at the start so Excel detects the
  encoding; LF record separator; RFC 4180 quoting — any field containing `,`,
  `"`, CR or LF is wrapped in double quotes with inner quotes doubled.
- **Formula-injection hardening**: a text cell whose first character is `=`,
  `+`, `-` or `@` gets a leading apostrophe (`'`). The hardened columns are
  `title`, `collection`, `agency`, `category`, `unit`, `party`, `reference`,
  `note`, `dataset_id`, `description`; the numeric `value` column and the
  ISO-normalised `date` column are never rewritten.
- **Deep links**: the export reads `state.rows`, the same filtered + sorted set
  the hash describes, so a shared deep link can be exported as-is without
  touching a control — `tests/ui_browser_check.mjs` opens a literal hash URL and
  asserts the exported CSV matches that deep-linked result set, not the whole
  archive.
- **Download**: `new Blob([csv], {type: "text/csv;charset=utf-8"})` →
  `URL.createObjectURL(blob)` → a temporary `<a download>` appended to the body,
  clicked and removed → `URL.revokeObjectURL(url)` (the object URL is revoked
  after the click; `tests/test_export.py` proves the real download is
  byte-identical to the Blob text).

### 6.3 Shareable links: the URL hash contract

The view lives in `location.hash` so a business-development user can send a
colleague "LTA contract awards, value high→low, 2025 only" as one URL.

- **Encoding**: URL-encoded `key=value` pairs joined with `&`, emitted in this
  order: `q`, `kind`, `agency`, `parent`, `cat`, `fresh`, `dfrom`, `dto`,
  `vmin`, `vmax`, `sort`, `page`. Values are `encodeURIComponent`-encoded, so
  an agency with spaces becomes `agency=Land%20Transport%20Authority` and a
  parent agency becomes `parent=Ministry%20of%20Finance` (771 rows: all four
  Ministry of Finance sub-unit strings).
- **Omission**: empty values, the default sort (`sort=date-desc`) and page 0
  (`page=0`) are left out, so the default view has no hash at all and the bare
  URL stays clean. Clearing every filter returns to the bare URL.
- **Writing**: a filter or sort change resets the page to 0 and rewrites the
  current history entry with `history.replaceState` (no history spam while
  typing). `Prev` / `Next` change the page and add one entry with
  `history.pushState`, so the Back button walks the pages.
- **Reading**: on load, on `hashchange` and on `popstate` the hash is parsed,
  the form controls are set, the filtered list is rebuilt and the page
  restored; the page number has no effect on the result set.
- **Validation**: unknown keys are ignored; an unknown `sort` falls back to
  `date-desc`; `kind`, `agency`, `parent`, `cat` and `fresh` must be in the
  page's own vocabulary (otherwise ignored); `dfrom` / `dto` must match
  `YYYY-MM-DD`; non-numeric or negative `vmin`, `vmax` and `page` are treated
  as unset and never produce `NaN`; a `page` past the last page clamps to the
  last page (`render()` clamps `state.page` to `pages - 1`).
- **Example**:
  `index.html#q=lta&kind=contract&dfrom=2025-01-01&sort=value-desc&page=1`.
- **Pinned by**: `tests/test_hash_state.py` (keys, omission, replaceState /
  pushState, validation, docs) and the `hash` mode of
  `tests/ui_browser_check.mjs` (real Chromium: typing, reload, literal hash
  URLs, Next, reload on page 2, Back/Forward, clamping).

---

## 7. Refresh cadence and operations

- **Recommended cadence: weekly, monthly minimum.** There is no scheduler yet
  (backlog: a scheduled refresh), so a cycle is the manual runbook in
  [`REFRESH.md`](REFRESH.md): drift pre-flight → new dated snapshot → build →
  checks → PR. The snapshot date is the SGT date of the run (Asia/Singapore,
  or `--date`), and every snapshot is stated next to every figure.
- **Snapshots are kept.** Each run writes a new `data/<date>/` directory; old
  snapshots are never rewritten by a later date and are all committed. The
  explorer is always built from the latest one.
- **Drift pre-flight**: `python3 refresh.py --check-drift` is read-only and
  costs one request — catalogue listing page 1 only, reading `data.pages` and
  `data.totalRowCount` and comparing them with the latest snapshot's
  `manifest.json` (`catalogue.pages` / `catalogue.records`). It prints one line
  with both sides and exits 0 when they agree, 1 on drift (the line adds the
  delta, e.g. `DRIFT: pages +2, datasets +12`), 2 when the fetch fails or the
  snapshot / `manifest.json` is missing; `--json` prints the comparison as
  JSON. It never fetches pages 2..N, never downloads a CSV and writes nothing
  under `data/` or `index.html`. Run it first in every cycle: `0` means the
  counts are unchanged (keep refreshing on the cadence — counts can agree
  while dataset contents change), `1` means run `python3 refresh.py`.
- **Rebuild without network**: `python3 refresh.py --build-only` (or
  `python3 build.py`), then `python3 build.py --check` to confirm
  `index.html` matches the snapshot.
- **Redeploy after a refresh**: run `python3 refresh.py`, commit the new
  `data/<date>/` and `index.html`, push; the Vercel Git integration deploys the
  new snapshot (see §9).
- **Verify before pushing**: `python3 -m unittest discover -s tests -t .`,
  `python3 build.py --check`, `python3 verify_deploy.py --local` and
  `python3 sync_design.py --check`.
- **Design-system refresh**: `python3 sync_design.py` copies the shared tokens,
  components and WOFF2 subset into `templates/kytosyn/` and rewrites
  `MANIFEST.json`; `python3 sync_design.py --check` proves the copies have not
  drifted and `--verify-src` proves the shared originals were not touched.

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
  on 127.0.0.1; `--url https://data-gov-sg-mirror.vercel.app` runs the same
  checks against the live site. Checks: HTTP 200, served page byte-identical to
  the repo `index.html`, snapshot date and dataset/record counts in the page, archive
  `manifest.json` identical to the repo, every archive file matching manifest
  sha256 and record count, plus the 193-assertion headless-Chromium UI check
  over HTTP (controls and labels, parent-agency roll-up, ARIA live region,
  theme emulation, embedded fonts, description search, freshness filter,
  escaping and search latency).
- **Status (1 Jan 2027):** live at https://data-gov-sg-mirror.vercel.app —
  Vercel project `data-gov-sg-mirror` in team `kytosyns-projects`, Git-linked
  to `Kytosyn/data-gov-sg-mirror`, production branch `master` (auto-deploys on
  push). `verify_deploy.py --local` and `verify_deploy.py --url
  https://data-gov-sg-mirror.vercel.app` both pass 15/15 (see the README
  Deploy section and `docs/ROADMAP.md` G5). There is no Vercel credential on
  this host; CLI deploys would need a link/token, Git pushes deploy by
  integration.

Commands: `python3 verify_deploy.py --local`; the live check is
`python3 verify_deploy.py --url https://data-gov-sg-mirror.vercel.app`; the
suite is `python3 -m unittest discover -s tests -t .`.

---

## 10. Known limits

- The catalogue archive is **metadata**, not dataset contents: only the four
  public-money datasets are archived row by row.
- The page is 7.5 MB uncompressed (≈1.7 MB gzipped): the whole catalogue
  including every dataset description and the embedded font subset lives in one
  file so it works offline; there is no data endpoint or lazy loading.
- Descriptions are whitespace-normalised in the embedded view; the verbatim
  text is in `catalogue.json`.
- No scheduler yet: a refresh happens when the [`REFRESH.md`](REFRESH.md)
  runbook is run (weekly recommended, monthly minimum). The drift pre-flight
  compares catalogue counts only, so dataset edits that keep `pages` and
  `totalRowCount` equal are caught by refreshing on the cadence, not by the
  pre-flight. No snapshot diff or change history tool yet (backlog); two
  snapshots can be compared with `diff` on `data/<date>/catalogue.json` by hand.
- Procurement categories are a keyword heuristic, not the publisher's taxonomy.
- Coverage dates are missing for much of the catalogue (see the README data
  quality findings); where a source leaves a date missing or unparseable the
  row keeps an empty date and drops out of date-filtered views.
- Values are not comparable across collections: contract awards are totals,
  SLA figures are monthly rent (`SGD/month`), budget lines are S$ millions
  scaled to SGD, and fiscal balance lines can be negative.
- See [`AUDIT.md`](AUDIT.md) for the data-quality evidence and
  [`ROADMAP.md`](ROADMAP.md) for what is planned.
