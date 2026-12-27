from __future__ import annotations

from datetime import date
from decimal import Decimal

from core.accounts import Account
from core.contributions import Contribution
from core.defaults import default_plan
from core.job import Job, SabbaticalWindow
from core.models import Household, PersonHousehold, Plan, Portfolio
from core.streams import CalendarMonthBoundary, TimedStream
from core.timeline import Timeline, add_months, project_stream
from domain.job_income import project_job_income
from domain.job_income.compile import project_job_gross

_TIMELINE_TODAY = date(2026, 1, 1)


def _timeline() -> Timeline:
    return Timeline(default_plan(), today=_TIMELINE_TODAY)


def _plan_start() -> CalendarMonthBoundary:
    return CalendarMonthBoundary(year=_TIMELINE_TODAY.year, month=_TIMELINE_TODAY.month)


def test_single_job_matches_growth_curve() -> None:
    timeline = _timeline()
    annual_income = Decimal("120000")
    rate = Decimal("0.12")
    job = Job(annual_income=annual_income, annual_raise=rate, start=_plan_start())

    gross = project_job_gross(job, timeline)

    reference = project_stream(
        TimedStream(
            monthly_amount=annual_income / Decimal(12),
            start=_plan_start(),
            annual_growth_rate=rate,
        ),
        timeline,
    )
    assert gross == reference


def test_full_break_zeroes_window_and_resumes_on_curve() -> None:
    timeline = _timeline()
    annual_income = Decimal("120000")
    rate = Decimal("0.12")
    break_start_index = 12
    break_end_index = 23
    resume_index = break_end_index + 1
    start_y, start_m = add_months(
        timeline.today.year, timeline.today.month, break_start_index
    )
    end_y, end_m = add_months(
        timeline.today.year, timeline.today.month, break_end_index
    )
    job = Job(
        annual_income=annual_income,
        annual_raise=rate,
        start=_plan_start(),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=start_y, month=start_m),
                end=CalendarMonthBoundary(year=end_y, month=end_m),
                remaining_fraction=Decimal("0"),
            )
        ],
    )

    gross = project_job_gross(job, timeline)

    no_break = project_job_gross(
        Job(annual_income=annual_income, annual_raise=rate, start=_plan_start()),
        timeline,
    )
    assert gross[break_start_index] == Decimal("0.00")
    assert gross[break_end_index] == Decimal("0.00")
    assert gross[resume_index] == no_break[resume_index]


def test_partial_reduction_scales_window() -> None:
    timeline = _timeline()
    annual_income = Decimal("120000")
    remaining = Decimal("0.5")
    window_index = 6
    win_y, win_m = add_months(timeline.today.year, timeline.today.month, window_index)
    job = Job(
        annual_income=annual_income,
        start=_plan_start(),
        sabbaticals=[
            SabbaticalWindow(
                start=CalendarMonthBoundary(year=win_y, month=win_m),
                end=CalendarMonthBoundary(year=win_y, month=win_m),
                remaining_fraction=remaining,
            )
        ],
    )

    gross = project_job_gross(job, timeline)

    full_monthly = (annual_income / Decimal(12)).quantize(Decimal("0.01"))
    assert gross[window_index] == (full_monthly * remaining).quantize(Decimal("0.01"))


def _accounts_for(contributions: list[Contribution]) -> list[Account]:
    accounts: list[Account] = []
    seen: set[tuple[str, str]] = set()
    for contribution in contributions:
        key = (contribution.owner, contribution.destination_type)
        if key in seen:
            continue
        seen.add(key)
        accounts.append(
            Account(
                account_type=contribution.destination_type,
                owner=contribution.owner,
                balance=Decimal(0),
                basis=Decimal(0),
            )
        )
    return accounts


def _plan_with_jobs(
    person1_jobs: list[Job],
    person2_jobs: list[Job],
    *,
    contributions: list[Contribution] | None = None,
    person2_present: bool = True,
) -> Plan:
    base = default_plan()
    base_person2 = base.household.person2
    assert base_person2 is not None
    rows = list(contributions or [])
    person2 = None
    if person2_present:
        person2 = PersonHousehold(
            birth_month=base_person2.birth_month,
            birth_year=base_person2.birth_year,
            max_age_years=base_person2.max_age_years,
            jobs=person2_jobs,
        )
    return Plan(
        name=base.name,
        household=Household(
            person1=PersonHousehold(
                birth_month=base.household.person1.birth_month,
                birth_year=base.household.person1.birth_year,
                max_age_years=base.household.person1.max_age_years,
                jobs=person1_jobs,
            ),
            person2=person2,
        ),
        portfolio=Portfolio(
            current_savings_balance=base.portfolio.current_savings_balance,
            accounts=_accounts_for(rows),
            contributions=rows,
        ),
    )


def test_concurrent_jobs_sum_per_person() -> None:
    timeline = _timeline()
    income_a = Decimal("60000")
    income_b = Decimal("36000")
    plan = _plan_with_jobs(
        [
            Job(annual_income=income_a, start=_plan_start()),
            Job(annual_income=income_b, start=_plan_start()),
        ],
        [],
    )

    projection = project_job_income(plan, timeline)

    expected_month0 = (income_a / Decimal(12) + income_b / Decimal(12)).quantize(
        Decimal("0.01")
    )
    assert projection.person1.gross[0] == expected_month0


def test_non_ss_covered_job_excluded_from_ss_series() -> None:
    timeline = _timeline()
    covered = Decimal("60000")
    uncovered = Decimal("48000")
    plan = _plan_with_jobs(
        [
            Job(
                annual_income=covered,
                start=_plan_start(),
                social_security_eligible=True,
            ),
            Job(
                annual_income=uncovered,
                start=_plan_start(),
                social_security_eligible=False,
            ),
        ],
        [],
    )

    projection = project_job_income(plan, timeline)

    assert projection.person1.gross[0] == (
        covered / Decimal(12) + uncovered / Decimal(12)
    ).quantize(Decimal("0.01"))
    assert projection.person1.ss_covered_gross[0] == (covered / Decimal(12)).quantize(
        Decimal("0.01")
    )


def test_payroll_contribution_matches_legacy_single_job_scaling() -> None:
    timeline = _timeline()
    income = Decimal("100000")
    amount = Decimal("20000")
    rate = Decimal("0.12")
    contribution = Contribution(
        annual_amount=amount,
        destination_type="traditional_401k",
        owner="person1",
        funding="payroll",
    )
    plan = _plan_with_jobs(
        [
            Job(
                annual_income=income,
                annual_raise=rate,
                start=_plan_start(),
            )
        ],
        [],
        contributions=[contribution],
    )

    projection = project_job_income(plan, timeline)

    series = projection.payroll_contributions[0]
    assert series.row_index == 0
    assert series.owner == "person1"
    assert series.funding == "payroll"
    assert series.destination_type == "traditional_401k"
    fraction = amount / income
    expected0 = ((income / Decimal(12)).quantize(Decimal("0.01")) * fraction).quantize(
        Decimal("0.01")
    )
    expected12 = (projection.total_gross[12] * fraction).quantize(Decimal("0.01"))
    assert series.requested[0] == expected0
    assert series.actual[0] == expected0
    assert series.requested[12] == expected12
    assert series.actual[12] == expected12
    assert projection.total_payroll_requested[0] == expected0
    assert projection.total_payroll_actual[0] == expected0
    assert projection.total_pre_tax_payroll[0] == expected0


def test_payroll_contribution_scales_with_partial_and_full_sabbaticals() -> None:
    timeline = _timeline()
    start = _plan_start()
    partial_start_year, partial_start_month = add_months(2027, 1, 0)
    sabbaticals = [
        SabbaticalWindow(
            start=CalendarMonthBoundary(year=2027, month=1),
            end=CalendarMonthBoundary(year=2027, month=12),
            remaining_fraction=Decimal("0.5"),
        ),
        SabbaticalWindow(
            start=CalendarMonthBoundary(year=2028, month=1),
            end=CalendarMonthBoundary(year=2028, month=12),
            remaining_fraction=Decimal("0"),
        ),
    ]
    contribution = Contribution(
        annual_amount=Decimal("12000"),
        destination_type="traditional_401k",
        owner="person1",
        funding="payroll",
    )
    plan = _plan_with_jobs(
        [
            Job(
                annual_income=Decimal("120000"),
                start=start,
                sabbaticals=sabbaticals,
            )
        ],
        [],
        contributions=[contribution],
    )

    projection = project_job_income(plan, timeline)

    series = projection.payroll_contributions[0]
    partial_index = timeline.index_of(
        CalendarMonthBoundary(year=partial_start_year, month=partial_start_month)
    )
    full_index = timeline.index_of(CalendarMonthBoundary(year=2028, month=6))
    assert partial_index == 12
    assert series.requested[0] == Decimal("1000.00")
    expected_partial = (
        projection.total_gross[partial_index] * Decimal("0.1")
    ).quantize(Decimal("0.01"))
    assert projection.total_gross[partial_index] == Decimal("5000.00")
    assert series.requested[partial_index] == expected_partial
    assert series.actual[partial_index] == expected_partial
    assert projection.total_gross[full_index] == Decimal("0.00")
    assert series.requested[full_index] == Decimal("0.00")
    assert series.actual[full_index] == Decimal("0.00")


def test_payroll_denominator_uses_earning_jobs_only() -> None:
    timeline = _timeline()
    contribution = Contribution(
        annual_amount=Decimal("12000"),
        destination_type="traditional_401k",
        owner="person1",
        funding="payroll",
    )
    plan = _plan_with_jobs(
        [
            Job(annual_income=Decimal("120000"), start=_plan_start()),
            Job(
                annual_income=Decimal("120000"),
                start=CalendarMonthBoundary(year=2031, month=1),
            ),
            Job(
                annual_income=Decimal("100000"),
                start=CalendarMonthBoundary(year=2010, month=1),
                end=CalendarMonthBoundary(year=2020, month=12),
            ),
        ],
        [],
        contributions=[contribution],
    )

    projection = project_job_income(plan, timeline)

    series = projection.payroll_contributions[0]
    future_index = timeline.index_of(CalendarMonthBoundary(year=2031, month=1))
    assert series.requested[0] == Decimal("1000.00")
    assert series.requested[future_index - 1] == Decimal("1000.00")
    assert projection.total_gross[future_index] == Decimal("20000.00")
    assert series.requested[future_index] == Decimal("1000.00")
    assert series.requested[future_index + 12] == Decimal("1000.00")


def test_payroll_contribution_clamps_in_list_order() -> None:
    timeline = _timeline()
    contributions = [
        Contribution(
            annual_amount=Decimal("48000"),
            destination_type="traditional_401k",
            owner="person1",
            funding="payroll",
        ),
        Contribution(
            annual_amount=Decimal("48000"),
            destination_type="roth_401k",
            owner="person1",
            funding="payroll",
        ),
    ]
    plan = _plan_with_jobs(
        [Job(annual_income=Decimal("60000"), start=_plan_start())],
        [],
        contributions=contributions,
    )

    projection = project_job_income(plan, timeline)

    first, second = projection.payroll_contributions
    assert first.row_index == 0
    assert second.row_index == 1
    assert first.requested[0] == Decimal("4000.00")
    assert second.requested[0] == Decimal("4000.00")
    assert first.actual[0] == Decimal("4000.00")
    assert second.actual[0] == Decimal("1000.00")
    assert projection.total_payroll_requested[0] == Decimal("8000.00")
    assert projection.total_payroll_actual[0] == Decimal("5000.00")
    assert projection.total_pre_tax_payroll[0] == Decimal("4000.00")


def test_absent_person_and_zero_income_owner_get_zero_series_in_plan_order() -> None:
    timeline = _timeline()
    contributions = [
        Contribution(
            annual_amount=Decimal("5000"),
            destination_type="traditional_401k",
            owner="person2",
            funding="payroll",
        ),
        Contribution(
            annual_amount=Decimal("5000"),
            destination_type="traditional_401k",
            owner="person1",
            funding="payroll",
        ),
    ]
    plan = _plan_with_jobs(
        [Job(annual_income=Decimal("0"), start=_plan_start())],
        [],
        contributions=contributions,
        person2_present=False,
    )

    projection = project_job_income(plan, timeline)

    assert projection.person2 is None
    assert [series.row_index for series in projection.payroll_contributions] == [0, 1]
    for series in projection.payroll_contributions:
        assert all(value == Decimal("0.00") for value in series.requested)
        assert all(value == Decimal("0.00") for value in series.actual)
    assert all(value == Decimal("0.00") for value in projection.total_payroll_requested)
    assert all(value == Decimal("0.00") for value in projection.total_payroll_actual)
    assert all(value == Decimal("0.00") for value in projection.total_pre_tax_payroll)


def test_household_totals_equal_sum_of_persons() -> None:
    timeline = _timeline()
    income1 = Decimal("90000")
    income2 = Decimal("72000")
    plan = _plan_with_jobs(
        [Job(annual_income=income1, start=_plan_start())],
        [Job(annual_income=income2, start=_plan_start())],
    )

    projection = project_job_income(plan, timeline)

    person2_projection = projection.person2
    assert person2_projection is not None
    assert projection.total_gross[0] == (
        projection.person1.gross[0] + person2_projection.gross[0]
    )
