"""Source registry: every public source the archive is built from.

All sources are published by the Government of Singapore on data.gov.sg and are
covered by the Singapore Open Data Licence v1.0. Only the public, key-less API is
used; no account, key or payment is required.

Catalogue (dataset metadata)
    GET https://api-production.data.gov.sg/v2/public/api/datasets?page=<n>
    Ten dataset records per page; `data.pages` gives the last page.

Dataset file download (used for the contracts / tenders / budgets sources)
    1. GET https://api-open.data.gov.sg/v1/public/api/datasets/<id>/initiate-download
       -> {"data": {"url": "<short-lived presigned S3 CSV url>"}}
    2. GET that url -> the CSV bytes.
    Rate limit published by data.gov.sg (no API key): 2 downloads / 10 s.
"""

API_BASE = "https://api-production.data.gov.sg/v2/public/api"
CATALOGUE_PAGE_URL = API_BASE + "/datasets?page={page}"
DOWNLOAD_INITIATE_URL = (
    "https://api-open.data.gov.sg/v1/public/api/datasets/{dataset_id}/initiate-download"
)
DATASET_PAGE_URL = "https://data.gov.sg/datasets/{dataset_id}/view"

# key -> csv file name inside data/<snapshot>/sources/
SOURCES = [
    {
        "key": "gebiz_procurement",
        "dataset_id": "d_acde1106003906a75c3fa052592f2fcb",
        "title": "Government Procurement via GeBIZ",
        "publisher": "Ministry of Finance",
        "file": "gebiz_procurement.csv",
        "role": "Government tenders and contract awards since FY2021 (agency, supplier, award date, awarded amount).",
    },
    {
        "key": "sla_tender_results",
        "dataset_id": "d_2057d332317dd0d045e392fe4e9aca57",
        "title": "SLA Tender and Bidding Results Information",
        "publisher": "Singapore Land Authority",
        "file": "sla_tender_results.csv",
        "role": "State property tender and bidding results from 2004 (location, use, award date, successful bidder, monthly rent).",
    },
    {
        "key": "sla_sale_sites",
        "dataset_id": "d_7a043a1e4dee8041cff62b2cdd152b03",
        "title": "SLA Sale Sites",
        "publisher": "Singapore Land Authority",
        "file": "sla_sale_sites.csv",
        "role": "State land sale results (location, allowed development, award date, successful tenderer, sale price).",
    },
    {
        "key": "government_total_expenditure",
        "dataset_id": "d_00f95040967791729d51bd7cd6af2355",
        "title": "Government Total Expenditure",
        "publisher": "Ministry of Finance",
        "file": "government_total_expenditure.csv",
        "role": "Budget: total expenditure by financial year, sector, ministry and type (operating / development).",
    },
    {
        "key": "government_fiscal_position",
        "dataset_id": "d_0f0800a6b2b4b391daffcd88b2cc97fd",
        "title": "Government Fiscal Position",
        "publisher": "Ministry of Finance",
        "file": "government_fiscal_position.csv",
        "role": "Budget: revenue, expenditure and balance lines by year (actual / revised / estimated).",
    },
]

BY_KEY = {s["key"]: s for s in SOURCES}
