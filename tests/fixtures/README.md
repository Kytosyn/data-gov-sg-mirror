# Recorded API fixtures

Small, offline copies of the data.gov.sg API responses the ingestion tests in
`tests/test_ingestion.py` replay. Nothing here touches the network: the tests
replace `refresh._request` with an in-memory router that serves these files and
records the URLs it was asked for.

Provenance: captured 1 Jan 2027 (SGT) from the public, key-less endpoints in
`sources.py`; no API key, account or credential is involved.

| File | Endpoint | Notes |
|---|---|---|
| `catalogue_page_1.json`, `catalogue_page_2.json` | `GET https://api-production.data.gov.sg/v2/public/api/datasets?page=N` | Dataset records are verbatim from the live page-1 capture (`pages`, `rowCount`, `totalRowCount` trimmed to 2 pages / 6 records so tests stay small; the live listing reported 563 pages / 5,628 records, 10 per page). Two of the six records carry `coverageStart`/`coverageEnd`. |
| `initiate_<key>.json` | `GET https://api-open.data.gov.sg/v1/public/api/datasets/{id}/initiate-download` | Shape of the recorded HTTP 201 response (`{"code":0,"data":{"message","url"},"errorMsg":""}`). The short-lived presigned S3 URL is **not** committed — `url` is replaced with a placeholder under `https://fixture.invalid/`. |
| `source_<key>.csv` | the presigned CSV URL | Verbatim header + first 3 rows of `data/2027-01-01/sources/<key>.csv` (GeBIZ rows cover all three award statuses, including `Awarded to No Suppliers`). |

`<key>` is one of `gebiz_procurement`, `sla_tender_results`,
`government_total_expenditure`, `government_fiscal_position`,
`government_operating_revenue`, `government_expenditure_by_type`,
`government_statutory_funds` (see `sources.py`). The three MOF budget-table
fixtures were added with `t_614f8573` (1 Jan 2027) from the same public
`initiate-download` path.

To re-record from the live API (needs network access and is subject to the
published 2-downloads-per-10-seconds rate limit), fetch the same URLs listed in
`sources.py`, keep `datasets` records verbatim, and replace any presigned URL
with a placeholder before committing. Never commit a presigned URL or API key.
