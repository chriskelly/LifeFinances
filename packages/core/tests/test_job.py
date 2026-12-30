from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from core.job import AgeFactor, FormulaPension, Job, SabbaticalWindow
from core.models import Household, PersonHousehold
from core.repository import PlanRepository
from core.streams import CalendarMonthBoundary, PersonAgeBoundary
from pydantic import ValidationError


def _household_with_person1_jobs(jobs: list[Job]) -> Household:
    return Household(
        person1=PersonHousehold(birth_month=1, birth_year=1980, jobs=jobs),
        person2=PersonHousehold(birth_month=1, birth_year=1982),
    )


def _plan_start(*, year: int = 2026, month: int = 1) -> CalendarMonthBoundary:
    return CalendarMonthBoundary(year=year, month=month)


def _calstrs_pension() -> FormulaPension:
    return FormulaPension(
        service_start=CalendarMonthBoundary(year=2026, month=1),
        claim=PersonAgeBoundary(person="person1", age_months=62 * 12),
        age_factor_table=[AgeFactor(age_months=62 * 12, factor=Decimal("0.02"))],
    )


def test_job_requires_start() -> None:
    with pytest.raises(ValidationError):
        Job.model_validate({"annual_income": "100000"})


def test_job_with_pension_requires_an_end_boundary() -> None:
    with pytest.raises(ValidationError, match="end"):
        Job(
            annual_income=Decimal("100000"),
            start=_plan_start(),
            end=None,
            pension=_calstrs_pension(),
        )


def test_job_with_pension_and_end_is_accepted() -> None:
    end = CalendarMonthBoundary(year=2050, month=6)

    job = Job(
        annual_income=Decimal("100000"),
        start=_plan_start(),
        end=end,
        pension=_calstrs_pension(),
    )

    assert job.end == end


def test_job_rejects_tax_deferred_above_income() -> None:
    income = Decimal("100000")
    too_much_deferred = income + Decimal("1")

    with pytest.raises(ValidationError):
        Job(
            annual_income=income,
            annual_tax_deferred=too_much_deferred,
            start=_plan_start(),
        )


def test_job_allows_tax_deferred_equal_to_income() -> None:
    income = Decimal("100000")

    job = Job(annual_income=income, annual_tax_deferred=income, start=_plan_start())

    assert job.annual_tax_deferred == income


def test_plan_with_jobs_round_trips_through_repository(repo: PlanRepository) -> None:
    plan_id, plan = repo.get_or_create_default()
    annual_income = Decimal("120000")
    job = Job(
        label="Engineer",
        annual_income=annual_income,
        annual_tax_deferred=Decimal("23000"),
        annual_raise=Decimal("0.03"),
        start=_plan_start(year=date.today().year, month=date.today().month),
        end=CalendarMonthBoundary(year=date.today().year + 30, month=1),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=date.today().year + 5, month=1),
                end=CalendarMonthBoundary(year=date.today().year + 5, month=12),
                remaining_fraction=Decimal("0.5"),
            )
        ],
    )
    plan.household.person1.jobs.append(job)

    repo.save(plan_id, plan)
    reloaded = repo.get_by_id(plan_id)

    assert reloaded is not None
    expected_job = job.model_copy(update={"annual_tax_deferred": Decimal(0)})
    assert reloaded.household.person1.jobs == [expected_job]
    assert reloaded.household.person1.jobs[0].annual_income == annual_income
    assert len(reloaded.portfolio.contributions) == 1
    migrated = reloaded.portfolio.contributions[0]
    assert migrated.label == "Engineer"
    assert migrated.annual_amount == Decimal("23000")
    assert migrated.funding == "payroll"
    assert migrated.destination_type == "traditional_401k"


def test_overlapping_sabbatical_windows_rejected() -> None:
    job = Job(
        annual_income=Decimal("100000"),
        start=_plan_start(year=2026, month=1),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=2030, month=1),
                end=CalendarMonthBoundary(year=2030, month=6),
                remaining_fraction=Decimal("0.5"),
            ),
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=2030, month=6),
                end=CalendarMonthBoundary(year=2030, month=12),
                remaining_fraction=Decimal("0"),
            ),
        ],
    )

    with pytest.raises(ValidationError):
        _household_with_person1_jobs([job])


def test_window_outside_explicit_job_bounds_rejected() -> None:
    job_start_year = 2030
    job = Job(
        annual_income=Decimal("100000"),
        start=CalendarMonthBoundary(year=job_start_year, month=1),
        end=CalendarMonthBoundary(year=job_start_year + 5, month=12),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=job_start_year - 1, month=1),
                end=CalendarMonthBoundary(year=job_start_year - 1, month=6),
                remaining_fraction=Decimal("0"),
            )
        ],
    )

    with pytest.raises(ValidationError):
        _household_with_person1_jobs([job])


def test_window_against_open_end_bound_is_accepted() -> None:
    job = Job(
        annual_income=Decimal("100000"),
        start=_plan_start(year=1980, month=1),
        sabbaticals=[
            SabbaticalWindow(
                start=PersonAgeBoundary(person="person1", age_months=720),
                end=PersonAgeBoundary(person="person1", age_months=732),
                remaining_fraction=Decimal("0"),
            )
        ],
    )

    household = _household_with_person1_jobs([job])

    assert household.person1.jobs[0].sabbaticals[0].remaining_fraction == Decimal("0")


def test_cross_person_and_mixed_boundary_kinds_resolve() -> None:
    job = Job(
        annual_income=Decimal("100000"),
        start=_plan_start(year=2026, month=1),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=2030, month=1),
                end=PersonAgeBoundary(person="person2", age_months=720),
                remaining_fraction=Decimal("0.5"),
            )
        ],
    )

    household = _household_with_person1_jobs([job])

    assert len(household.person1.jobs[0].sabbaticals) == 1


def test_sabbatical_window_start_after_end_rejected() -> None:
    job = Job(
        annual_income=Decimal("100000"),
        start=_plan_start(year=2026, month=1),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=2030, month=6),
                end=CalendarMonthBoundary(year=2030, month=1),
                remaining_fraction=Decimal("0"),
            )
        ],
    )

    with pytest.raises(ValidationError, match="start must not be after"):
        _household_with_person1_jobs([job])


def test_sabbatical_window_end_after_job_end_rejected() -> None:
    job = Job(
        annual_income=Decimal("100000"),
        start=_plan_start(year=2026, month=1),
        end=CalendarMonthBoundary(year=2030, month=12),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=2030, month=1),
                end=CalendarMonthBoundary(year=2031, month=1),
                remaining_fraction=Decimal("0"),
            )
        ],
    )

    with pytest.raises(ValidationError, match="ends after"):
        _household_with_person1_jobs([job])
