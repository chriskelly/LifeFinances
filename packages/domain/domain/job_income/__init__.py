"""Job income: compile jobs into projected monthly cashflow series."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from core.accounts import ACCOUNT_TREATMENTS
from core.job import Job
from core.models import PersonHousehold, Plan
from core.timeline import Timeline
from pydantic import BaseModel

from domain.contributions import ContributionSeries
from domain.job_income.compile import project_job_gross

_CENTS = Decimal("0.01")


def _add(left: list[Decimal], right: list[Decimal]) -> list[Decimal]:
    return [a + b for a, b in zip(left, right, strict=True)]


def _zeroes(horizon: int) -> list[Decimal]:
    return [Decimal("0.00")] * horizon


class PersonJobIncome(BaseModel):
    gross: list[Decimal]
    ss_covered_gross: list[Decimal]


class JobIncomeProjection(BaseModel):
    person1: PersonJobIncome
    person2: PersonJobIncome | None = None
    total_gross: list[Decimal]
    total_ss_covered_gross: list[Decimal]
    payroll_contributions: list[ContributionSeries]
    total_payroll_requested: list[Decimal]
    total_payroll_actual: list[Decimal]
    total_pre_tax_payroll: list[Decimal]


def _project_person_entries(
    person: PersonHousehold, timeline: Timeline
) -> list[tuple[Job, list[Decimal]]]:
    return [(job, project_job_gross(job, timeline)) for job in person.jobs]


def _person_income(
    entries: list[tuple[Job, list[Decimal]]], horizon: int
) -> PersonJobIncome:
    gross = _zeroes(horizon)
    ss_covered = _zeroes(horizon)
    for job, job_gross in entries:
        gross = _add(gross, job_gross)
        if job.social_security_eligible:
            ss_covered = _add(ss_covered, job_gross)
    return PersonJobIncome(gross=gross, ss_covered_gross=ss_covered)


def _earning_annual_income(
    entries: list[tuple[Job, list[Decimal]]], horizon: int
) -> list[Decimal]:
    annual = _zeroes(horizon)
    for job, job_gross in entries:
        if job.annual_income <= 0:
            continue
        for month, value in enumerate(job_gross):
            if value > 0:
                annual[month] += job.annual_income
    return annual


def _row_requested(
    *,
    annual_amount: Decimal,
    owner_gross: list[Decimal],
    earning_annual: list[Decimal],
) -> list[Decimal]:
    requested = _zeroes(len(owner_gross))
    if annual_amount <= 0:
        return requested
    for month, gross in enumerate(owner_gross):
        base = earning_annual[month]
        if base <= 0 or gross <= 0:
            continue
        fraction = annual_amount / base
        amount = (gross * fraction).quantize(_CENTS, rounding=ROUND_HALF_UP)
        requested[month] = max(amount, Decimal("0.00"))
    return requested


def _sum_series(series: list[list[Decimal]], horizon: int) -> list[Decimal]:
    total = _zeroes(horizon)
    for values in series:
        total = _add(total, values)
    return total


def project_job_income(plan: Plan, timeline: Timeline) -> JobIncomeProjection:
    horizon = timeline.horizon_months
    person1_entries = _project_person_entries(plan.household.person1, timeline)
    partner = plan.household.person2
    person2_entries = (
        _project_person_entries(partner, timeline) if partner is not None else None
    )
    person1 = _person_income(person1_entries, horizon)
    person2 = (
        _person_income(person2_entries, horizon)
        if person2_entries is not None
        else None
    )

    owner_entries: dict[str, list[tuple[Job, list[Decimal]]]] = {
        "person1": person1_entries
    }
    owner_gross: dict[str, list[Decimal]] = {"person1": person1.gross}
    if person2 is not None and person2_entries is not None:
        owner_entries["person2"] = person2_entries
        owner_gross["person2"] = person2.gross

    payroll_rows = [
        (row_index, row)
        for row_index, row in enumerate(plan.portfolio.contributions)
        if row.funding == "payroll"
    ]
    requested_by_row = {row_index: _zeroes(horizon) for row_index, _ in payroll_rows}
    actual_by_row = {row_index: _zeroes(horizon) for row_index, _ in payroll_rows}

    for owner in ("person1", "person2"):
        entries = owner_entries.get(owner)
        if entries is None:
            continue
        gross = owner_gross[owner]
        earning_annual = _earning_annual_income(entries, horizon)
        owner_rows = [
            (row_index, row) for row_index, row in payroll_rows if row.owner == owner
        ]
        remaining = list(gross)
        for row_index, row in owner_rows:
            requested = _row_requested(
                annual_amount=row.annual_amount,
                owner_gross=gross,
                earning_annual=earning_annual,
            )
            requested_by_row[row_index] = requested
            actual = _zeroes(horizon)
            for month in range(horizon):
                available = max(remaining[month], Decimal("0.00"))
                funded = min(requested[month], available)
                actual[month] = funded
                remaining[month] = available - funded
            actual_by_row[row_index] = actual

    payroll_contributions = [
        ContributionSeries(
            row_index=row_index,
            owner=row.owner,
            funding=row.funding,
            destination_type=row.destination_type,
            requested=requested_by_row[row_index],
            actual=actual_by_row[row_index],
        )
        for row_index, row in payroll_rows
    ]

    total_payroll_requested = _sum_series(
        [series.requested for series in payroll_contributions], horizon
    )
    total_payroll_actual = _sum_series(
        [series.actual for series in payroll_contributions], horizon
    )
    total_pre_tax_payroll = _sum_series(
        [
            series.actual
            for series, (_, row) in zip(
                payroll_contributions, payroll_rows, strict=True
            )
            if ACCOUNT_TREATMENTS[row.destination_type] == "traditional"
        ],
        horizon,
    )

    total_gross = person1.gross
    total_ss_covered_gross = person1.ss_covered_gross
    if person2 is not None:
        total_gross = _add(total_gross, person2.gross)
        total_ss_covered_gross = _add(total_ss_covered_gross, person2.ss_covered_gross)

    return JobIncomeProjection(
        person1=person1,
        person2=person2,
        total_gross=total_gross,
        total_ss_covered_gross=total_ss_covered_gross,
        payroll_contributions=payroll_contributions,
        total_payroll_requested=total_payroll_requested,
        total_payroll_actual=total_payroll_actual,
        total_pre_tax_payroll=total_pre_tax_payroll,
    )
