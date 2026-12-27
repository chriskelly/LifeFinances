"""Income, pension, Social Security, and tax domain logic."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from core.accounts import ACCOUNT_TREATMENTS
from core.models import Plan
from core.timeline import Timeline
from pydantic import BaseModel

from domain.contributions import ContributionSeries
from domain.job_income import project_job_income
from domain.pension import project_pension
from domain.social_security import project_social_security
from domain.taxes import TaxBreakdown, compute_taxes

_CENTS = Decimal("0.01")


class MonthlyCashflows(BaseModel):
    gross_job: list[Decimal]
    gross_social_security: list[Decimal]
    gross_pension: list[Decimal]
    gross_manual: list[Decimal]
    total_gross: list[Decimal]
    taxes: TaxBreakdown
    net_cashflow: list[Decimal]
    contributions: list[ContributionSeries]
    total_payroll_requested: list[Decimal]
    total_payroll_actual: list[Decimal]
    total_contributions: list[Decimal]


def _monthly_request(annual_amount: Decimal) -> Decimal:
    return (annual_amount / Decimal(12)).quantize(_CENTS, rounding=ROUND_HALF_UP)


def build_monthly_cashflows(
    plan: Plan, *, today: date | None = None
) -> MonthlyCashflows:
    timeline = Timeline(plan, today=today)
    horizon = timeline.horizon_months
    job_income = project_job_income(plan, timeline)
    social_security = project_social_security(plan, timeline, job_income)
    pension = project_pension(plan, timeline, job_income)
    taxes = compute_taxes(
        plan=plan,
        timeline=timeline,
        job_income=job_income,
        social_security=social_security,
        pension=pension,
        pre_tax_contributions=job_income.total_pre_tax_payroll,
    )

    gross_job = job_income.total_gross
    gross_social_security = social_security.total
    gross_pension = pension.formula
    gross_manual = pension.manual
    total_gross = [
        gross_job[m] + gross_social_security[m] + gross_pension[m] + gross_manual[m]
        for m in range(horizon)
    ]

    payroll_by_row = {
        series.row_index: series for series in job_income.payroll_contributions
    }
    requested_by_row: dict[int, list[Decimal]] = {}
    actual_by_row: dict[int, list[Decimal]] = {}
    for row_index, row in enumerate(plan.portfolio.contributions):
        if row.funding == "payroll":
            payroll_series = payroll_by_row[row_index]
            requested_by_row[row_index] = list(payroll_series.requested)
            actual_by_row[row_index] = list(payroll_series.actual)
        else:
            monthly = _monthly_request(row.annual_amount)
            requested_by_row[row_index] = [monthly] * horizon
            actual_by_row[row_index] = [Decimal("0.00")] * horizon

    pre_tax_series = list(job_income.total_pre_tax_payroll)
    surplus = [
        total_gross[m] + taxes.stored_total[m] - job_income.total_payroll_actual[m]
        for m in range(horizon)
    ]

    savings_rows = [
        (row_index, row)
        for row_index, row in enumerate(plan.portfolio.contributions)
        if row.funding == "savings"
    ]
    traditional_rows = [
        (row_index, row)
        for row_index, row in savings_rows
        if ACCOUNT_TREATMENTS[row.destination_type] == "traditional"
    ]
    after_tax_rows = [
        (row_index, row)
        for row_index, row in savings_rows
        if ACCOUNT_TREATMENTS[row.destination_type] != "traditional"
    ]

    savings_traditional = [Decimal("0.00")] * horizon
    for row_index, _ in traditional_rows:
        requested = requested_by_row[row_index]
        actual = actual_by_row[row_index]
        for month in range(horizon):
            available = max(surplus[month], Decimal("0.00"))
            funded = min(requested[month], available)
            actual[month] = funded
            surplus[month] -= funded
            savings_traditional[month] += funded
        new_taxes = compute_taxes(
            plan=plan,
            timeline=timeline,
            job_income=job_income,
            social_security=social_security,
            pension=pension,
            pre_tax_contributions=[
                pre_tax_series[m] + savings_traditional[m] for m in range(horizon)
            ],
        )
        for month in range(horizon):
            surplus[month] += new_taxes.stored_total[month] - taxes.stored_total[month]
        taxes = new_taxes

    for row_index, _ in after_tax_rows:
        requested = requested_by_row[row_index]
        actual = actual_by_row[row_index]
        for month in range(horizon):
            available = max(surplus[month], Decimal("0.00"))
            funded = min(requested[month], available)
            actual[month] = funded
            surplus[month] -= funded

    contributions = [
        ContributionSeries(
            row_index=row_index,
            owner=row.owner,
            funding=row.funding,
            destination_type=row.destination_type,
            requested=requested_by_row[row_index],
            actual=actual_by_row[row_index],
        )
        for row_index, row in enumerate(plan.portfolio.contributions)
    ]
    total_contributions = [
        sum(
            (actual_by_row[row_index][month] for row_index in actual_by_row),
            Decimal("0.00"),
        )
        for month in range(horizon)
    ]

    return MonthlyCashflows(
        gross_job=gross_job,
        gross_social_security=gross_social_security,
        gross_pension=gross_pension,
        gross_manual=gross_manual,
        total_gross=total_gross,
        taxes=taxes,
        net_cashflow=list(surplus),
        contributions=contributions,
        total_payroll_requested=list(job_income.total_payroll_requested),
        total_payroll_actual=list(job_income.total_payroll_actual),
        total_contributions=total_contributions,
    )
