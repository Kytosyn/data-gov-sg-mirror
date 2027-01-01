# SG Government Data Archive — offline mirror

A searchable, self-contained snapshot of Singapore government public data: the
data.gov.sg dataset catalogue plus row-level **contract awards, tenders and budget
lines**. Built from the official public APIs under the **Singapore Open Data
Licence**.

**5,628 datasets · 17,825 contract awards · 1,228 tenders · 1,560 budget lines · snapshot 2027-01-01**

---

## Open it

```
index.html      ← double-click, works fully offline, no server needed
```

Live site: **https://data-gov-sg-mirror.vercel.app** — see [Deploy](#deploy) for
the Vercel project, deploy commands and verification.

One file, 26,241 records. 7.5 MB, 1.7 MB gzipped. Search everything at once —
title, agency, category, supplier, reference, note and the dataset
**description** — filter by collection, agency, category, dataset freshness,
date range and SGD value, sort, and page through all of it.

| Collection | Records | Source (data.gov.sg dataset) | Publisher | What a row is |
|---|---|---|---|---|
| Datasets | 5,628 | catalogue listing API | 74 agencies | one data.gov.sg dataset: agency, format, last update, coverage dates, deprecated flag |
| Contract awards | 17,825 | [Government Procurement via GeBIZ](https://data.gov.sg/datasets/d_acde1106003906a75c3fa052592f2fcb/view) | Ministry of Finance | awarded tender line: agency, supplier, award date, awarded amount (SGD), tender reference |
| Tenders | 1,228 | GeBIZ no-award rows (639) + [SLA Tender and Bidding Results Information](https://data.gov.sg/datasets/d_2057d332317dd0d045e392fe4e9aca57/view) (589) | MOF / SLA | tenders that closed without an award; state property tender results with successful bidder and monthly rent |
| Budget lines | 1,560 | [Government Total Expenditure](https://data.gov.sg/datasets/d_00f95040967791729d51bd7cd6af2355/view) (1,200) + [Government Fiscal Position](https://data.gov.sg/datasets/d_0f0800a6b2b4b391daffcd88b2cc97fd/view) (360) | Ministry of Finance | expenditure by FY / ministry / type, and revenue, expenditure and balance lines |

Filters: collection, agency (150 distinct), category (22 distinct), dataset
freshness (5 age buckets), date from/to, minimum/maximum SGD value. Sorts:
newest, oldest, value high→low, value low→high, title, agency.

---

## Shareable links

The view — filters, sort and page — is mirrored into the URL hash, so a
colleague opening a copied address sees exactly what you were looking at:

```
index.html#q=lta&kind=contract&dfrom=2025-01-01&sort=value-desc
index.html#kind=dataset&agency=Singapore%20Department%20of%20Statistics&page=1
```

- The hash (`location.hash`) is URL-encoded `key=value` pairs joined with `&`,
  in this order: `q`, `kind`, `agency`, `cat`, `fresh`, `dfrom`, `dto`, `vmin`,
  `vmax`, `sort`, `page`.
- Empty and default values are left out (empty `q`/`kind`, `sort=date-desc`,
  `page=0`), so the default view has no hash at all and the bare URL stays
  clean.
- Typing in a filter or changing the sort rewrites the hash in place
  (`history.replaceState`, so typing never piles up history entries) and starts
  again at page 1. Prev/Next add one history entry (`history.pushState`), so
  Back walks the pages; reload keeps the view.
- Opening a hand-edited hash follows the same rules: unknown keys are ignored,
  an unknown `sort` falls back to `date-desc`, a `kind`, `agency`, `cat` or
  `fresh` outside the page's options is ignored, dates must be `YYYY-MM-DD`,
  non-numeric or negative `vmin`/`vmax`/`page` are treated as unset (never
  `NaN`), and a `page` past the last page clamps to the last page.
- The full contract is in
  [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#62-shareable-links-the-url-hash-contract)
  and pinned by `tests/test_hash_state.py` plus the headless-browser `hash`
  mode of `tests/ui_browser_check.mjs`.

---

## Search

One search box covers all four collections at once. Every whitespace-separated
term must match (case-insensitive substring) anywhere in `title`, `agency`,
`category`, `party`, `ref`, `note` or the dataset `description` (see the
[data dictionary](#data-dictionary)); the filters narrow the result further.

### Agency acronyms

Business-development shorthand is understood too: a query that is a single
agency acronym resolves to that agency's rows instead of substring-matching the
row text. `pub` returns the 762 Public Utilities Board rows (not the 2,369 rows
where the substring "pub" turns up, mostly inside "public"), `lta` the 807 Land
Transport Authority rows (not the 3,675 that mention "lta"), `hdb` 1,268 Housing
and Development Board rows, `astar` 937 Agency for Science, Technology and
Research rows and `moh` all 444 Ministry of Health-Ministry Headquarter rows.

- **Token-level and exact, never substring.** The query token is lower-cased and
  punctuation (`*`, `.`, `-`) and spaces are stripped, so `MOH`, `moh.` and `Moh`
  resolve identically, and `A*STAR` / `a star` behave like `astar`.
- **A single-acronym query restricts** the result to that agency and shows a
  short notice in the result status line — `Agency: Public Utilities Board
  (PUB)` — plain text via `textContent` in a polite `aria-live` status element
  (`#aliasnote`); the next keystroke clears it because the query is no longer
  an acronym.
- **Multi-token queries stay ANDed**: in `nea cleaning` the acronym term
  restricts to the National Environment Agency and `cleaning` is still a
  substring match. The notice is reserved for single-acronym queries.
- **Everything else is unchanged**: a query that is not an acronym key keeps
  the plain substring search, so `cleaning` still returns the same 184 rows.

The alias table is `AGENCY_ALIASES` in [`build.py`](build.py), embedded into the
page payload as `const ALIAS` (no new dependency). It is curated by hand, never
derived: every target is an exact agency string that exists in the snapshot —
the ministry's own headquarter string where the snapshot uses one, otherwise the
agency string carrying most of that agency's rows. Named sub-units (divisions,
schools, councils) are separate agency strings and stay reachable through the
Agency filter. `tests/test_aliases.py` asserts the targets exist in the
snapshot.

| Acronym | Snapshot agency string |
|---|---|
| ACRA | Accounting and Corporate Regulatory Authority |
| AGC | Attorney-General's Chambers |
| A*STAR | Agency for Science, Technology and Research |
| BCA | Building and Construction Authority |
| CAAS | Civil Aviation Authority of Singapore |
| CCCS | Competition and Consumer Commission of Singapore (CCCS) |
| CPF | Central Provident Fund Board |
| DSTA | Defence Science and Technology Agency |
| EDB | Economic Development Board |
| EMA | Energy Market Authority of Singapore |
| GovTech | Government Technology Agency  (GovTech) |
| GRA | Gambling Regulatory Authority of Singapore (GRA) |
| HDB | Housing and Development Board |
| HPB | Health Promotion Board |
| HSA | Health Sciences Authority |
| HTX | Home Team Science and Technology Agency |
| IMDA | Info-communications Media Development Authority |
| IPOS | Intellectual Property Office of Singapore |
| IRAS | Inland Revenue Authority of Singapore |
| ITE | Institute of Technical Education |
| JTC | Jurong Town Corporation |
| LTA | Land Transport Authority |
| MAS | Monetary Authority of Singapore |
| MCCY | Ministry of Culture, Community and Youth - Ministry Headquarter |
| MDDI | Ministry of Digital Development and Information |
| MFA | Ministry of Foreign Affairs |
| MHA | Ministry of Home Affairs - Ministry Headquarter 1 |
| MINDEF | Ministry of Defence |
| MINLAW | Ministry of Law-Ministry Headquarter |
| MND | Ministry of National Development-Ministry Headquarter |
| MOE | Ministry of Education |
| MOF | Ministry of Finance |
| MOH | Ministry of Health-Ministry Headquarter |
| MOM | Ministry of Manpower |
| MOT | Ministry of Transport - Ministry Headquarter |
| MPA | Maritime and Port Authority of Singapore |
| MSF | Ministry of Social and Family Development - Ministry Headquarter |
| MTI | Ministry of Trade & Industry-Ministry Headquarter |
| NEA | National Environment Agency |
| NHB | National Heritage Board |
| NLB | National Library Board |
| NPB | National Parks Board |
| NUS | National University of Singapore |
| PMO | Prime Minister's Office-Ministry Headquarter |
| PUB | Public Utilities Board |
| SFA | Singapore Food Agency |
| SLA | Singapore Land Authority |
| SPF | Singapore Police Force |
| SSG | SkillsFuture Singapore |
| STB | Singapore Tourism Board |
| URA | Urban Redevelopment Authority |
| WSG | Workforce Singapore |
| YRS | Yellow Ribbon Singapore |

---

## What's better than data.gov.sg

| Feature | data.gov.sg | This archive |
|---|---|---|
| Full catalogue in one file | — (paginated 10/page) | ✅ all 5,628 |
| Works offline | — | ✅ |
| Contracts, tenders and budgets in the same search | spread over separate datasets | ✅ 20,613 rows |
| Filter contracts by agency / category / date / SGD value | — | ✅ |
| Search across every collection at once | — | ✅ |
| Search dataset descriptions | — | ✅ descriptions embedded, shown under the title and searched |
| Search agency acronyms | — | ✅ `MOH`, `HDB`, `A*STAR`, `PUB` resolve to the agency's rows |
| Filter by staleness | — | ✅ freshness filter, 5 age buckets |
| Duplicate detection | — | ✅ 54 names found |
| Deprecated datasets flagged | API field only | ✅ shown on the row |
| Shareable deep links | — | ✅ filters, sort and page live in the URL hash |
| Change history / snapshot diff | — | ❌ not yet (backlog) |

---

## Data dictionary

Two row shapes share one table. The **Field** column is the canonical name; the
raw archive files in `data/2027-01-01/` keep the publisher's field names, and
the explorer embeds each row compactly in `index.html` (see
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the pipeline).

**Agency acronyms.** Acronyms are not a column: they are resolved through the
alias table `AGENCY_ALIASES` in [`build.py`](build.py), embedded in the page
payload as `const ALIAS` (key → `[acronym, agency strings]`). A query token that
is an alias key matches a row when the row's `agency` field is one of the
alias's exact `agency` strings — see [Agency acronyms](#search) and
`tests/test_aliases.py`.

### Dataset rows (5,628 — one per data.gov.sg dataset)

| Field | Raw `catalogue.json` | Explorer (`D` row) | Type | Meaning |
|---|---|---|---|---|
| `dataset_id` | `datasetId` | position 0, shown as the title link and searched as `ref` | string | data.gov.sg dataset id (`d_…`) |
| `name` | `name` | position 1 (`title`) | string | dataset title |
| `agency` | `managedByAgencyName` | position 2, index into `AG` | string | publishing agency (74 in this snapshot) |
| `format` | `format` | position 3, index into `CAT` (the dataset's category) | enum | `CSV`, `GEOJSON`, `XLSX`, `API` or `PDF` |
| `updated` | `lastUpdatedAt` | position 4 (`date`) | ISO 8601 timestamp | last update reported by data.gov.sg |
| `age` | — (derived) | position 5 | integer days or blank | snapshot date − `updated` date; drives the age badge and the staleness buckets |
| `coverage_start` | `coverageStart` | position 6 (`covStart`) | date string, may be empty | start of the dataset's temporal coverage |
| `coverage_end` | `coverageEnd` | position 7 (`covEnd`) | date string, may be empty | end of the dataset's temporal coverage |
| `description` | `description` | position 9 (`desc`), shown under the title and searched | string, may be empty | free-text description, whitespace-normalised for the embedded view (the verbatim text stays in `catalogue.json`) |
| `deprecated` | `isDeprecated` | position 8 | boolean | flagged deprecated by data.gov.sg; shown as a `deprecated` badge |
| `created_at` | `createdAt` | not embedded | ISO 8601 timestamp | dataset creation time as published |
| `status` | `status` | not embedded | string | dataset status as published (`active` for all 5,628) |

Explorer `D` row, in fixed order: `id`, `name`, `agency`, `category`, `updated`, `age`, `covStart`, `covEnd`, `deprecated`, `description`.

### Contract, tender and budget rows (20,613)

The four sources are archived verbatim in `data/2027-01-01/sources/` and
normalised into one shape (rules in `build.py`, details in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §5).

| Field | Explorer (`R` row) | Type | Meaning |
|---|---|---|---|
| `kind` | position 0, index into `KINDS` (the Collection badge) | enum | `contract`, `tender` or `budget` |
| `title` | position 1 (Title) | string | GeBIZ: the tender description. SLA: `<location> — <uses>`. Expenditure: `<ministry>: <type> expenditure, FY<year> (<basis>)`. Fiscal: `<item>: <category>, <year> (<basis>)` |
| `agency` | position 2, index into `AG` | string | GeBIZ: agency as published. SLA: Singapore Land Authority. Budget: Ministry of Finance |
| `category` | position 3, index into `CAT` | string | GeBIZ: keyword classifier result (`Others`, `Construction & works`, …). SLA: `State property`. Expenditure: the source `sector`. Fiscal: the source `category` |
| `date` | position 4 | ISO date or blank | GeBIZ award date (`d/m/yyyy` → ISO). SLA award or closing date. Expenditure: FY start `<FY>-04-01`. Fiscal: `<year>-01-01` |
| `value` | position 5 | number or blank | SGD: awarded amount (`contract`), monthly rent (`SGD/month`), budget line (S$ millions × 1,000,000). Blank for no-award tenders and non-numeric SLA values |
| `unit` | position 6, index into `UNITS` | enum | `SGD` or `SGD/month` (rendered as `SGD` or `/mo`) |
| `party` | position 7 | string | GeBIZ: awarded supplier. SLA: successful bidder. Blank for budget rows |
| `ref` | position 8 | string | GeBIZ: tender number. Blank for SLA and budget rows |
| `note` | position 9, index into `NOTE` | string | GeBIZ: award status (or `No award`). SLA: mode of allocation. Expenditure: `FY<year> <basis>`. Fiscal: `<year> <basis>` |

Explorer `R` row, in fixed order: `kind`, `title`, `agency`, `category`, `date`, `value`, `unit`, `party`, `ref`, `note`.

Value units differ per collection and must not be summed across them: contract
awards are totals, SLA figures are monthly rent, budget lines are S$ millions
scaled to SGD, and fiscal balance lines can be negative.

---

## Data quality findings (snapshot 2027-01-01)

All figures below are computed from `data/2027-01-01/`; the full audit, including
the 2026-11-06 comparison and data-quality notes per source, is in
[`docs/AUDIT.md`](docs/AUDIT.md).

### Catalogue staleness — at the snapshot date

**24% of the catalogue is more than 2 years out of date** (it was 39% in the
2026-11-06 snapshot; ~2,700 datasets were updated in the 31–90 days before this
snapshot, so the share moves with the snapshot date).

| Age | Datasets | Share |
|---|---|---|
| ≤ 30 days | 449 | 8.0% |
| 31–90 days | 2,769 | 49.2% |
| 91–365 days | 719 | 12.8% |
| 1–2 years | 342 | 6.1% |
| **> 2 years** | **1,349** | **24.0%** |

Oldest dataset: updated 2011-03-18. Newest: updated on the snapshot day, 2027-01-01.

### Formats

| Format | Count | Share |
|---|---|---|
| CSV | 4,995 | 88.8% |
| GEOJSON | 579 | 10.3% |
| XLSX | 30 | 0.5% |
| API | 22 | 0.4% |
| PDF | 2 | 0.04% |

### Agency concentration

Singapore Department of Statistics publishes **3,255 datasets — 57.8% of the
catalogue**.

| Agency | Datasets |
|---|---|
| Singapore Department of Statistics | 3,255 |
| Urban Redevelopment Authority | 372 |
| Ministry of Manpower | 244 |
| National Environment Agency | 209 |
| National Library Board | 109 |
| Housing & Development Board | 102 |
| Ngee Ann Polytechnic | 95 |
| Land Transport Authority | 89 |
| Ministry of Health | 84 |
| Ministry of Education | 83 |

### Metadata gaps

- **39.5%** missing `coverageStart` (2,225)
- **49.1%** missing `coverageEnd` (2,761)
- **39.5%** missing both — no temporal coverage at all (2,222)
- **54 duplicate dataset names** (108 rows)
- **554** records with an empty description
- **158** records flagged `isDeprecated: true` (shown as a badge in the explorer)

### Contracts, tenders and budgets — what the rows say

- **17,825 award lines** in the GeBIZ procurement dataset (FY2021 → 2026) total
  **S$123.8 bn**; median award S$196,960; **4,476** awards of S$1 M or more,
  **1,248** of S$10 M or more; **6,151** distinct suppliers.
  Top agencies by awarded value: Land Transport Authority S$34.8 bn, Housing &
  Development Board S$33.4 bn, Ministry of Health S$10.4 bn.
- **639** GeBIZ tenders closed with no award (row kept as a tender, no value).
- **589** SLA state-property tender results (2004 → 2025); 521 carry a numeric
  **monthly** rent (unit `SGD/month`), the rest read `No Award` / `No Bidders`.
- **1,560 budget lines**: Government Total Expenditure 1997–2026 (Actual,
  Revised for FY2025, Estimated for FY2026) by sector, ministry and Operating /
  Development; Government Fiscal Position 1997–2026 (Revenue, Expenditure,
  Balance lines).
- Contract and tender **categories are derived** from the tender description with a
  keyword classifier (documented in `build.py::CATEGORY_RULES`): Others 5,804
  (31.4%), Construction & works 3,038, Facilities & estate 2,348, IT & digital
  2,238, Consultancy & professional 1,743, Goods & equipment 1,716, Health &
  medical 730, Manpower & training 601, Transport & logistics 246; SLA tenders are
  categorised `State property`.

---

## How it was built

```
GET https://api-production.data.gov.sg/v2/public/api/datasets?page=1..563   -> catalogue (10/page)
GET https://api-open.data.gov.sg/v1/public/api/datasets/{id}/initiate-download -> presigned CSV url
```

563 listing pages take ~3 min 20 s with no throttling. The download endpoint
rate-limits unkeyed callers (HTTP 429): `refresh.py` pauses 10 s between downloads
and backs off 8 s × attempt. No API key, account or payment is used.

---

## Rebuilding

```bash
python3 refresh.py          # fetch today's snapshot (SGT) into data/<date>/, rebuild index.html
python3 refresh.py --date 2027-01-01
python3 build.py            # no network: rebuild index.html from the latest snapshot
python3 build.py --check    # exit 1 if index.html does not match a fresh build
python3 sync_design.py      # refresh templates/kytosyn/ from the shared design system
python3 sync_design.py --check   # copies match templates/kytosyn/MANIFEST.json
```

`build.py` is deterministic: the same snapshot directory always produces the same
`index.html` bytes. Re-running `refresh.py` on unchanged upstream data reproduces
the same `catalogue.json`, source CSVs, `manifest.json` and `index.html`
(verified on two consecutive live runs on 1 Jan 2027).

**Refresh cadence.** Snapshots are taken on demand — there is no scheduler yet
(backlog). `refresh.py` names each snapshot with the date it was fetched (today
in Asia/Singapore, or `--date`); every snapshot stays under `data/` and the
explorer is always built from the latest. The pipeline, snapshot layout and API
rate limits are documented in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Design, theme and accessibility

The explorer uses the **Kytosyn design system v1.3.0**, copied verbatim into
`templates/kytosyn/` (`tokens.css`, `kytosyn-components.css`, `tokens.json`, the
five WOFF2 font faces and a sha256 `MANIFEST.json`; refreshed with
`python3 sync_design.py`, never hand-edited). `build.py` inlines the tokens
(the fonts become `data:` URIs), the shared components and the product layer
`templates/explorer.css` — page furniture only, with no colour literals — into
the single `<style>` block of `index.html`.

- **Theme**: dark is the default; light follows the device setting
  (`prefers-color-scheme: light`). There is no manual toggle.
- **Controls**: every input and select has a visible `<label>`; the result count
  is an `aria-live="polite"` status region; the table has a caption and scoped
  column headers; focus is visible (2 px focus ring); reduced-motion and 44 px
  touch targets are respected.
- **Contrast**: text pairs ≥ 4.5:1, control borders and focus rings ≥ 3:1, and
  badge text on its translucent soft fill ≥ 4.5:1 — measured in both themes
  over the page background, card surface and row-hover surface.
- **Data freshness**: every dataset row carries an age badge whose tooltip
  states the update date and the snapshot date; a freshness strip in the header
  shows the five bucket counts (≤ 30 days, 31–90 days, 91–365 days, 1–2 years,
  > 2 years); the **Dataset freshness** filter narrows to one bucket.
- **Escaping**: dataset-derived strings (agency and category option lists, the
  format tag, descriptions, coverage dates, titles) are HTML-escaped or mapped
  through a fixed lookup; option lists are built with `textContent`.
- **Metadata**: `theme-color` `#0c0f12`, an inline SVG favicon, description and
  Open Graph tags.

The checks are in `tests/test_polish.py` and in the headless-browser run
(`tests/ui_browser_check.mjs`, which emulates `prefers-color-scheme`,
confirms the embedded fonts load and times search).

---

## Deploy

The site is a static tree for Vercel (team **kytosyns-projects**, free plan, no
paid add-ons). `vercel.json` pins the project to static output with no build
step — `framework: null`, empty `buildCommand` and `installCommand`,
`outputDirectory: "."` — and `.vercelignore` limits the upload to `index.html`,
the dated `data/` archive, `README.md`, `NOTICE`, `LICENSE` and the Vercel
config (tests, docs, templates and Python sources stay in Git only), so the
attribution and licence travel with the deployed site. Every response carries
`Cache-Control: public, max-age=0, must-revalidate`, so a new snapshot is
visible as soon as a deployment lands.

The Vercel project **data-gov-sg-mirror** (team `kytosyns-projects`, free plan,
`prj_CCGvgRF0XFm1zLNSyzc5ngD5qUzH`) is linked to `Kytosyn/data-gov-sg-mirror`
with framework preset **Other**, root directory `.`, and empty build and install
commands (the committed `vercel.json` says the same). The project's production
branch is `master`, so the Vercel GitHub integration deploys every push there;
the production URL is **https://data-gov-sg-mirror.vercel.app**. A checkout can
also deploy from the CLI:

```bash
npx vercel link --scope kytosyns-projects --project data-gov-sg-mirror
npx vercel deploy --prod
```

Redeploy after a data refresh: `python3 refresh.py` writes `data/<date>/` and
rebuilds `index.html`; commit both and push — the new snapshot replaces the live
page.

Verify a deployment. `--local` stages the upload set (the files
`.vercelignore` leaves) and serves it on 127.0.0.1, so the same checks run
without any Vercel access:

```bash
python3 verify_deploy.py --local                              # staged upload set over HTTP
python3 verify_deploy.py --url https://data-gov-sg-mirror.vercel.app   # live deployment
python3 verify_deploy.py --local --no-browser                 # skip the Chromium check
```

Both modes assert HTTP 200, a served page byte-identical to the repo
`index.html`, the snapshot date and dataset/record counts in the page matching
the repo, and every archive file under `/data/<snapshot>/` matching
`manifest.json` (sha256 and record count); the headless-Chromium check then
searches, filters, sorts and pages the served page (180 assertions: controls
and labels, ARIA live region, theme emulation, embedded fonts, description
search, freshness filter, escaping and search latency).

**Status (1 Jan 2027):** live at https://data-gov-sg-mirror.vercel.app, deployed
by Vercel from `master` at commit `d5584f9`. `python3 verify_deploy.py --local`
passes 15/15, and the post-deploy check
`python3 verify_deploy.py --url https://data-gov-sg-mirror.vercel.app` passes
**15/15** (0 failed, 0 skipped) against production: HTTP 200, the served page is
byte-identical to the repo `index.html` (sha256 `0c82c7d2…6357d57`, 7,461,531
bytes), snapshot `2027-01-01` with 5,628 datasets / 17,825 contracts / 1,228
tenders / 1,560 budget lines, the archive `manifest.json` and all five archive
files match `manifest.json` sha256 and record counts, and 180 headless-Chromium
assertions pass.

---

## Tests

```bash
python3 -m unittest discover -s tests -t .    # whole suite, offline, non-zero on failure
```

Stdlib `unittest` only — no network, no extra packages. The suite runs against
the committed snapshot and the recorded API fixtures in `tests/fixtures/api/`:

- `tests/test_ingestion.py` — the fetch path (`refresh.py`) against recorded
  data.gov.sg responses: pagination, canonical catalogue JSON, initiate-download
  and CSV fetch, retry/backoff, atomic writes, all-or-nothing snapshot updates,
  manifest hashes, byte-identical re-runs.
- `tests/test_snapshots.py` — the committed snapshot: manifest sha256/counts,
  catalogue schema, counts, age buckets, formats, record schema, `build.py`
  determinism (byte-identical `index.html`, `--check`), embedded payload.
- `tests/test_build.py` — date and number parsing, the keyword category
  classifier, normalisation per source, payload encoding, escaping of hostile
  data strings (`<>&"`, `</script>`).
- `tests/test_readme.py` — every figure quoted in this README is recomputed from
  `data/2027-01-01/` and compared.
- `tests/test_ui.py` — loads `index.html` in headless Chromium (driven by
  `tests/ui_browser_check.mjs` over the DevTools Protocol using Node's built-in
  WebSocket, no npm packages) and exercises search, every filter (including
  freshness), sorting, paging, the empty state, labels/ARIA, theme emulation,
  embedded fonts, search latency and a hostile-strings fixture (name, agency,
  format tag, description, records) that must render escaped; its `hash` mode
  covers the shareable-link contract (typing, reload, literal hash URLs, Next
  and Back, validation). Skipped with a clear message if Node or Chromium is
  not installed.
- `tests/test_hash_state.py` — the URL-hash contract: the hash keys and their
  order, omission of empty/default values (`sort=date-desc`, `page=0`),
  `replaceState` on filter/sort input and `pushState` on paging,
  `hashchange`/`popstate` restore, the validation rules and the README /
  ARCHITECTURE documentation of all of it.
- `tests/test_aliases.py` — the agency acronym alias table: every target is a
  snapshot agency string that carries rows, keys are lower-case, sorted and
  deduplicated, `MOH` / `moh.` / `Moh` resolve identically to the 444 Ministry
  of Health rows, non-alias queries keep the substring counts (`cleaning`
  184), the notice is plain text in a polite `aria-live` status element, and
  README / ARCHITECTURE document the table.
- `tests/test_polish.py` — the stage-5 acceptance checks: design-system copies
  against the sha256 manifest, WOFF2-only fonts embedded as data URIs, zero
  colour literals in the product stylesheet, every `var(--kyt-*)` and `kyt-*`
  class defined, `prefers-color-scheme` light/dark with no toggle, WCAG 2.2
  contrast including badge text on translucent fills, labels/ARIA/focus, and
  the escaping hardening (options via `textContent`, fixed format-tag lookup).
- `tests/test_deploy.py` — `vercel.json` is a static no-build config,
  `.vercelignore` leaves exactly the explorer + archive upload set, and
  `verify_deploy.py` passes against that set served over HTTP locally (and
  fails on a stale page or a corrupt archive file); the browser check runs
  against the HTTP origin too. Skipped browser part when Node or Chromium is
  missing.
- `tests/test_docs.py` — the documentation matches the repository: `LICENSE`
  carries the Singapore Open Data Licence v1.0 text, `NOTICE` carries the
  attribution notice, every archived source (id, publisher, file, record count)
  and the independence disclaimer; `docs/ARCHITECTURE.md` covers every source,
  endpoint, snapshot file, the explorer's page size, sort/filter controls and
  rate-limit setting the code implements; this README's data dictionary covers
  every field, in the same order the builder emits; every relative Markdown
  link resolves; the README names the live deployment URL and documents
  `verify_deploy.py --url https://data-gov-sg-mirror.vercel.app` as the
  post-deploy check.

---

## Files

- `index.html` — the explorer (7.5 MB, self-contained, built from the snapshot)
- `build.py` — deterministic snapshot → `index.html` builder (`--check` mode)
- `refresh.py` — fetches the catalogue + four source datasets into `data/<date>/`, then builds
- `sources.py` — the source registry (dataset ids, publishers, endpoints)
- `templates/explorer.html` — page template (markup + JS) the builder fills in
- `templates/explorer.css` — product stylesheet: page furniture only, no colour literals
- `templates/kytosyn/` — verbatim copies of the Kytosyn design system (`tokens.css`,
  `kytosyn-components.css`, `tokens.json`, WOFF2 fonts, `MANIFEST.json`)
- `sync_design.py` — copies the shared design system into `templates/kytosyn/`
  (`--check`, `--verify-src`)
- `data/2027-01-01/` — the committed snapshot: `catalogue.json` (5,628 records),
  `manifest.json` (counts and sha256 per file), and `sources/` with
  `gebiz_procurement.csv`, `sla_tender_results.csv`,
  `government_total_expenditure.csv` and `government_fiscal_position.csv`
  (verbatim downloads)
- `tests/` — offline test suite, `tests/fixtures/api/` recorded API fixtures and
  `tests/ui_browser_check.mjs` headless-browser driver
- `vercel.json`, `.vercelignore` — static Vercel config (no build step) and the
  list of files kept out of the deployment
- `verify_deploy.py` — deploy verification: the explorer page, its embedded
  counts and the archive, against a live URL (`--url`) or a locally served copy
  of the upload set (`--local`)
- `docs/AUDIT.md` — audit of the mirror and of the available sources
- `docs/ARCHITECTURE.md` — sources and endpoints, pipeline, snapshot layout,
  refresh cadence, API limits, search features, deploy notes
- `docs/ROADMAP.md` — gaps and stage acceptance checks
- `LICENSE` — Singapore Open Data Licence version 1.0 (governing the archived
  Government of Singapore datasets) and the scope of this file
- `NOTICE` — attribution notice, archived datasets with ids and record counts,
  derived-data note and the independence disclaimer

---

## Attribution

Contains information from data.gov.sg datasets accessed on 2027-01-01 from the
Government of Singapore, made available under the terms of the **Singapore Open
Data Licence version 1.0** (https://data.gov.sg/open-data-licence).

This is an independent archive. It is **not** endorsed by, affiliated with, or
officially connected to the Government of Singapore or GovTech.

The full notice, with every dataset id and publisher, is in
[`NOTICE`](NOTICE); the licence text is in [`LICENSE`](LICENSE).
