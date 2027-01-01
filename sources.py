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
    {
        "key": "government_operating_revenue",
        "dataset_id": "d_d6cd701a67607ac9d4f3d469d8c815e5",
        "title": "Government Operating Revenue",
        "publisher": "Ministry of Finance",
        "file": "government_operating_revenue.csv",
        "role": "Budget: operating revenue by financial year, class (Tax / Fees and Charges / Others) and type, S$ millions.",
    },
    {
        "key": "government_expenditure_by_type",
        "dataset_id": "d_6a804a6860b5c51af08df679a71bc190",
        "title": "Government Expenditure by Type",
        "publisher": "Ministry of Finance",
        "file": "government_expenditure_by_type.csv",
        "role": "Budget: expenditure by financial year split by economic type (Operating / Development), category and class, S$ millions.",
    },
    {
        "key": "government_statutory_funds",
        "dataset_id": "d_503841b8a2c76e8900f8d6395de43873",
        "title": "Spending from Statutory and Trust Funds",
        "publisher": "Ministry of Finance",
        "file": "government_statutory_funds.csv",
        "role": "Budget: spending from each statutory and trust fund by financial year (FY2024 onwards), S$ millions.",
    },
]

BY_KEY = {s["key"]: s for s in SOURCES}
