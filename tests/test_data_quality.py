"""Data-quality invariants of the committed snapshot (data/2027-01-01/).

These tests pin the facts the explorer's rankings, filters and BD insights
panel depend on, so a refactor of ``build.py`` or a future refresh cannot
change them silently. Every figure is measured from the committed snapshot in
``data/2027-01-01/`` (the ``build.normalise_records`` output, 20,613 records)
and is offline: no network, stdlib only.

The numbers below are *this* snapshot's contract. A deliberate refresh updates
the snapshot, the README figures and this file together; anything else that
moves a pinned number fails the suite. The one place where duplicates are
expected is the explicit allowlist in ``ExactDuplicateTests``: a new exact
duplicate fails the suite.
"""
from __future__ import annotations

import collections
import datetime as dt
import os
import re
import unittest
from decimal import Decimal

from tests import helpers
from tests.helpers import build

# Record counts of the snapshot.
EXPECTED_KINDS = {"contract": 17825, "tender": 1228, "budget": 1560}
EXPECTED_RECORDS = 20613
EXPECTED_DATASETS = 5628
EXPECTED_UNITS = {"SGD": 20024, "SGD/month": 589}
EXPECTED_TENDER_SPLIT = {"gebiz_no_award": 639, "sla": 589}

# GeBIZ award rows: every date is a d/m/yyyy string and enough of them carry a
# day above 12 that a month-first parse is provably wrong.
GEBIZ_DATE_RE = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# Zero-value contract lines and the tender references they belong to.
EXPECTED_ZERO_CONTRACTS = {"ITE000ETT22000004": 2, "SFA000ETT23000003": 1, "SSC000ETT25000002": 1}

# Tender rollup basis (build.compute_tender_rollup): contract lines per tender ref.
EXPECTED_DISTINCT_REFS = 11413
EXPECTED_MULTI_LINE_REFS = 1669
EXPECTED_MAX_LINES = 135
EXPECTED_MAX_LINES_REF = "FINVITETT25000004"

# Budget: fiscal-position balance lines are the only negative values.
EXPECTED_NEGATIVE_BUDGET_ROWS = 49
EXPECTED_NEGATIVE_ITEMS = {"Basic Balance", "Primary Balance", "Overall Budget Balance", "Overall Fiscal Position"}
BASIC_BALANCE_2001 = Decimal("-2273000000")

# Supplier names are kept verbatim: the distinct raw string count is pinned.
EXPECTED_DISTINCT_SUPPLIERS = 6151

# Money totals, in SGD (SLA rows are SGD/month), as Decimal strings.
CONTRACT_AWARD_TOTAL = Decimal("123821872771.73")
BUDGET_TOTAL = Decimal("5841724000000")
SLA_MONTHLY_RENT_TOTAL = Decimal("40097276.85")

# Exact duplicates of the full record key that the publisher ships; each is
# allowed here with its reason and documented in docs/ARCHITECTURE.md §10.
DUP_ALLOWLIST = {
    ("tender", "", "The Bamboo Group IV Pte Ltd", "2016-11-11", 142000,
     "5 Pasir Panjang Road Singapore 118494 — Student Hostel, White Collar Workers' Hostel"):
        "SLA publishes this award twice in the source CSV (identical rows, no id column to tell them apart)",
    ("tender", "", "Garden City Management Pte Ltd", "2016-11-17", 179100,
     "100 Ulu Pandan Road Singapore 596471 — Student's Hostel"):
        "SLA publishes this award twice in the source CSV (identical rows, no id column to tell them apart)",
    ("budget", "", "", "1997-04-01", 0,
     "Digital Development and Information: Operating expenditure, FY1997 (Actual)"):
        "two sectors carry value 0; the title omits the sector so the rows collide on the record key",
    ("budget", "", "", "1998-04-01", 0,
     "Digital Development and Information: Operating expenditure, FY1998 (Actual)"):
        "two sectors carry value 0; the title omits the sector so the rows collide on the record key",
    ("budget", "", "", "1999-04-01", 0,
     "Digital Development and Information: Operating expenditure, FY1999 (Actual)"):
        "two sectors carry value 0; the title omits the sector so the rows collide on the record key",
    ("budget", "", "", "2000-04-01", 0,
     "Digital Development and Information: Operating expenditure, FY2000 (Actual)"):
        "two sectors carry value 0; the title omits the sector so the rows collide on the record key",
}

# Trailing legal forms a publisher writes inconsistently on supplier names
# (build does not normalise them; these are documented in docs/ARCHITECTURE.md).
LEGAL_SUFFIX_RE = re.compile(
    r"[\s,.]+(?:pte\.?\s*ltd\.?|pte\.?\s*limited|private\s+limited|limited|ltd\.?|llp|l\.l\.p\.?"
    r"|llc|inc\.?|sdn\.?\s*bhd\.?|co\.?|company|pte\.?)\s*$")
# Same pattern with `LLC` kept as part of the name (as in YUSARN AUDREY LLC).
LEGAL_SUFFIX_NO_LLC_RE = re.compile(
    r"[\s,.]+(?:pte\.?\s*ltd\.?|pte\.?\s*limited|private\s+limited|limited|ltd\.?|llp|l\.l\.p\.?"
    r"|inc\.?|sdn\.?\s*bhd\.?|co\.?|company|pte\.?)\s*$")


def record_key(r: dict) -> tuple:
    return (r["kind"], r["ref"], r["party"], r["date"], r["value"], r["title"])


def supplier_variant_groups(suffix_re: re.Pattern, names) -> dict:
    """Group raw supplier strings that differ only by case, punctuation or a
    trailing legal form. Returns {canonical: sorted raw names} for groups with
    more than one raw spelling."""
    def canonical(name: str) -> str:
        stem = re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()
        while True:
            match = suffix_re.search(stem)
            if not match or match.start() == 0:
                return stem
            stem = stem[:match.start()].strip()

    groups = collections.defaultdict(list)
    for name in names:
        groups[canonical(name)].append(name)
    return {key: sorted(v) for key, v in groups.items() if len(v) > 1}


class SnapshotCountsTests(unittest.TestCase):
    """The row counts the explorer header, stats and insights panel show."""

    @classmethod
    def setUpClass(cls):
        cls.snap = helpers.snapshot()
        cls.records = cls.snap["records"]
        cls.datasets = cls.snap["datasets"]
        cls.meta = cls.snap["payload"]["META"]

    def test_record_counts_pinned(self):
        self.assertEqual(len(self.records), EXPECTED_RECORDS)
        self.assertEqual(collections.Counter(r["kind"] for r in self.records), EXPECTED_KINDS)
        self.assertEqual(self.meta["records"], EXPECTED_RECORDS)
        self.assertEqual(self.meta["byKind"], {**EXPECTED_KINDS, "dataset": EXPECTED_DATASETS})

    def test_dataset_count_pinned(self):
        self.assertEqual(len(self.datasets), EXPECTED_DATASETS)
        self.assertEqual(len(self.snap["catalogue"]), EXPECTED_DATASETS)
        self.assertEqual(self.meta["datasets"], EXPECTED_DATASETS)
        self.assertEqual(self.snap["manifest"]["catalogue"]["records"], EXPECTED_DATASETS)

    def test_unit_distribution_pinned(self):
        self.assertEqual(collections.Counter(r["unit"] for r in self.records), EXPECTED_UNITS)
        # Only SLA tender rows carry SGD/month, and every one of them does.
        sla = [r for r in self.records if r["unit"] == "SGD/month"]
        self.assertEqual(len(sla), EXPECTED_UNITS["SGD/month"])
        self.assertEqual(len(sla), EXPECTED_TENDER_SPLIT["sla"])
        self.assertTrue(all(r["kind"] == "tender" for r in sla))
        self.assertTrue(all(r["category"] == build.SLA_CATEGORY for r in sla))
        self.assertEqual(sum(1 for r in self.records if r["kind"] == "tender"
                             and r["unit"] == "SGD/month"), EXPECTED_TENDER_SPLIT["sla"])

    def test_tender_split_pinned(self):
        tenders = [r for r in self.records if r["kind"] == "tender"]
        self.assertEqual(len(tenders), EXPECTED_KINDS["tender"])
        sla = [r for r in tenders if r["category"] == build.SLA_CATEGORY]
        gebiz_no_award = [r for r in tenders if r["category"] != build.SLA_CATEGORY]
        self.assertEqual(len(sla), EXPECTED_TENDER_SPLIT["sla"])
        self.assertEqual(len(gebiz_no_award), EXPECTED_TENDER_SPLIT["gebiz_no_award"])
        # GeBIZ no-award rows keep the tender reference and drop the value/party.
        self.assertTrue(all(r["ref"] for r in gebiz_no_award))
        self.assertTrue(all(r["value"] is None for r in gebiz_no_award))
        self.assertTrue(all(r["note"] == "No award" for r in gebiz_no_award))


class ContractInvariantsTests(unittest.TestCase):
    """Every contract (award) row is attributable, dated and non-negative."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.contracts = [r for r in cls.records if r["kind"] == "contract"]
        cls.gebiz = helpers.snapshot_source_rows("gebiz_procurement")

    def test_every_contract_row_has_party_ref_and_iso_date(self):
        self.assertEqual(len(self.contracts), EXPECTED_KINDS["contract"])
        missing_party = [r["ref"] for r in self.contracts if not r["party"]]
        missing_ref = [r["title"] for r in self.contracts if not r["ref"]]
        self.assertEqual(missing_party, [])
        self.assertEqual(missing_ref, [])
        for r in self.contracts:
            self.assertRegex(r["date"], ISO_DATE_RE, r["ref"])
            dt.date.fromisoformat(r["date"])  # raises ValueError on an impossible date

    def test_no_unparseable_award_amounts(self):
        awarded = [r for r in self.gebiz
                   if (r["tender_detail_status"] or "").strip() != "Awarded to No Suppliers"]
        self.assertEqual(len(awarded), EXPECTED_KINDS["contract"])
        unparseable = [r["tender_no"] for r in awarded if build._number(r["awarded_amt"]) is None]
        self.assertEqual(unparseable, [])
        self.assertEqual([r["ref"] for r in self.contracts if r["value"] is None], [])
        self.assertTrue(all(isinstance(r["value"], (int, float)) for r in self.contracts))

    def test_no_negative_contract_values(self):
        negatives = [(r["ref"], r["value"]) for r in self.contracts
                     if r["value"] is not None and r["value"] < 0]
        self.assertEqual(negatives, [])

    def test_zero_value_contract_lines_pinned(self):
        zeros = [r for r in self.contracts if r["value"] == 0]
        self.assertEqual(len(zeros), 4)
        self.assertEqual(collections.Counter(r["ref"] for r in zeros), EXPECTED_ZERO_CONTRACTS)
        self.assertEqual({r["ref"] for r in zeros}, set(EXPECTED_ZERO_CONTRACTS))

    def test_no_duplicate_award_rows(self):
        keys = collections.Counter((r["ref"], r["party"], r["date"], r["value"]) for r in self.contracts)
        duplicates = {key: count for key, count in keys.items() if count > 1}
        self.assertEqual(duplicates, {})


class DateParsingTests(unittest.TestCase):
    """GeBIZ dates are day-first strings and every record in every kind is dated."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.gebiz = helpers.snapshot_source_rows("gebiz_procurement")
        cls.sla_raw = helpers.snapshot_source_rows("sla_tender_results")

    def test_gebiz_dates_are_d_m_y_strings(self):
        self.assertEqual(len(self.gebiz), 18464)
        bad = [r["award_date"] for r in self.gebiz
               if not GEBIZ_DATE_RE.fullmatch((r["award_date"] or "").strip())]
        self.assertEqual(bad, [])

    def test_gebiz_dates_are_day_first(self):
        # A day above 12 in the first position cannot be a month, so 11,684 rows
        # prove the d/m/yyyy parse; a month-first parse would turn them into
        # invalid dates (or shift the month).
        day_gt_12 = 0
        for r in self.gebiz:
            match = GEBIZ_DATE_RE.fullmatch((r["award_date"] or "").strip())
            if match and int(match.group(0).split("/")[0]) > 12:
                day_gt_12 += 1
        self.assertEqual(day_gt_12, 11684)

    def test_gebiz_parsed_dates_match_the_records(self):
        parsed = collections.Counter(build.parse_dmy(r["award_date"]) for r in self.gebiz)
        self.assertNotIn("", parsed)
        gebiz_records = [r for r in self.records
                         if r["kind"] == "contract"
                         or (r["kind"] == "tender" and r["category"] != build.SLA_CATEGORY)]
        self.assertEqual(len(gebiz_records), len(self.gebiz))
        self.assertEqual(collections.Counter(r["date"] for r in gebiz_records), parsed)

    def test_sla_dates_resolve_to_iso(self):
        self.assertEqual(len(self.sla_raw), EXPECTED_TENDER_SPLIT["sla"])
        unresolved = []
        for r in self.sla_raw:
            resolved = (build.parse_sla_date(r.get("award_date") or "")
                        or build.parse_sla_date(r.get("closing_date") or ""))
            if not ISO_DATE_RE.fullmatch(resolved):
                unresolved.append((r.get("property_location"), r.get("award_date"), r.get("closing_date")))
        self.assertEqual(unresolved, [])
        sla_records = [r for r in self.records if r["category"] == build.SLA_CATEGORY]
        self.assertEqual(len(sla_records), EXPECTED_TENDER_SPLIT["sla"])
        self.assertTrue(all(ISO_DATE_RE.fullmatch(r["date"]) for r in sla_records))

    def test_no_record_has_an_empty_date(self):
        empty = [r for r in self.records if not r["date"]]
        self.assertEqual(len(empty), 0)
        self.assertEqual(sum(1 for r in self.records if not r["date"]), 0)
        self.assertEqual(len(self.records), EXPECTED_RECORDS)
        self.assertTrue(all(ISO_DATE_RE.fullmatch(r["date"]) for r in self.records))


class TenderRollupBasisTests(unittest.TestCase):
    """The tender rollup (sum of award lines per tender reference) rests on these."""

    @classmethod
    def setUpClass(cls):
        cls.contracts = [r for r in helpers.snapshot()["records"] if r["kind"] == "contract"]
        cls.lines_per_ref = collections.Counter(r["ref"] for r in cls.contracts)

    def test_distinct_contract_refs_pinned(self):
        self.assertEqual(len(self.lines_per_ref), EXPECTED_DISTINCT_REFS)
        self.assertEqual(sum(self.lines_per_ref.values()), EXPECTED_KINDS["contract"])

    def test_multi_line_refs_and_max_pinned(self):
        multi = {ref: count for ref, count in self.lines_per_ref.items() if count > 1}
        self.assertEqual(len(multi), EXPECTED_MULTI_LINE_REFS)
        self.assertEqual(max(self.lines_per_ref.values()), EXPECTED_MAX_LINES)
        self.assertEqual(self.lines_per_ref[EXPECTED_MAX_LINES_REF], EXPECTED_MAX_LINES)
        self.assertEqual(max(self.lines_per_ref, key=self.lines_per_ref.get), EXPECTED_MAX_LINES_REF)


class BudgetInvariantsTests(unittest.TestCase):
    """Budget values are numeric after the S$ millions × 1,000,000 conversion,
    and only fiscal-position balance lines are negative."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.budgets = [r for r in cls.records if r["kind"] == "budget"]
        cls.expenditure = helpers.snapshot_source_rows("government_total_expenditure")
        cls.fiscal = helpers.snapshot_source_rows("government_fiscal_position")

    def test_every_budget_value_is_numeric(self):
        self.assertEqual(len(self.budgets), EXPECTED_KINDS["budget"])
        self.assertEqual(len(self.expenditure) + len(self.fiscal), EXPECTED_KINDS["budget"])
        for rows in (self.expenditure, self.fiscal):
            self.assertEqual(
                [r for r in rows if build._number(r["amount_in_millions"]) is None], [])
        self.assertEqual([r["title"] for r in self.budgets if r["value"] is None], [])
        # The ×1,000,000 conversion lands on WHOLE dollars: no value is a float.
        non_integer = [r["value"] for r in self.budgets
                       if not isinstance(r["value"], int) or isinstance(r["value"], bool)]
        self.assertEqual(non_integer, [])

    def test_negatives_only_in_budget(self):
        negatives = [r for r in self.records if r["value"] is not None and r["value"] < 0]
        self.assertEqual([r for r in negatives if r["kind"] != "budget"], [])
        self.assertEqual(sum(1 for r in negatives if r["kind"] == "contract"), 0)
        self.assertEqual(sum(1 for r in negatives if r["kind"] == "tender"), 0)
        self.assertEqual(len(negatives), EXPECTED_NEGATIVE_BUDGET_ROWS)

    def test_negative_budget_rows_are_balance_lines(self):
        negatives = [r for r in self.budgets if r["value"] is not None and r["value"] < 0]
        self.assertEqual({r["category"] for r in negatives}, {"Balance"})
        self.assertEqual({r["agency"] for r in negatives}, {"Ministry of Finance"})
        self.assertEqual({r["title"].split(":")[0] for r in negatives}, EXPECTED_NEGATIVE_ITEMS)
        self.assertEqual([r for r in negatives if r["title"].startswith("Expenditure")], [])

    def test_basic_balance_2001_pinned(self):
        rows = [r for r in self.budgets if r["title"] == "Basic Balance: Balance, 2001 (Actual)"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(Decimal(str(rows[0]["value"])), BASIC_BALANCE_2001)


class ExactDuplicateTests(unittest.TestCase):
    """Exact duplicates of the full record key are allowlisted, one entry per
    record with its reason; any new duplicate fails the suite."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.counts = collections.Counter(record_key(r) for r in cls.records)
        cls.groups = collections.defaultdict(list)
        for r in cls.records:
            cls.groups[record_key(r)].append(r)

    def test_only_allowlisted_exact_duplicates(self):
        duplicated = {key for key, count in self.counts.items() if count > 1}
        self.assertEqual(duplicated, set(DUP_ALLOWLIST))
        for key, reason in DUP_ALLOWLIST.items():
            self.assertEqual(self.counts[key], 2, key)
            self.assertTrue(reason.strip(), key)
        extra_rows = sum(count - 1 for count in self.counts.values() if count > 1)
        self.assertEqual(extra_rows, 6)
        self.assertEqual(len(self.records) - extra_rows, 20607)

    def test_allowlist_reasons_match_the_rows(self):
        sla_dups = [key for key in DUP_ALLOWLIST if key[0] == "tender"]
        budget_dups = [key for key in DUP_ALLOWLIST if key[0] == "budget"]
        self.assertEqual(len(sla_dups), 2)
        self.assertEqual(len(budget_dups), 4)

        for key in sla_dups:
            rows = self.groups[key]
            # The SLA publisher ships two identical rows: every field matches.
            self.assertEqual(rows[0], rows[1], key)
            self.assertEqual(rows[0]["category"], build.SLA_CATEGORY)
            self.assertEqual(rows[0]["value"], key[4])
            self.assertEqual(rows[0]["date"], key[3])
        self.assertEqual({key[2] for key in sla_dups},
                         {"The Bamboo Group IV Pte Ltd", "Garden City Management Pte Ltd"})

        for key in budget_dups:
            rows = self.groups[key]
            # Same title and value 0, but the two rows are different sectors —
            # the title omits the sector, which is why the key collides.
            self.assertEqual(rows[0]["title"], rows[1]["title"])
            self.assertEqual(rows[0]["value"], 0)
            self.assertEqual(rows[1]["value"], 0)
            self.assertNotEqual(rows[0]["category"], rows[1]["category"])
            self.assertNotIn(rows[0]["category"], rows[0]["title"])
            self.assertTrue(rows[0]["title"].startswith("Digital Development and Information: "))
            self.assertTrue(rows[0]["title"].startswith(key[5]))


class SupplierNameTests(unittest.TestCase):
    """Supplier strings are kept verbatim (not merged or re-cased)."""

    @classmethod
    def setUpClass(cls):
        cls.contracts = [r for r in helpers.snapshot()["records"] if r["kind"] == "contract"]
        cls.counts = collections.Counter(r["party"] for r in cls.contracts)

    def test_distinct_supplier_strings_pinned(self):
        self.assertEqual(len(self.counts), EXPECTED_DISTINCT_SUPPLIERS)
        self.assertEqual(len(set(self.counts)), EXPECTED_DISTINCT_SUPPLIERS)

    def test_no_empty_or_whitespace_edged_supplier_names(self):
        self.assertEqual([name for name in self.counts if not name.strip()], [])
        self.assertEqual([name for name in self.counts if name != name.strip()], [])

    def test_publisher_spelling_variants_are_preserved(self):
        # Publisher suffix/case variants stay as separate raw strings: metrics
        # group by the raw party, so this suite pins them rather than merging.
        self.assertEqual(self.counts["LEE & LEE"], 35)
        self.assertEqual(self.counts["LEE & LEE LLP"], 4)
        case_only = {}
        for name in self.counts:
            case_only.setdefault(name.casefold(), set()).add(name)
        self.assertEqual([sorted(v) for v in case_only.values() if len(v) > 1],
                         [["Phenomenex INC", "Phenomenex Inc"]])

    def test_variant_group_counts_pinned(self):
        # Legal-form-tolerant grouping: 15 canonical groups over 107 rows when
        # `LLC` is kept as part of the name (as published), 16 / 118 when LLC
        # is treated as a legal suffix too.
        groups = supplier_variant_groups(LEGAL_SUFFIX_NO_LLC_RE, self.counts)
        self.assertEqual(len(groups), 15)
        self.assertEqual(sum(self.counts[name] for names in groups.values() for name in names), 107)
        self.assertIn(["LEE & LEE", "LEE & LEE LLP"], list(groups.values()))

        with_llc = supplier_variant_groups(LEGAL_SUFFIX_RE, self.counts)
        self.assertEqual(len(with_llc), 16)
        self.assertEqual(sum(self.counts[name] for names in with_llc.values() for name in names), 118)
        self.assertIn(["YUSARN AUDREY", "YUSARN AUDREY LLC"], list(with_llc.values()))


class MoneyTotalsTests(unittest.TestCase):
    """Totals the BD insights panel sums, computed with Decimal so they cannot
    drift silently with float rounding or a bad parse."""

    @classmethod
    def setUpClass(cls):
        records = helpers.snapshot()["records"]
        cls.contracts = [r for r in records if r["kind"] == "contract"]
        cls.budgets = [r for r in records if r["kind"] == "budget"]
        cls.sla = [r for r in records if r["kind"] == "tender" and r["unit"] == "SGD/month"]

    def test_contract_award_total_pinned(self):
        total = sum(Decimal(str(r["value"])) for r in self.contracts)
        self.assertEqual(total, CONTRACT_AWARD_TOTAL)
        self.assertEqual(total, Decimal("123821872771.73"))

    def test_budget_total_pinned(self):
        total = sum(Decimal(str(r["value"])) for r in self.budgets)
        self.assertEqual(total, BUDGET_TOTAL)
        self.assertEqual(total, Decimal("5841724000000"))

    def test_sla_monthly_rent_total_pinned(self):
        self.assertEqual(len(self.sla), EXPECTED_UNITS["SGD/month"])
        numeric = [r for r in self.sla if r["value"] is not None]
        self.assertEqual(len(numeric), 521)
        total = sum(Decimal(str(r["value"])) for r in numeric)
        self.assertEqual(total, SLA_MONTHLY_RENT_TOTAL)
        self.assertEqual(total, Decimal("40097276.85"))


class DocsPointerTests(unittest.TestCase):
    """The docs point at these invariants and record the two allowlisted quirks."""

    @classmethod
    def setUpClass(cls):
        cls.readme = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
        cls.arch = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))
        cls.arch_flat = re.sub(r"\s+", " ", cls.arch)

    def test_readme_lists_the_invariant_file(self):
        self.assertIn("tests/test_data_quality.py", self.readme)
        self.assertIn("6,151 distinct strings", self.readme)
        self.assertIn("LEE & LEE LLP", self.readme)

    def test_architecture_known_limits_record_both_quirks(self):
        self.assertIn("## 10. Known limits", self.arch)
        known = self.arch_flat.split("## 10. Known limits", 1)[1]
        self.assertIn("Exact duplicate records (6 keys, 12 rows)", known)
        for fragment in ("The Bamboo Group IV Pte Ltd", "Garden City Management Pte Ltd",
                         "Digital Development and Information: Operating expenditure",
                         "FY1997–FY2000"):
            self.assertIn(fragment, known, fragment)
        self.assertIn("Supplier names are raw publisher strings", known)
        self.assertIn("LEE & LEE", known)
        self.assertIn("LEE & LEE LLP", known)
        self.assertIn("15 canonical groups covering 107 rows", known)
        self.assertIn("tests/test_data_quality.py", known)


if __name__ == "__main__":
    unittest.main()
