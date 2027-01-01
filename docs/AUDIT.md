# Audit — offline data.gov.sg mirror and public money sources

Date: 1 Jan 2027 (SGT) · Auditor: sg-gov-data · Card: `t_2cb33529` (MVP, stage 1/5)

Scope: the repo as it stood at commit `9ff5fea` (`docs/ROADMAP.md` on top of the
2026-11-06 snapshot, `4797de7`), re-verified against the live data.gov.sg API on
1 Jan 2027, plus a survey of public sources for contracts, tenders and budgets.

Method: every number below was recomputed from the repo files or fetched from the
public API during this audit (`build.py`, `refresh.py`, probe scripts). Nothing is
quoted from the README without re-checking it.

---

## A. Corrections to the roadmap

| Claim (source) | Verdict | Evidence |
|---|---|---|
| G1: "`catalogue.json` lacks `covStart`/`covEnd` that `index.html` embeds" | **Wrong** | `catalogue.json` carries `coverageStart` on 3,052 and `coverageEnd` on 2,543 of the 4,665 records (`""` on the rest). `index.html` embeds the same values renamed `covStart`/`covEnd`. The real part of G1 is only that no build script regenerated `index.html` from `catalogue.json`. |
| G2: live listing "now returns an `isDeprecated` field the snapshot does not carry" | Confirmed | Page 1 on 1 Jan 2027 carries `isDeprecated` on every record. The snapshot has no such field. |
| (implied) coverage dates need the per-dataset `/metadata` endpoint | **Wrong** | The live listing response also returns `coverageStart`/`coverageEnd` (7 of the 10 records on page 1 carry them). The listing endpoint alone is enough for a full rebuild; no `/metadata` calls are needed. |
| Snapshot has grown since 2026-11-06 | Confirmed + quantified | 4,665 → **5,628** datasets over 563 pages: **+982 added, −19 removed**. 158 records in the new snapshot are `isDeprecated: true`. |
| README: "29% missing both coverage dates" | **Wrong** | 1,610 of 4,665 = **34.5%** in the 2026-11-06 snapshot; 2,222 of 5,628 = **39.5%** in the 2027-01-01 snapshot. |
| README: "Change history — ✅ snapshot-dated" | **Still wrong** | No diff/history view exists in `index.html` and none is built in this stage. |
| README 2026-11-06 figures (formats, >2y 1,828, 50 duplicate names, SingStat 2,314) | Correct for that snapshot | Re-computed from the 2026-11-06 `catalogue.json` (kept in git history, `4797de7`). They no longer describe the 2027-01-01 snapshot — see B. |
| G8: default view truncates at 3,000 rows; no paging | Confirmed | `out.slice(0,3000)` with a text hint and no pager. |

Other repo facts confirmed: `index.html` was a 1.37 MB single file with a 1,009,404-character
embedded `DATA` payload; the agency dropdown and the format tag class were built by
`innerHTML` from raw API strings (`esc()` was used only for row name/agency).

---

## B. Snapshot 2027-01-01 (committed with this stage)

`data/2027-01-01/` — `catalogue.json` (5,628 records, 4,034,188 bytes),
`manifest.json`, and `sources/` (five CSVs, 4.65 MB).

| Metric | 2027-01-01 snapshot | (2026-11-06 for reference) |
|---|---|---|
| Datasets | **5,628** | 4,665 |
| Agencies (`managedByAgencyName`) | 74 | 74 |
| Listing pages | 563 | 467 |
| Status | `active` on all 5,628 | — |
| `isDeprecated: true` | **158** | field not published |
| Empty description | 554 | 535 |
| Duplicate dataset names | 54 names / 108 rows | 50 |
| Missing `coverageStart` | 2,225 (39.5%) | — |
| Missing `coverageEnd` | 2,761 (49.1%) | — |
| Missing both coverage dates | 2,222 (39.5%) | 1,610 (34.5%) |
| Oldest `lastUpdatedAt` | 2011-03-18 | 2015 |
| Newest `lastUpdatedAt` | 2027-01-01 (snapshot day) | snapshot day |

Staleness at the snapshot date (days from `lastUpdatedAt` to 2027-01-01):

| Age | Datasets | Share |
|---|---|---|
| ≤ 30 days | 449 | 8.0% |
| 31–90 days | 2,769 | 49.2% |
| 91–365 days | 719 | 12.8% |
| 1–2 years | 342 | 6.1% |
| > 2 years | 1,349 | 24.0% |

Formats: CSV 4,995 (88.8%) · GEOJSON 579 (10.3%) · XLSX 30 (0.5%) · API 22 (0.4%) · PDF 2 (0.04%).

Agency concentration: Singapore Department of Statistics 3,255 (57.8%), URA 372,
MOM 244, NEA 209, NLB 109, HDB 102, Ngee Ann Polytechnic 95, LTA 89, MOH 84, MOE 83.

Note: the >2-year share dropped from 39.2% to 24.0% because ~2,700 datasets were
updated in the 31–90 days before this snapshot — staleness moves with the snapshot
date and the refresh wave, so it must always be stated against a date.

---

## C. Sources beyond the catalogue: contracts, tenders, budgets

The mandate asks for contracts, tenders and budgets, not only catalogue metadata.
Five data.gov.sg datasets publish the actual **rows** for that: each is downloaded
through the public download API and archived whole (`data/<snapshot>/sources/*.csv`).

| Source key | data.gov.sg dataset | Publisher | Rows | Size | Coverage | Content |
|---|---|---|---|---|---|---|
| `gebiz_procurement` | Government Procurement via GeBIZ (`d_acde1106003906a75c3fa052592f2fcb`) | Ministry of Finance | 18,464 | 4.40 MB | 2021-04 → 2026-03 | All open government tenders since FY2021: tender no, description, agency, award date, award status, supplier, awarded amount (SGD) |
| `sla_tender_results` | SLA Tender and Bidding Results Information (`d_2057d332317dd0d045e392fe4e9aca57`) | Singapore Land Authority | 589 | 139 KB | 2004 → 2025 | State property rental tender results: location, uses, mode, dates, successful bidder, monthly award rent (SGD) |
| `sla_sale_sites` | SLA Sale Sites (`d_7a043a1e4dee8041cff62b2cdd152b03`) | Singapore Land Authority | 41 | 5.7 KB | 2002 → 2025 | State land sale results: location, type of development allowed, award date, successful tenderer, sale price (SGD); catalogue `lastUpdatedAt` 2026-06-29 |
| `government_total_expenditure` | Government Total Expenditure (`d_00f95040967791729d51bd7cd6af2355`) | Ministry of Finance | 1,200 | 89 KB | FY1997 → FY2026 | Expenditure by financial year × sector × ministry × type (Operating/Development), S$ millions, % of GDP |
| `government_fiscal_position` | Government Fiscal Position (`d_0f0800a6b2b4b391daffcd88b2cc97fd`) | Ministry of Finance | 360 | 24 KB | 1997 → 2026 | Revenue, expenditure and balance lines per year (Actual / Revised / Estimated), S$ millions, % of GDP |

### Download API (verified 1 Jan 2027)

```
GET https://api-open.data.gov.sg/v1/public/api/datasets/{dataset_id}/initiate-download
 -> 201 {"code":0,"data":{"message":"...","url":"https://s3.ap-southeast-1.amazonaws.com/...csv?X-Amz-..."}}
GET <that url> -> CSV bytes (short-lived presigned URL)
```

* `api-production.data.gov.sg/v2/.../initiate-download` does **not** exist (404).
* No key, account or payment is involved. The download endpoint rate-limits
  unkeyed callers harder than the published 2-per-10 s: `refresh.py` received
  **HTTP 429** on the first `initiate-download` even after a 3-minute pause, and
  again after a 6 s pause. Retrying with 8 s × attempt backoff succeeded every
  time. `refresh.py` now pauses 10 s between downloads and backs off 8 s × attempt.
* The listing endpoint showed no throttling: 563 pages in ~3 min 20 s, back to back.
* `datastore/search` is **not** available for any of these five datasets (404):
  they are file datasets, so the CSV download is the only way to get the rows.

### Not covered (deliberately)

GeBIZ's own tender portal (`gebiz.gov.sg`) and the Singapore Budget site
(`singaporebudget.gov.sg`) publish HTML/PDF only — no public API — and scraping
them needs a decision on terms and volume. They stay in the backlog for Eddy's call;
the five data.gov.sg datasets already give row-level tenders, awards, land sales and
budget lines under the Singapore Open Data Licence.

---

## D. Data quality and normalisation decisions

**GeBIZ procurement (18,464 rows).** No empty fields in any column.
Award status: `Awarded to Suppliers` 9,294 · `Awarded by Items` 7,845 ·
`Award by interface record` 686 · `Awarded to No Suppliers` 639. The last group is
tenders that closed without an award (supplier `Unknown`, amount `0`): normalised
to collection **tender**, value empty, note "No award". `award_date` is `d/m/yyyy`
(day first — proven: 11,684 rows have a first component > 12). Amounts are SGD,
0–1.81 bn; 4 awarded rows carry amount 0. Awards total **S$123.8 bn**, median
S$196,960, 4,476 awards ≥ S$1 M, 1,248 ≥ S$10 M. 6,151 distinct suppliers, 113
distinct agency strings (112 with award rows), e.g. "Ministry of Health-Ministry
Headquarter" and "Ministry of Health" both exist in the source.

**SLA tender results (589 rows).** Award value is `No Award` (50), `No Bidders`
(14), or a number that may contain thousands separators (`8,500`) — 521 numeric
rows. Value is **monthly rent for the first term** (unit `SGD/month`), not a total.
Dates appear in three shapes: `m/d/yyyy` (US order — proven: all 258 slash dates on
`award_date` have the second component > 12), `d m yyyy` and `d m yy` (day first).
`successful_bidder` is `na`/`NA` on 65 rows → normalised to empty.

**SLA sale sites (41 rows).** `location`, `type_of_development_allowed`,
`name_of_successful_tenderer_or_bidder` and `successful_tender_or_auction_price`
are filled on every row (no blanks, no `na`); `remark` is `na` on 29 rows,
`gross_floor_area` on 33 and `gross_plot_ratio` on 30. Dates are **`d/m/yyyy`
(day first)** — the opposite of the sibling SLA tender results: 35 of the 41
award dates have a first component > 12, and for all 30 rows that carry launch,
closing and award dates the day-first reading is the only one that orders them
launch ≤ closing ≤ award (month-first orders 0 of 30). The builder therefore
uses the day-first parser, not the month-first one that would blank 35 rows.
Sale prices are one-off SGD amounts (not rent): S$88,899.20 – S$172,515,000,
S$463.2 M in total; 14 of the 41 sites are Lorong Chencharu parcels for an
aquarium fish export centre (2010–2011). Published but not embedded: `date_of_launch`,
`date_of_tender_closing_or_auction`, `site_area`, `gross_floor_area`,
`gross_plot_ratio`, `remark` (see `ARCHITECTURE.md` §10).

**Government Total Expenditure (1,200 rows).** 30 financial years (1997–2026) ×
40 rows; Actual 1,120, Revised 40 (FY2025), Estimated 40 (FY2026); 4 sectors,
17 ministries, Operating/Development. FY is mapped to a date of `<FY>-04-01`
(Singapore financial year starts 1 April) for date filtering.

**Government Fiscal Position (360 rows).** 30 years × 12 lines: Revenue 2 lines,
Expenditure 6, Balance 4; Actual 336, Revised 12 (2025), Estimated 12 (2026);
calendar year mapped to `<year>-01-01`.

**Derived procurement category (heuristic, not official).** The source only has a
free-text tender description, so `category` is the first matching keyword group in
`build.py::CATEGORY_RULES`, else `Others`. Distribution over contract + tender rows:
Others 5,804 (31.4%), Construction & works 3,038, Facilities & estate 2,348,
IT & digital 2,238, Consultancy & professional 1,743, Goods & equipment 1,716,
Health & medical 730, Manpower & training 601, Transport & logistics 246.
SLA tenders carry category `State property` (what is being tendered) rather than a
keyword guess on the uses text. The classifier is deterministic and documented; it
is a business-development aid, not an official taxonomy.

**Budget line categories** are the source's own sector (`Social Development`,
`Government Administration`, `Economic Development`, `Security and External
Relations`) for expenditure rows and the source's `category` (`Revenue`,
`Expenditure`, `Balance`) for fiscal position rows.

**Value units.** All values are stored in SGD: contract award total, SLA monthly
rent (`SGD/month`), SLA sale price (`SGD`, one-off), budget line in SGD (source is
S$ millions × 1,000,000). Fiscal balance lines can be negative. Summing values
across collections is meaningless and the page does not do it.

---

## E. What this stage changes, and what is left

Done in the MVP stage (`t_2cb33529`):

* `sources.py` — source registry (catalogue + four money datasets, URLs, licence).
* `refresh.py` — one command fetches everything into `data/<date>/`, writes
  `manifest.json` (counts, sha256, no timestamps) and rebuilds `index.html`.
  Verified byte-identical on two consecutive live runs 4 minutes apart.
* `build.py` — deterministic snapshot → `index.html` builder, plus `--check`.
* `templates/explorer.html` — unified archive explorer: datasets + contract awards +
  tenders + budget lines in one searchable table with agency, category, date-range
  and SGD value filters, sorting and paging (no 3,000-row cutoff).
* `data/2027-01-01/` — refreshed snapshot (5,628 datasets) + four source CSVs.
* `docs/AUDIT.md` (this file), corrected `README.md` and `docs/ROADMAP.md`.

Left for later stages: tests (stage 2), Vercel deploy (stage 3), README data
dictionary / ARCHITECTURE.md / LICENSE+NOTICE (stage 4), design-system + a11y pass
and the remaining P1 hardening (stage 5), scheduled refresh + snapshot diff and any
GeBIZ/budget-site scraping (backlog, needs Eddy).
