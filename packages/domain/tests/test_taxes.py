from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from core.defaults import default_plan
from core.models import FilingStatus, Household, Plan
from core.timeline import Timeline
from domain.job_income import JobIncomeProjection, PersonJobIncome
from domain.pension import PensionProjection
from domain.social_security import PersonSocialSecurity, SocialSecurityProjection
from domain.statutory.social_security import (
    SS_MAX_EARNINGS_BY_YEAR,
    statutory_value_for_year,
)
from domain.statutory.taxes import (
    EARLY_WITHDRAWAL_PENALTY_RATE,
    FEDERAL_BRACKETS,
    FEDERAL_LTCG_BRACKETS,
    FEDERAL_STANDARD_DEDUCTION,
    LAST_REVIEWED_YEAR,
    MEDICARE_TAX_RATE,
    SOCIAL_SECURITY_TAX_RATE,
    SOURCE_NOTES,
    STALENESS_GRACE_YEARS,
    STATE_BRACKETS,
    STATE_STANDARD_DEDUCTION,
    Bracket,
    is_tax_data_stale,
)
from domain.taxes import (
    AnnualTaxBreakdown,
    TaxBreakdown,
    annual_tax,
    compute_taxes,
)
from domain.taxes.brackets import (
    annual_income_tax,
    cumulative_prior_at_bracket_index,
    long_term_capital_gains_tax,
    progressive_tax,
)


def _bracket_rows(
    brackets: tuple[Bracket, ...],
) -> list[tuple[str, str]]:
    return [(str(rate), str(cap)) for rate, cap, _ in brackets]


def _all_bracket_schedules() -> list[tuple[Bracket, ...]]:
    schedules = list(FEDERAL_BRACKETS.values())
    schedules.extend(FEDERAL_LTCG_BRACKETS.values())
    for state_schedules in STATE_BRACKETS.values():
        schedules.extend(state_schedules.values())
    return schedules


def test_bracket_cumulative_prior_tax_matches_rate_and_cap_columns() -> None:
    for brackets in _all_bracket_schedules():
        for index, (_, _, cumulative_prior) in enumerate(brackets):
            expected = cumulative_prior_at_bracket_index(brackets, index=index)
            assert cumulative_prior == expected


def test_federal_brackets_cover_single_and_mfj() -> None:
    assert set(FEDERAL_BRACKETS) == {"single", "married_filing_jointly"}
    assert set(FEDERAL_STANDARD_DEDUCTION) == {"single", "married_filing_jointly"}
    # MFJ standard deduction is double the single deduction (contract sanity check).
    assert FEDERAL_STANDARD_DEDUCTION["married_filing_jointly"] == (
        FEDERAL_STANDARD_DEDUCTION["single"] * Decimal(2)
    )


def test_2026_federal_ordinary_tables() -> None:
    expected_single = [
        ("0.10", "12400"),
        ("0.12", "50400"),
        ("0.22", "105700"),
        ("0.24", "201775"),
        ("0.32", "256225"),
        ("0.35", "640600"),
        ("0.37", "Infinity"),
    ]
    expected_mfj = [
        ("0.10", "24800"),
        ("0.12", "100800"),
        ("0.22", "211400"),
        ("0.24", "403550"),
        ("0.32", "512450"),
        ("0.35", "768700"),
        ("0.37", "Infinity"),
    ]

    assert _bracket_rows(FEDERAL_BRACKETS["single"]) == expected_single
    assert _bracket_rows(FEDERAL_BRACKETS["married_filing_jointly"]) == expected_mfj
    assert FEDERAL_STANDARD_DEDUCTION == {
        "single": Decimal("16_100"),
        "married_filing_jointly": Decimal("32_200"),
    }
    assert FEDERAL_BRACKETS["single"][1][2] == Decimal("1_240.00")
    assert FEDERAL_BRACKETS["single"][6][2] == Decimal("192_979.25")
    assert FEDERAL_BRACKETS["married_filing_jointly"][6][2] == Decimal("206_583.50")


def test_2026_federal_ltcg_tables() -> None:
    expected_single = [
        ("0.00", "49450"),
        ("0.15", "545500"),
        ("0.20", "Infinity"),
    ]
    expected_mfj = [
        ("0.00", "98900"),
        ("0.15", "613700"),
        ("0.20", "Infinity"),
    ]

    assert _bracket_rows(FEDERAL_LTCG_BRACKETS["single"]) == expected_single
    assert _bracket_rows(FEDERAL_LTCG_BRACKETS["married_filing_jointly"]) == (
        expected_mfj
    )
    assert FEDERAL_LTCG_BRACKETS["single"][2][2] == Decimal("74_407.50")
    assert FEDERAL_LTCG_BRACKETS["married_filing_jointly"][2][2] == Decimal("77_220.00")


def test_2026_california_tables() -> None:
    expected_single = [
        ("0.01", "11456"),
        ("0.02", "27157"),
        ("0.04", "42861"),
        ("0.06", "59498"),
        ("0.08", "75197"),
        ("0.093", "384109"),
        ("0.103", "460927"),
        ("0.113", "768213"),
        ("0.123", "Infinity"),
    ]
    expected_mfj = [
        ("0.01", "22912"),
        ("0.02", "54314"),
        ("0.04", "85722"),
        ("0.06", "118996"),
        ("0.08", "150394"),
        ("0.093", "768218"),
        ("0.103", "921854"),
        ("0.113", "1536426"),
        ("0.123", "Infinity"),
    ]

    assert _bracket_rows(STATE_BRACKETS["California"]["single"]) == expected_single
    assert _bracket_rows(STATE_BRACKETS["California"]["married_filing_jointly"]) == (
        expected_mfj
    )
    assert STATE_STANDARD_DEDUCTION["California"] == {
        "single": Decimal("5_900"),
        "married_filing_jointly": Decimal("11_800"),
    }
    assert STATE_BRACKETS["California"]["single"][5][2] == Decimal("3_310.88")


def test_2026_new_york_tables() -> None:
    expected_single = [
        ("0.039", "8500"),
        ("0.044", "11700"),
        ("0.0515", "13900"),
        ("0.054", "80650"),
        ("0.059", "215400"),
        ("0.0685", "1077550"),
        ("0.0965", "5000000"),
        ("0.103", "25000000"),
        ("0.109", "Infinity"),
    ]
    expected_mfj = [
        ("0.039", "17150"),
        ("0.044", "23600"),
        ("0.0515", "27900"),
        ("0.054", "161550"),
        ("0.059", "323200"),
        ("0.0685", "2155350"),
        ("0.0965", "5000000"),
        ("0.103", "25000000"),
        ("0.109", "Infinity"),
    ]

    assert _bracket_rows(STATE_BRACKETS["New York"]["single"]) == expected_single
    assert _bracket_rows(STATE_BRACKETS["New York"]["married_filing_jointly"]) == (
        expected_mfj
    )
    assert STATE_STANDARD_DEDUCTION["New York"] == {
        "single": Decimal("8_000"),
        "married_filing_jointly": Decimal("16_050"),
    }
    assert STATE_BRACKETS["New York"]["single"][1][2] == Decimal("331.50")
    assert STATE_BRACKETS["New York"]["single"][6][2] == Decimal("71_197.63")


def test_tax_data_review_year_and_penalty_rate() -> None:
    assert LAST_REVIEWED_YEAR == 2026
    assert EARLY_WITHDRAWAL_PENALTY_RATE == Decimal("0.10")


def test_source_notes_cover_modeled_tax_sources() -> None:
    assert {"federal", "california", "new_york", "fica"} <= set(SOURCE_NOTES)
    assert all(SOURCE_NOTES[key] for key in SOURCE_NOTES)


def test_long_term_capital_gains_tax_stacks_on_ordinary_taxable_income() -> None:
    single = FEDERAL_LTCG_BRACKETS["single"]

    assert long_term_capital_gains_tax(
        brackets=single,
        ordinary_taxable_income=Decimal("43_900"),
        capital_gains_taxable=Decimal("10_000"),
    ) == Decimal("667.50")
    assert long_term_capital_gains_tax(
        brackets=single,
        ordinary_taxable_income=Decimal("483_900"),
        capital_gains_taxable=Decimal("100_000"),
    ) == Decimal("16_920.00")


def test_long_term_capital_gains_tax_zero_and_mfj_threshold() -> None:
    single = FEDERAL_LTCG_BRACKETS["single"]
    mfj = FEDERAL_LTCG_BRACKETS["married_filing_jointly"]

    assert long_term_capital_gains_tax(
        brackets=single,
        ordinary_taxable_income=Decimal("0"),
        capital_gains_taxable=Decimal("30_000"),
    ) == Decimal("0.00")
    assert long_term_capital_gains_tax(
        brackets=single,
        ordinary_taxable_income=Decimal("100_000"),
        capital_gains_taxable=Decimal("0"),
    ) == Decimal("0.00")
    assert long_term_capital_gains_tax(
        brackets=mfj,
        ordinary_taxable_income=Decimal("67_800"),
        capital_gains_taxable=Decimal("40_000"),
    ) == Decimal("1_335.00")


def test_tax_data_is_fresh_within_grace_window() -> None:
    last_fresh_year = LAST_REVIEWED_YEAR + STALENESS_GRACE_YEARS - 1

    assert is_tax_data_stale(last_fresh_year) is False


def test_tax_data_is_stale_past_grace_window() -> None:
    first_stale_year = LAST_REVIEWED_YEAR + STALENESS_GRACE_YEARS

    assert is_tax_data_stale(first_stale_year) is True


def test_tax_data_is_not_stale_today() -> None:
    # Real-calendar reminder: when this fails, verify tax tables against source
    # URLs, refresh changed values, and bump LAST_REVIEWED_YEAR.
    assert is_tax_data_stale(date.today().year) is False, (
        "Tax statutory data is overdue for review; verify against source URLs "
        "and bump LAST_REVIEWED_YEAR."
    )


def test_progressive_tax_is_zero_below_first_bracket() -> None:
    brackets = FEDERAL_BRACKETS["single"]

    assert progressive_tax(brackets, Decimal("0")) == Decimal("0.00")
    assert progressive_tax(brackets, Decimal("-100")) == Decimal("0.00")


def test_progressive_tax_matches_marginal_bracket_formula() -> None:
    brackets = FEDERAL_BRACKETS["single"]
    income = Decimal("50_000")
    previous_cap = Decimal(0)
    expected = None
    for rate, cap, cumulative_prior in brackets:
        if income < cap:
            expected = (cumulative_prior + rate * (income - previous_cap)).quantize(
                Decimal("0.01")
            )
            break
        previous_cap = cap
    assert expected is not None, "income must fall within a defined bracket"

    assert progressive_tax(brackets, income) == expected


def test_annual_income_tax_applies_standard_deduction() -> None:
    filing = "single"
    brackets = FEDERAL_BRACKETS[filing]
    deduction = FEDERAL_STANDARD_DEDUCTION[filing]
    gross = Decimal("200_000")
    taxable = gross - deduction
    expected = progressive_tax(brackets, taxable)

    result = annual_income_tax(
        brackets=brackets, standard_deduction=deduction, annual_income=gross
    )

    assert result == expected


def _zeros(n: int) -> list[Decimal]:
    return [Decimal("0.00")] * n


def _job_income(
    *,
    horizon: int,
    person1_gross: list[Decimal],
    person1_ss_covered: list[Decimal] | None = None,
) -> JobIncomeProjection:
    # SS-covered wages default to zero; pass person1_ss_covered only for FICA SS tests.
    ss_covered = (
        person1_ss_covered if person1_ss_covered is not None else _zeros(horizon)
    )
    person1 = PersonJobIncome(gross=person1_gross, ss_covered_gross=ss_covered)
    person2 = PersonJobIncome(
        gross=_zeros(horizon),
        ss_covered_gross=_zeros(horizon),
    )
    return JobIncomeProjection(
        person1=person1,
        person2=person2,
        total_gross=person1_gross,
        total_ss_covered_gross=ss_covered,
        payroll_contributions=[],
        total_payroll_requested=_zeros(horizon),
        total_payroll_actual=_zeros(horizon),
        total_pre_tax_payroll=_zeros(horizon),
    )


def _ss_series(total: list[Decimal]) -> SocialSecurityProjection:
    horizon = len(total)
    person = PersonSocialSecurity(
        own_benefit=total,
        spousal_alternative=_zeros(horizon),
        max_benefit=total,
    )
    return SocialSecurityProjection(person1=person, person2=person, total=total)


def _ss(horizon: int, *, monthly: Decimal) -> SocialSecurityProjection:
    return _ss_series([monthly] * horizon)


def _zero_ss(horizon: int) -> SocialSecurityProjection:
    return _ss(horizon, monthly=Decimal("0.00"))


def _pension(
    horizon: int,
    *,
    formula: Decimal = Decimal("0.00"),
    manual: Decimal = Decimal("0.00"),
) -> PensionProjection:
    formula_series = [formula] * horizon
    manual_series = [manual] * horizon
    return PensionProjection(
        formula=formula_series,
        manual=manual_series,
        stored_total=[formula + manual] * horizon,
    )


def _zero_pension(horizon: int) -> PensionProjection:
    return _pension(horizon)


def _plan(
    *,
    filing_status: FilingStatus = "married_filing_jointly",
    residence_state: str | None = None,
    ss_taxable_fraction: Decimal = Decimal("0.85"),
) -> Plan:
    base = default_plan()
    return Plan(
        name="Tax Test",
        household=Household(
            person1=base.household.person1,
            person2=base.household.person2,
            filing_status=filing_status,
            residence_state=residence_state,
            ss_taxable_fraction=ss_taxable_fraction,
        ),
        portfolio=base.portfolio,
    )


def _year_total(series: list[Decimal], *, months: int = 12) -> Decimal:
    return -sum(series[:months], Decimal("0"))


def _expected_tax(
    *,
    filing_status: FilingStatus,
    state: str | None,
    ordinary: Decimal,
    social_security: Decimal = Decimal("0"),
) -> AnnualTaxBreakdown:
    return annual_tax(
        filing_status=filing_status,
        state=state,
        ordinary_income=ordinary,
        social_security_income=social_security,
        capital_gains=Decimal("0"),
        early_withdrawal_penalty_base=Decimal("0"),
        year=2026,
    )


def test_taxes_are_negative_outflows() -> None:
    plan = _plan()
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    monthly_gross = Decimal("10_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=[monthly_gross] * horizon)

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    assert isinstance(breakdown, TaxBreakdown)
    assert breakdown.federal_income[0] < Decimal("0")
    assert breakdown.fica_medicare[0] < Decimal("0")
    assert all(t <= Decimal("0") for t in breakdown.stored_total)


def test_annual_federal_tax_uses_year_total_not_per_month_annualized() -> None:
    plan = _plan()
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    # All of year 1's income lands in the first 3 months (e.g. a job ending in March).
    gross = _zeros(horizon)
    monthly = Decimal("40_000.00")
    for month in range(3):
        gross[month] = monthly
    job_income = _job_income(horizon=horizon, person1_gross=gross)
    year_total = monthly * Decimal(3)
    fed_brackets = FEDERAL_BRACKETS["married_filing_jointly"]
    fed_deduction = FEDERAL_STANDARD_DEDUCTION["married_filing_jointly"]
    expected_year_fed = annual_income_tax(
        brackets=fed_brackets,
        standard_deduction=fed_deduction,
        annual_income=year_total,
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    year1_fed = -sum(breakdown.federal_income[0:12], Decimal("0"))
    # Allow sub-cent distribution rounding across the 3 funded months.
    assert abs(year1_fed - expected_year_fed) <= Decimal("0.03")


def test_federal_tax_distributed_proportional_to_monthly_taxable() -> None:
    plan = _plan()
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    gross = _zeros(horizon)
    gross[0] = Decimal("30_000.00")
    gross[1] = Decimal("10_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=gross)

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    # Month 0 has 3x the taxable income of month 1, so it carries ~3x the tax.
    assert breakdown.federal_income[0] == (
        breakdown.federal_income[1] * Decimal(3)
    ).quantize(Decimal("0.01"))


def test_filing_status_changes_federal_tax() -> None:
    timeline_today = date(2026, 1, 1)
    monthly_gross = Decimal("12_000.00")
    single_plan = _plan(filing_status="single")
    mfj_plan = _plan(filing_status="married_filing_jointly")
    single_timeline = Timeline(single_plan, today=timeline_today)
    mfj_timeline = Timeline(mfj_plan, today=timeline_today)
    horizon = single_timeline.horizon_months
    job_income = _job_income(horizon=horizon, person1_gross=[monthly_gross] * horizon)

    single = compute_taxes(
        plan=single_plan,
        timeline=single_timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )
    mfj = compute_taxes(
        plan=mfj_plan,
        timeline=mfj_timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    # MFJ brackets are wider, so the same income owes less federal tax.
    assert mfj.federal_income[0] > single.federal_income[0]


@pytest.mark.parametrize("ss_fraction", [Decimal("0"), Decimal("1")])
def test_pension_income_is_fully_ordinary_regardless_of_ss_fraction(
    ss_fraction: Decimal,
) -> None:
    plan = _plan(ss_taxable_fraction=ss_fraction)
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    pension = _pension(horizon, formula=Decimal("5_000.00"))
    job_income = _job_income(horizon=horizon, person1_gross=_zeros(horizon))
    expected = _expected_tax(
        filing_status="married_filing_jointly",
        state=None,
        ordinary=Decimal("60_000"),
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=pension,
    )

    assert abs(
        _year_total(breakdown.federal_income) - expected.federal_ordinary
    ) <= Decimal("0.06")


@pytest.mark.parametrize("ss_fraction", [Decimal("0"), Decimal("1")])
def test_manual_income_is_fully_ordinary(ss_fraction: Decimal) -> None:
    plan = _plan(ss_taxable_fraction=ss_fraction)
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    pension = _pension(horizon, manual=Decimal("5_000.00"))
    job_income = _job_income(horizon=horizon, person1_gross=_zeros(horizon))
    expected = _expected_tax(
        filing_status="married_filing_jointly",
        state=None,
        ordinary=Decimal("60_000"),
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=pension,
    )

    assert abs(
        _year_total(breakdown.federal_income) - expected.federal_ordinary
    ) <= Decimal("0.06")


@pytest.mark.parametrize(
    ("ss_fraction", "expected_ordinary"),
    [
        (Decimal("0"), Decimal("0")),
        (Decimal("0.85"), Decimal("51_000")),
        (Decimal("1"), Decimal("60_000")),
    ],
)
def test_social_security_uses_ss_taxable_fraction(
    ss_fraction: Decimal, expected_ordinary: Decimal
) -> None:
    plan = _plan(ss_taxable_fraction=ss_fraction)
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    job_income = _job_income(horizon=horizon, person1_gross=_zeros(horizon))
    expected = _expected_tax(
        filing_status="married_filing_jointly",
        state=None,
        ordinary=expected_ordinary,
        social_security=expected_ordinary,
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_ss(horizon, monthly=Decimal("5_000.00")),
        pension=_zero_pension(horizon),
    )

    assert abs(
        _year_total(breakdown.federal_income) - expected.federal_ordinary
    ) <= Decimal("0.06")


def test_job_income_after_deferrals_is_ordinary_and_fica_stays_on_gross() -> None:
    plan = _plan(filing_status="single", residence_state="California")
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    monthly_gross = Decimal("10_000.00")
    monthly_deferred = Decimal("1_000.00")
    job_income = _job_income(
        horizon=horizon,
        person1_gross=[monthly_gross] * horizon,
        person1_ss_covered=[monthly_gross] * horizon,
    )
    expected = _expected_tax(
        filing_status="single",
        state="California",
        ordinary=Decimal("108_000"),
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
        pre_tax_contributions=[monthly_deferred] * horizon,
    )

    assert abs(
        _year_total(breakdown.federal_income) - expected.federal_ordinary
    ) <= Decimal("0.06")
    assert abs(_year_total(breakdown.state_income) - expected.state) <= Decimal("0.06")
    expected_medicare = -(MEDICARE_TAX_RATE * monthly_gross).quantize(Decimal("0.01"))
    expected_social_security = -(SOCIAL_SECURITY_TAX_RATE * monthly_gross).quantize(
        Decimal("0.01")
    )
    assert breakdown.fica_medicare[0] == expected_medicare
    assert breakdown.fica_social_security[0] == expected_social_security


def test_monthly_tax_weights_floor_over_deducted_non_ss_month() -> None:
    plan = _plan(filing_status="single", residence_state=None)
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    gross = _zeros(horizon)
    gross[0] = Decimal("1_000.00")
    for month in range(1, 12):
        gross[month] = Decimal("5_000.00")
    deductions = _zeros(horizon)
    deductions[0] = Decimal("3_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=gross)
    expected = _expected_tax(
        filing_status="single",
        state=None,
        ordinary=Decimal("53_000"),
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
        pre_tax_contributions=deductions,
    )

    assert breakdown.federal_income[0] == Decimal("0.00")
    assert all(value <= Decimal("0.00") for value in breakdown.federal_income)
    assert abs(
        _year_total(breakdown.federal_income) - expected.federal_ordinary
    ) <= Decimal("0.03")


def test_pre_tax_deduction_floor_preserves_social_security_ordinary_and_state_exclusion() -> (
    None
):
    plan = _plan(filing_status="single", residence_state="California")
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    monthly_gross = Decimal("1_000.00")
    monthly_ss = Decimal("2_000.00")
    monthly_deduction = Decimal("1_500.00")
    job_income = _job_income(horizon=horizon, person1_gross=[monthly_gross] * horizon)
    expected = _expected_tax(
        filing_status="single",
        state="California",
        ordinary=Decimal("20_400"),
        social_security=Decimal("20_400"),
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_ss(horizon, monthly=monthly_ss),
        pension=_zero_pension(horizon),
        pre_tax_contributions=[monthly_deduction] * horizon,
    )

    assert abs(
        _year_total(breakdown.federal_income) - expected.federal_ordinary
    ) <= Decimal("0.06")
    assert abs(_year_total(breakdown.state_income) - expected.state) <= Decimal("0.06")
    assert expected.state == Decimal("0.00")
    assert all(value <= Decimal("0.00") for value in breakdown.federal_income)
    assert all(value <= Decimal("0.00") for value in breakdown.state_income)


def test_state_tax_excludes_taxable_social_security() -> None:
    plan = _plan(
        filing_status="single",
        residence_state="California",
        ss_taxable_fraction=Decimal("0.85"),
    )
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    job_income = _job_income(horizon=horizon, person1_gross=_zeros(horizon))
    expected = _expected_tax(
        filing_status="single",
        state="California",
        ordinary=Decimal("111_000"),
        social_security=Decimal("51_000"),
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_ss(horizon, monthly=Decimal("5_000.00")),
        pension=_pension(horizon, formula=Decimal("5_000.00")),
    )

    expected_state = Decimal("1_731.08")
    assert expected.state == expected_state
    assert abs(_year_total(breakdown.state_income) - expected_state) <= Decimal("0.06")
    assert breakdown.state_income[0] < Decimal("0")


def test_state_tax_is_zero_for_social_security_only_income() -> None:
    plan = _plan(
        filing_status="single",
        residence_state="California",
        ss_taxable_fraction=Decimal("0.85"),
    )
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    job_income = _job_income(horizon=horizon, person1_gross=_zeros(horizon))

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_ss(horizon, monthly=Decimal("5_000.00")),
        pension=_zero_pension(horizon),
    )

    assert all(value == Decimal("0.00") for value in breakdown.state_income)
    assert breakdown.federal_income[0] < Decimal("0")


def test_compute_taxes_monthly_state_tax_follows_total_ordinary_share() -> None:
    plan = _plan(
        filing_status="single",
        residence_state="California",
        ss_taxable_fraction=Decimal("0.85"),
    )
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    gross = _zeros(horizon)
    for month in range(6):
        gross[month] = Decimal("10_000.00")
    social_security_series = _zeros(horizon)
    for month in range(6, 12):
        social_security_series[month] = Decimal("3_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=gross)

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_ss_series(social_security_series),
        pension=_zero_pension(horizon),
    )

    expected_annual_state = Decimal("1_731.08")
    assert abs(_year_total(breakdown.state_income) - expected_annual_state) <= Decimal(
        "0.06"
    )
    share_for_month_six = Decimal("2_550") / Decimal("75_300")
    expected_month_six = -(expected_annual_state * share_for_month_six).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    assert breakdown.state_income[6] == expected_month_six


def test_compute_taxes_uses_2026_federal_brackets() -> None:
    plan = _plan(filing_status="single")
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    gross = _zeros(horizon)
    gross[0] = Decimal("100_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=gross)

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    assert breakdown.federal_income[0] == Decimal("-13_170.00")


def test_unmodeled_residence_state_raises() -> None:
    plan = _plan(residence_state="Texas")
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    job_income = _job_income(
        horizon=horizon,
        person1_gross=[Decimal("1_000.00")] * horizon,
    )

    with pytest.raises(ValueError):
        compute_taxes(
            plan=plan,
            timeline=timeline,
            job_income=job_income,
            social_security=_zero_ss(horizon),
            pension=_zero_pension(horizon),
        )


def test_unmodeled_residence_state_raises_with_zero_income() -> None:
    plan = _plan(residence_state="Texas")
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    job_income = _job_income(horizon=horizon, person1_gross=_zeros(horizon))

    with pytest.raises(ValueError):
        compute_taxes(
            plan=plan,
            timeline=timeline,
            job_income=job_income,
            social_security=_zero_ss(horizon),
            pension=_zero_pension(horizon),
        )


def test_fica_medicare_is_flat_rate_on_gross() -> None:
    plan = _plan()
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    monthly_gross = Decimal("10_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=[monthly_gross] * horizon)
    expected = -(MEDICARE_TAX_RATE * monthly_gross).quantize(Decimal("0.01"))

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    assert breakdown.fica_medicare[0] == expected


def test_fica_social_security_caps_at_annual_wage_base() -> None:
    plan = _plan()
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    monthly_gross = Decimal("300_000.00")  # 3.6M/yr exceeds the wage base
    job_income = _job_income(
        horizon=horizon,
        person1_gross=[monthly_gross] * horizon,
        person1_ss_covered=[monthly_gross] * horizon,
    )
    wage_base = statutory_value_for_year(SS_MAX_EARNINGS_BY_YEAR, timeline.today.year)
    expected_year_one = -(SOCIAL_SECURITY_TAX_RATE * wage_base).quantize(
        Decimal("0.01")
    )

    breakdown = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    year_one_ss = sum(breakdown.fica_social_security[0:12], Decimal("0"))
    assert abs(year_one_ss - expected_year_one) <= Decimal("0.01")


def test_no_state_when_residence_state_is_none() -> None:
    plan = _plan(residence_state=None)
    timeline = Timeline(plan, today=date(2026, 1, 1))
    horizon = timeline.horizon_months
    monthly_gross = Decimal("10_000.00")
    job_income = _job_income(horizon=horizon, person1_gross=[monthly_gross] * horizon)

    no_state = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=_zero_ss(horizon),
        pension=_zero_pension(horizon),
    )

    assert all(s == Decimal("0.00") for s in no_state.state_income)
