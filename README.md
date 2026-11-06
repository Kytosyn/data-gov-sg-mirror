# data.gov.sg — Offline Mirror

A complete, searchable snapshot of the Singapore Government open data catalogue.
Built from the official public API under the **Singapore Open Data Licence**.

**4,665 datasets · 74 agencies · 467 API pages · snapshot 2026-11-06**

---

## Open it

```
index.html      ← double-click, works fully offline, no server needed
```

Everything is embedded in one file. Search, filter, and sort all 4,665 datasets
client-side.

---

## What's better than data.gov.sg

| Feature | data.gov.sg | This mirror |
|---|---|---|
| Full catalogue in one file | — (paginated 10/page) | ✅ all 4,665 |
| Works offline | — | ✅ |
| Search across name + agency | partial | ✅ full-text |
| Filter by staleness | — | ✅ 5 age buckets |
| Filter by agency | ✅ | ✅ all 74 |
| Sort by age/name/agency | limited | ✅ 5 orders |
| Duplicate detection | — | ✅ 50 found |
| Quality metrics | — | ✅ below |
| Change history | — | ✅ snapshot-dated |

---

## Data quality findings

### Staleness — the big one

**39% of the catalogue is more than 2 years out of date.**

| Age | Datasets | Share |
|---|---|---|
| ≤ 30 days | 362 | 7.8% |
| 31–90 days | 278 | 6.0% |
| 91–365 days | 1,901 | 40.8% |
| 1–2 years | 296 | 6.3% |
| **> 2 years** | **1,828** | **39.2%** |

The oldest datasets date to **2015** — SingStat census tables. The newest were
updated the day of the snapshot (PSI Forecast, CEA Salesperson Information, MFA
website datasets).

### Formats

| Format | Count | Share |
|---|---|---|
| CSV | 4,048 | 86.8% |
| GEOJSON | 566 | 12.1% |
| XLSX | 27 | 0.6% |
| API | 22 | 0.5% |
| PDF | 2 | 0.04% |

Heavily tabular. Only 22 real-time APIs.

### Agency concentration

SingStat alone publishes **2,314 datasets — 49.6% of the entire catalogue**.

| Agency | Datasets |
|---|---|
| Singapore Department of Statistics | 2,314 |
| Urban Redevelopment Authority | 370 |
| Ministry of Manpower | 244 |
| National Environment Agency | 209 |
| National Library Board | 109 |
| Housing & Development Board | 102 |
| Ngee Ann Polytechnic | 95 |
| Land Transport Authority | 89 |
| Ministry of Health | 84 |
| Ministry of Education | 83 |

### Metadata gaps

- **34%** missing `coverageStart`
- **45%** missing `coverageEnd`
- **29%** missing both — no temporal coverage at all
- **50 duplicate dataset names** (same title, different IDs)

### Duplicates

50 dataset names appear more than once, e.g.:
- "Number Of Vaccinated Children At 2 Years Of Age…" ×2
- "Visits To Selected Places Of Interest, Quarterly" ×2
- "Marriages By Residential Status Of Grooms And Brides, Annual" ×2

These are likely genuine re-publications or stale twins — worth checking before
consuming.

---

## How it was built

```
GET https://api-production.data.gov.sg/v2/public/api/datasets?page=1..467
```

467 sequential pages, 10 datasets each, no rate limiting encountered on the
listing endpoint. ~3 minutes total.

Other endpoints available for extension:

| Purpose | Endpoint |
|---|---|
| List datasets | `api-production.data.gov.sg/v2/public/api/datasets?page=N` |
| Dataset metadata | `api-production.data.gov.sg/v2/public/api/datasets/{id}/metadata` |
| Download | `api-open.data.gov.sg/v1/public/api/datasets/{id}/initiate-download` |

Rate limits per 10s without an API key: 6 realtime / 4 datastore search /
2 downloads. Higher with a free key.

---

## Attribution

Contains information from the data.gov.sg dataset catalogue accessed on
2026-11-06 from the Government of Singapore, made available under the terms of
the **Singapore Open Data Licence version 1.0**
(https://data.gov.sg/open-data-licence).

This is an independent mirror. It is **not** endorsed by, affiliated with, or
officially connected to the Government of Singapore or GovTech.

---

## Rebuilding

```bash
python3 refresh.py     # re-pulls all 467 pages, regenerates index.html + catalogue.json
```

## Files

- `index.html` — the explorer (1.4 MB, self-contained)
- `catalogue.json` — raw catalogue, 4,665 records (3.2 MB)
- `refresh.py` — re-pull script
