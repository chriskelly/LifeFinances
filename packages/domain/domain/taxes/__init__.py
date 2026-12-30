from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from core.models import Plan
from core.timeline import Timeline
from pydantic import BaseModel

from domain.job_income import JobIncomeProjection
from domain.pension import PensionProjection
from domain.social_security import SocialSecurityProjection
from domain.statutory.social_security import (
    SS_MAX_EARNINGS_BY_YEAR,
    statutory_value_for_year,
)
from domain.statutory.taxes import (
    MEDICARE_TAX_RATE,
    SOCIAL_SECURITY_TAX_RATE,
)
from domain.taxes.kernel import AnnualTaxBreakdown, annual_tax

_CENTS = Decimal("0.01")


class TaxBreakdown(BaseModel):
    federal_income: list[Decimal]
    state_income: list[Decimal]
    fica_medicare: list[Decimal]
    fica_social_security: list[Decimal]
    stored_total: list[Decimal]  # sum of components; snapshot at compute time


def _indices_by_year(timeline: Timeline) -> dict[int, list[int]]:
    grouped: dict[int, list[int]] = {}
    for month_index in range(timeline.horizon_months):
        year = timeline.month_boundary(month_index).year
        grouped.setdefault(year, []).append(month_index)
    return grouped


def _fica_social_security(
    job_income: JobIncomeProjection, timeline: Timeline
) -> list[Decimal]:
    horizon = timeline.horizon_months
    wage_base = statutory_value_for_year(SS_MAX_EARNINGS_BY_YEAR, timeline.today.year)
    person_series = tuple(
        person.ss_covered_gross
        for person in (job_income.person1, job_income.person2)
        if person is not None
    )
    series = [Decimal("0.00")] * horizon
    cumulative: dict[tuple[int, int], Decimal] = {}
    for month_index in range(horizon):
        year = timeline.month_boundary(month_index).year
        month_tax = Decimal(0)
        for person_idx, covered in enumerate(person_series):
            key = (person_idx, year)
            accrued = cumulative.get(key, Decimal(0))
            remaining = max(wage_base - accrued, Decimal(0))
            taxable = min(covered[month_index], remaining)
            month_tax += SOCIAL_SECURITY_TAX_RATE * taxable
            cumulative[key] = accrued + covered[month_index]
        series[month_index] = -month_tax.quantize(_CENTS, rounding=ROUND_HALF_UP)
    return series


def compute_taxes(
    *,
    plan: Plan,
    timeline: Timeline,
    job_income: JobIncomeProjection,
    social_security: SocialSecurityProjection,
    pension: PensionProjection,
    pre_tax_contributions: Sequence[Decimal] | None = None,
) -> TaxBreakdown:
    horizon = timeline.horizon_months
    if horizon <= 0:
        return TaxBreakdown(
            federal_income=[],
            state_income=[],
            fica_medicare=[],
            fica_social_security=[],
            stored_total=[],
        )

    household = plan.household
    filing = household.resolved_filing_status
    ss_fraction = household.ss_taxable_fraction
    state = household.residence_state
    deductions = (
        [Decimal("0.00")] * horizon
        if pre_tax_contributions is None
        else list(pre_tax_contributions)
    )

    taxable_social_security = [amount * ss_fraction for amount in social_security.total]
    non_ss_before_deduction = [
        gross + pension_income
        for gross, pension_income in zip(
            job_income.total_gross, pension.stored_total, strict=True
        )
    ]
    weighted_ordinary = [
        taxable_social_security[m]
        + max(Decimal("0.00"), non_ss_before_deduction[m] - deductions[m])
        for m in range(horizon)
    ]

    federal = [Decimal("0.00")] * horizon
    state_income = [Decimal("0.00")] * horizon
    for year, indices in _indices_by_year(timeline).items():
        year_social_security = sum(
            (taxable_social_security[m] for m in indices), Decimal(0)
        )
        year_non_ss = sum((non_ss_before_deduction[m] for m in indices), Decimal(0))
        year_deduction = sum((deductions[m] for m in indices), Decimal(0))
        allowed_deduction = min(year_deduction, year_non_ss)
        year_ordinary = year_social_security + year_non_ss - allowed_deduction
        # Call the kernel even for zero-income years so validation still runs.
        breakdown = annual_tax(
            filing_status=filing,
            state=state,
            ordinary_income=year_ordinary,
            social_security_income=year_social_security,
            capital_gains=Decimal(0),
            early_withdrawal_penalty_base=Decimal(0),
            year=year,
        )
        if year_ordinary <= 0:
            continue
        year_weight = sum((weighted_ordinary[m] for m in indices), Decimal(0))
        year_federal = breakdown.federal_ordinary + breakdown.federal_capital_gains
        for month_index in indices:
            share = weighted_ordinary[month_index] / year_weight
            federal[month_index] = -(year_federal * share).quantize(
                _CENTS, rounding=ROUND_HALF_UP
            )
            state_income[month_index] = -(breakdown.state * share).quantize(
                _CENTS, rounding=ROUND_HALF_UP
            )

    medicare = [
        -(MEDICARE_TAX_RATE * gross).quantize(_CENTS, rounding=ROUND_HALF_UP)
        for gross in job_income.total_gross
    ]
    fica_social_security = _fica_social_security(job_income, timeline)
    stored_total = [
        f + s + m + ss
        for f, s, m, ss in zip(
            federal, state_income, medicare, fica_social_security, strict=True
        )
    ]

    return TaxBreakdown(
        federal_income=federal,
        state_income=state_income,
        fica_medicare=medicare,
        fica_social_security=fica_social_security,
        stored_total=stored_total,
    )
