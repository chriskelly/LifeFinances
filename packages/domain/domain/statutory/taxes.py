from __future__ import annotations

from decimal import Decimal

from core.models import FilingStatus

# Update procedure: once a year verify each value below against its source URL,
# refresh any that changed, then set LAST_REVIEWED_YEAR to the current year.
LAST_REVIEWED_YEAR = 2026
STALENESS_GRACE_YEARS = 2

SOURCE_NOTES = {
    "federal": "IRS Rev. Proc. 2025-32 federal ordinary brackets, standard deduction, and long-term capital-gains thresholds: https://www.irs.gov/pub/irs-drop/rp-25-32.pdf",
    "california": "CA FTB 2026 tax rate schedules and standard deduction: https://www.ftb.ca.gov/forms/2026/2026-540-tax-rate-schedules.pdf (indexing: https://www.ftb.ca.gov/about-ftb/newsroom/tax-news/2026/10.html)",
    "new_york": "NY DTF 2026 tax tables and IT-2105-I rate schedule + standard deduction: https://www.tax.ny.gov/pit/file/tax-tables/",
    "fica": "SSA/IRS FICA rates: https://www.ssa.gov/oact/progdata/taxRates.html",
}

# Bracket = (rate, highest_dollar_at_rate, cumulative_prior_tax_in_dollars).
Bracket = tuple[Decimal, Decimal, Decimal]

_INF = Decimal("Infinity")

FEDERAL_STANDARD_DEDUCTION: dict[FilingStatus, Decimal] = {
    "single": Decimal("16_100"),
    "married_filing_jointly": Decimal("32_200"),
}

FEDERAL_BRACKETS: dict[FilingStatus, tuple[Bracket, ...]] = {
    "single": (
        (Decimal("0.10"), Decimal("12_400"), Decimal("0")),
        (Decimal("0.12"), Decimal("50_400"), Decimal("1_240.00")),
        (Decimal("0.22"), Decimal("105_700"), Decimal("5_800.00")),
        (Decimal("0.24"), Decimal("201_775"), Decimal("17_966.00")),
        (Decimal("0.32"), Decimal("256_225"), Decimal("41_024.00")),
        (Decimal("0.35"), Decimal("640_600"), Decimal("58_448.00")),
        (Decimal("0.37"), _INF, Decimal("192_979.25")),
    ),
    "married_filing_jointly": (
        (Decimal("0.10"), Decimal("24_800"), Decimal("0")),
        (Decimal("0.12"), Decimal("100_800"), Decimal("2_480.00")),
        (Decimal("0.22"), Decimal("211_400"), Decimal("11_600.00")),
        (Decimal("0.24"), Decimal("403_550"), Decimal("35_932.00")),
        (Decimal("0.32"), Decimal("512_450"), Decimal("82_048.00")),
        (Decimal("0.35"), Decimal("768_700"), Decimal("116_896.00")),
        (Decimal("0.37"), _INF, Decimal("206_583.50")),
    ),
}

# Long-term capital-gains thresholds stack on ordinary taxable income: the
# 0% bracket fills first, then 15%, then 20%. The cumulative-prior column is
# tax on the gains-rate schedule at the top of the prior bracket.
FEDERAL_LTCG_BRACKETS: dict[FilingStatus, tuple[Bracket, ...]] = {
    "single": (
        (Decimal("0.00"), Decimal("49_450"), Decimal("0")),
        (Decimal("0.15"), Decimal("545_500"), Decimal("0")),
        (Decimal("0.20"), _INF, Decimal("74_407.50")),
    ),
    "married_filing_jointly": (
        (Decimal("0.00"), Decimal("98_900"), Decimal("0")),
        (Decimal("0.15"), Decimal("613_700"), Decimal("0")),
        (Decimal("0.20"), _INF, Decimal("77_220.00")),
    ),
}

STATE_STANDARD_DEDUCTION: dict[str, dict[FilingStatus, Decimal]] = {
    "California": {
        "single": Decimal("5_900"),
        "married_filing_jointly": Decimal("11_800"),
    },
    "New York": {
        "single": Decimal("8_000"),
        "married_filing_jointly": Decimal("16_050"),
    },
}

STATE_BRACKETS: dict[str, dict[FilingStatus, tuple[Bracket, ...]]] = {
    "California": {
        "single": (
            (Decimal("0.01"), Decimal("11_456"), Decimal("0")),
            (Decimal("0.02"), Decimal("27_157"), Decimal("114.56")),
            (Decimal("0.04"), Decimal("42_861"), Decimal("428.58")),
            (Decimal("0.06"), Decimal("59_498"), Decimal("1_056.74")),
            (Decimal("0.08"), Decimal("75_197"), Decimal("2_054.96")),
            (Decimal("0.093"), Decimal("384_109"), Decimal("3_310.88")),
            (Decimal("0.103"), Decimal("460_927"), Decimal("32_039.70")),
            (Decimal("0.113"), Decimal("768_213"), Decimal("39_951.95")),
            (Decimal("0.123"), _INF, Decimal("74_675.27")),
        ),
        "married_filing_jointly": (
            (Decimal("0.01"), Decimal("22_912"), Decimal("0")),
            (Decimal("0.02"), Decimal("54_314"), Decimal("229.12")),
            (Decimal("0.04"), Decimal("85_722"), Decimal("857.16")),
            (Decimal("0.06"), Decimal("118_996"), Decimal("2_113.48")),
            (Decimal("0.08"), Decimal("150_394"), Decimal("4_109.92")),
            (Decimal("0.093"), Decimal("768_218"), Decimal("6_621.76")),
            (Decimal("0.103"), Decimal("921_854"), Decimal("64_079.39")),
            (Decimal("0.113"), Decimal("1_536_426"), Decimal("79_903.90")),
            (Decimal("0.123"), _INF, Decimal("149_350.54")),
        ),
    },
    "New York": {
        "single": (
            (Decimal("0.039"), Decimal("8_500"), Decimal("0")),
            (Decimal("0.044"), Decimal("11_700"), Decimal("331.50")),
            (Decimal("0.0515"), Decimal("13_900"), Decimal("472.30")),
            (Decimal("0.054"), Decimal("80_650"), Decimal("585.60")),
            (Decimal("0.059"), Decimal("215_400"), Decimal("4_190.10")),
            (Decimal("0.0685"), Decimal("1_077_550"), Decimal("12_140.35")),
            (Decimal("0.0965"), Decimal("5_000_000"), Decimal("71_197.63")),
            (Decimal("0.103"), Decimal("25_000_000"), Decimal("449_714.05")),
            (Decimal("0.109"), _INF, Decimal("2_509_714.05")),
        ),
        "married_filing_jointly": (
            (Decimal("0.039"), Decimal("17_150"), Decimal("0")),
            (Decimal("0.044"), Decimal("23_600"), Decimal("668.85")),
            (Decimal("0.0515"), Decimal("27_900"), Decimal("952.65")),
            (Decimal("0.054"), Decimal("161_550"), Decimal("1_174.10")),
            (Decimal("0.059"), Decimal("323_200"), Decimal("8_391.20")),
            (Decimal("0.0685"), Decimal("2_155_350"), Decimal("17_928.55")),
            (Decimal("0.0965"), Decimal("5_000_000"), Decimal("143_430.83")),
            (Decimal("0.103"), Decimal("25_000_000"), Decimal("417_939.55")),
            (Decimal("0.109"), _INF, Decimal("2_477_939.55")),
        ),
    },
}

MEDICARE_TAX_RATE = Decimal("0.0145")
SOCIAL_SECURITY_TAX_RATE = Decimal("0.062")
EARLY_WITHDRAWAL_PENALTY_RATE = Decimal("0.10")


def is_tax_data_stale(current_year: int) -> bool:
    """Soft annual-review reminder for the tax statutory tables."""
    return current_year - LAST_REVIEWED_YEAR >= STALENESS_GRACE_YEARS
