# BD research playbook — five worked recipes

Five business-development questions you can answer from this archive, each
with the exact deep link that opens the view and the rows the committed
snapshot returns. Written for a reader who wants a supplier, a procurement
category or a budget line — start from the question, not from the schema
(that is in [`../README.md`](../README.md) and
[`ARCHITECTURE.md`](ARCHITECTURE.md)).

Snapshot: `data/2027-01-01/` · Repo: `Kytosyn/data-gov-sg-mirror`

---

## Read this first

- **This is a dated archive, not live data.** Every row count and total below
  is computed from the committed snapshot `data/2027-01-01` — the data.gov.sg
  catalogue plus the archived contract, tender and budget datasets as they
  were on 2027-01-01. The live site serves that same snapshot, while
  data.gov.sg keeps changing: a query there today can return more, fewer or
  corrected rows. Read every figure here as "what the 2027-01-01 archive
  holds", not as today's total.
- **The value column mixes units unless you filter.** Contract awards and
  budget lines are in SGD; the SLA state-property tender results are a
  **monthly rent** in `SGD/month`. The explorer marks a monthly rent with
  `/mo` beside the value; every other value in the column is SGD. Each recipe
  below narrows to one collection or category, so its
  total is in a single unit — never read or compare an `SGD/month` rent as a
  contract value or a sale price. This snapshot carries no state-land sale
  rows, so every state-property value here is rent.
- **Deep links.** Each link is the fragment to append to `index.html` (or to
  the live site at `https://data-gov-sg-mirror.vercel.app/`): URL-encoded
  `key=value` pairs joined with `&`, using the keys `q`, `kind`, `agency`,
  `cat`, `fresh`, `dfrom`, `dto`, `vmin`, `vmax`, `sort`, `page` documented in
  README "Shareable links" and ARCHITECTURE §6.2. Spaces are `%20` and `&` is
  `%26` — the explorer's hash decoder is `decodeURIComponent`, so `+` is a
  literal plus sign, not a space.
- **Every figure is pinned.** Each row count, total, span and spelling below
  is recomputed from the snapshot by `tests/test_playbook.py`, which fails if
  this document drifts from the data or uses a hash key the explorer does not
  accept.

---

## 1. Who wins construction work above S$10M?

**BD question:** Who takes the largest construction and works contracts —
those above S$10 million — and how much has the archive recorded as awarded?

**Deep link:** [`index.html#kind=contract&cat=Construction%20%26%20works&vmin=10000000&sort=value-desc`](../index.html#kind=contract&cat=Construction%20%26%20works&vmin=10000000&sort=value-desc)

**Result:** 539 rows · S$71,635,737,317.65 (SGD)

**What to do with it:** Read the top of the list for the prime contractors
and the awarding agency (the largest rows are hospital and MRT construction
awards), then pull the tender reference from the row when you need the full
description or the CSV export (`data/2027-01-01/sources/gebiz_procurement.csv`)
for a bid/no-bid list.

---

## 2. Everything one ministry bought

**BD question:** What has the Ministry of Health bought, and which suppliers
did the money go to?

**Deep link:** [`index.html#kind=contract&agency=Ministry%20of%20Health-Ministry%20Headquarter&sort=value-desc`](../index.html#kind=contract&agency=Ministry%20of%20Health-Ministry%20Headquarter&sort=value-desc)

**Result:** 438 rows · S$10,355,648,881.65 (SGD)

**What to do with it:** Sort by value to see the anchor suppliers, then note
the agency string: it is the verbatim GeBIZ form
`Ministry of Health-Ministry Headquarter` (catalogue datasets for the same
ministry use `Ministry of Health`), so pick the agency from the filter's
option list instead of typing an acronym — a guessed spelling silently drops
rows.

---

## 3. What rent does the state get for its property?

**BD question:** Which tenants pay the most for state property, and how does
that compare with contract awards?

**Deep link:** [`index.html#kind=tender&cat=State%20property&sort=value-desc`](../index.html#kind=tender&cat=State%20property&sort=value-desc)

**Result:** 589 rows · S$40,097,276.85 (SGD/month)

**Valued rows:** 521 of 589 have a numeric value (68 blank)

**What to do with it:** Read every value as a monthly rent (`SGD/month`) from
SLA tender results, not as a sale price or a capital contract value; the
blank rows are tenders and direct leases with no published rent. The Tenders
collection as a whole also holds GeBIZ no-award tenders whose unit is `SGD`
with no value, so keep the `State property` category filter (or check the
`/mo` marker beside the value) before you rank or sum anything. This snapshot has no
state-land sale rows: the state-property rows here are these rental results.

---

## 4. Budget lines for one ministry, by year

**BD question:** How has the Ministry of Health's budget grown year by year,
split into operating and development expenditure?

**Deep link:** [`index.html#q=Health&kind=budget&sort=date-asc`](../index.html#q=Health&kind=budget&sort=date-asc)

**Result:** 60 rows · S$227,712,000,000 (SGD)

**Span:** FY1997–FY2026

**What to do with it:** Every budget row is published by `Ministry of
Finance`, so target the ministry with a `q` search on the title (for example
`Health: Operating expenditure, FY2024 (Actual)`) rather than the `agency`
filter; ascending date puts one operating and one development line per year
in financial-year order (the archive dates them 1 April, when the Singapore
financial year starts), and the most recent lines are marked Revised or
Estimated rather than Actual in the title.

---

## 5. One supplier, several spellings

**BD question:** How much has Advancedata Network won, and does an
exact-spelling lookup miss any awards?

**Deep link:** [`index.html#q=advancedata&kind=contract&sort=value-desc`](../index.html#q=advancedata&kind=contract&sort=value-desc)

**Result:** 10 rows · S$2,815,452.98 (SGD)

**Spellings:** `Advancedata Network Sdn Bhd` (7) · `ADVANCEDATA NETWORK PTE. LTD.` (2) · `ADVANCEDATA NETWORK SDN. BHD.` (1)

**What to do with it:** Search the distinctive first word and group the
`party` column instead of trusting one exact string — the same vendor name
appears in three spellings here (case/punctuation variants of the Sdn Bhd
form and a Pte Ltd form), so an exact-name lookup understates the
relationship; the same casing, full-stop and double-space variation recurs
across the GeBIZ archive.
