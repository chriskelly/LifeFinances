from __future__ import annotations

from datetime import date
from decimal import Decimal

from core.accounts import AccountType, Owner
from core.contributions import Contribution
from core.defaults import default_plan
from core.job import Job, SabbaticalWindow
from core.models import Household, PersonHousehold, Plan, Portfolio
from core.streams import CalendarMonthBoundary, TimedStream
from core.timeline import Timeline
from domain.job_income import project_job_income

from domain import MonthlyCashflows, build_monthly_cashflows

from .contribution_fixtures import accounts_for_contributions


def _working_plan() -> Plan:
    base = default_plan()
    today = date(2026, 1, 1)
    plan_start = CalendarMonthBoundary(year=today.year, month=today.month)
    job = Job(
        annual_income=Decimal("120_000"),
        start=plan_start,
        end=CalendarMonthBoundary(year=2045, month=12),
    )
    person1 = PersonHousehold(
        birth_month=1,
        birth_year=1983,
        jobs=[job],
        social_security=base.household.person1.social_security,
    )
    return Plan(
        name="Cashflow Test",
        household=Household(person1=person1, person2=base.household.person2),
        portfolio=Portfolio(current_savings_balance=Decimal("0")),
    )


def test_all_series_have_horizon_length() -> None:
    plan = _working_plan()
    today = date(2026, 1, 1)
    horizon = Timeline(plan, today=today).horizon_months

    cashflows = build_monthly_cashflows(plan, today=today)

    assert isinstance(cashflows, MonthlyCashflows)
    assert len(cashflows.gross_job) == horizon
    assert len(cashflows.gross_social_security) == horizon
    assert len(cashflows.gross_pension) == horizon
    assert len(cashflows.gross_manual) == horizon
    assert len(cashflows.total_gross) == horizon
    assert len(cashflows.net_cashflow) == horizon
    assert len(cashflows.taxes.stored_total) == horizon


def _single_person_plan(*, jobs: list[Job], contributions: list[Contribution]) -> Plan:
    return Plan(
        name="Contribution Cashflow Test",
        household=Household(
            person1=PersonHousehold(
                birth_month=1,
                birth_year=1983,
                jobs=jobs,
            )
        ),
        portfolio=Portfolio(
            current_savings_balance=Decimal("100_000"),
            accounts=accounts_for_contributions(contributions),
            contributions=contributions,
        ),
    )


def _payroll_row(
    *, annual_amount: Decimal, destination_type: AccountType, owner: Owner = "person1"
) -> Contribution:
    return Contribution(
        annual_amount=annual_amount,
        destination_type=destination_type,
        owner=owner,
        funding="payroll",
    )


def _savings_row(
    *, annual_amount: Decimal, destination_type: AccountType, owner: Owner = "person1"
) -> Contribution:
    return Contribution(
        annual_amount=annual_amount,
        destination_type=destination_type,
        owner=owner,
        funding="savings",
    )


def _job(*, annual_income: Decimal = Decimal("120_000")) -> Job:
    today = date(2026, 1, 1)
    return Job(
        annual_income=annual_income,
        start=CalendarMonthBoundary(year=today.year, month=today.month),
    )


def test_net_cashflow_is_total_gross_plus_negative_taxes_minus_contributions() -> None:
    plan = _working_plan()
    today = date(2026, 1, 1)

    cashflows = build_monthly_cashflows(plan, today=today)

    for month in range(len(cashflows.net_cashflow)):
        expected = (
            cashflows.total_gross[month]
            + cashflows.taxes.stored_total[month]
            - cashflows.total_contributions[month]
        )
        assert cashflows.net_cashflow[month] == expected
        assert (
            cashflows.net_cashflow[month] + cashflows.total_contributions[month]
            == cashflows.total_gross[month] + cashflows.taxes.stored_total[month]
        )


def test_total_gross_sums_all_income_components() -> None:
    plan = _working_plan()
    today = date(2026, 1, 1)

    cashflows = build_monthly_cashflows(plan, today=today)

    for month in range(len(cashflows.total_gross)):
        expected = (
            cashflows.gross_job[month]
            + cashflows.gross_social_security[month]
            + cashflows.gross_pension[month]
            + cashflows.gross_manual[month]
        )
        assert cashflows.total_gross[month] == expected


def test_manual_income_stream_appears_in_gross_manual() -> None:
    plan = _working_plan()
    monthly_amount = Decimal("2_000.00")
    today = date(2026, 1, 1)
    plan_start = CalendarMonthBoundary(year=today.year, month=today.month)
    plan.manual_income_streams = [
        TimedStream(label="rental", monthly_amount=monthly_amount, start=plan_start)
    ]

    cashflows = build_monthly_cashflows(plan, today=today)

    assert cashflows.gross_manual[0] == monthly_amount


def test_sabbatical_reduced_income_lowers_taxes() -> None:
    today = date(2026, 1, 1)
    career_end = CalendarMonthBoundary(year=2045, month=12)
    break_start = CalendarMonthBoundary(year=2027, month=1)
    break_end = CalendarMonthBoundary(year=2027, month=12)
    base = default_plan()

    def plan_with(job: Job) -> Plan:
        person1 = PersonHousehold(birth_month=1, birth_year=1983, jobs=[job])
        return Plan(
            name="Sabbatical Cashflow",
            household=Household(person1=person1, person2=base.household.person2),
            portfolio=Portfolio(current_savings_balance=Decimal("0")),
        )

    plan_start = CalendarMonthBoundary(year=today.year, month=today.month)
    no_break = plan_with(
        Job(annual_income=Decimal("120_000"), start=plan_start, end=career_end)
    )
    with_break = plan_with(
        Job(
            annual_income=Decimal("120_000"),
            start=plan_start,
            end=career_end,
            sabbaticals=[
                SabbaticalWindow(
                    start=break_start,
                    end=break_end,
                    remaining_fraction=Decimal("0"),
                )
            ],
        )
    )

    no_break_cashflows = build_monthly_cashflows(no_break, today=today)
    with_break_cashflows = build_monthly_cashflows(with_break, today=today)

    # During the sabbatical year the lower taxable income means lower (less negative) tax.
    sabbatical_month = Timeline(with_break, today=today).index_of(break_start)
    assert (
        with_break_cashflows.taxes.stored_total[sabbatical_month]
        > (no_break_cashflows.taxes.stored_total[sabbatical_month])
    )


def test_payroll_traditional_reduces_taxes_while_roth_does_not() -> None:
    today = date(2026, 1, 1)
    traditional_plan = _single_person_plan(
        jobs=[_job()],
        contributions=[
            _payroll_row(
                annual_amount=Decimal("12_000"),
                destination_type="traditional_401k",
            )
        ],
    )
    roth_plan = _single_person_plan(
        jobs=[_job()],
        contributions=[
            _payroll_row(
                annual_amount=Decimal("12_000"),
                destination_type="roth_401k",
            )
        ],
    )

    traditional = build_monthly_cashflows(traditional_plan, today=today)
    roth = build_monthly_cashflows(roth_plan, today=today)

    assert traditional.taxes.federal_income[0] > roth.taxes.federal_income[0]
    assert traditional.taxes.fica_medicare[0] == roth.taxes.fica_medicare[0]
    assert (
        traditional.taxes.fica_social_security[0] == roth.taxes.fica_social_security[0]
    )
    assert traditional.gross_job[0] == Decimal("10000.00")
    assert roth.gross_job[0] == Decimal("10000.00")
    assert traditional.total_payroll_actual[0] == Decimal("1000.00")
    assert roth.total_payroll_actual[0] == Decimal("1000.00")
    assert traditional.total_contributions[0] == Decimal("1000.00")
    assert roth.total_contributions[0] == Decimal("1000.00")
    assert traditional.net_cashflow[0] > roth.net_cashflow[0]


def test_monthly_cashflow_contribution_shape_totals_and_conservation() -> None:
    plan = _single_person_plan(
        jobs=[_job()],
        contributions=[
            _payroll_row(
                annual_amount=Decimal("12_000"), destination_type="traditional_401k"
            ),
            _savings_row(
                annual_amount=Decimal("6_000"), destination_type="traditional_ira"
            ),
            _savings_row(annual_amount=Decimal("3_000"), destination_type="roth_ira"),
            _savings_row(annual_amount=Decimal("2_000"), destination_type="taxable"),
        ],
    )
    today = date(2026, 1, 1)
    horizon = Timeline(plan, today=today).horizon_months

    cashflows = build_monthly_cashflows(plan, today=today)

    assert [series.row_index for series in cashflows.contributions] == [0, 1, 2, 3]
    assert [series.funding for series in cashflows.contributions] == [
        "payroll",
        "savings",
        "savings",
        "savings",
    ]
    assert [series.destination_type for series in cashflows.contributions] == [
        "traditional_401k",
        "traditional_ira",
        "roth_ira",
        "taxable",
    ]
    for series in cashflows.contributions:
        assert len(series.requested) == horizon
        assert len(series.actual) == horizon
        assert all(value >= Decimal("0.00") for value in series.requested)
        assert all(value >= Decimal("0.00") for value in series.actual)
    payroll = cashflows.contributions[0]
    assert cashflows.total_payroll_requested == payroll.requested
    assert cashflows.total_payroll_actual == payroll.actual
    for month in (0, 11, horizon - 1):
        assert cashflows.total_contributions[month] == sum(
            (series.actual[month] for series in cashflows.contributions),
            Decimal(0),
        )
        assert (
            cashflows.net_cashflow[month] + cashflows.total_contributions[month]
            == cashflows.total_gross[month] + cashflows.taxes.stored_total[month]
        )


def test_savings_traditional_funds_first_and_tax_benefit_helps_later_rows_only() -> (
    None
):
    today = date(2026, 1, 1)
    plans = [
        _savings_row(annual_amount=Decimal("20_000"), destination_type="roth_ira"),
        _savings_row(
            annual_amount=Decimal("120_000"), destination_type="traditional_ira"
        ),
        _savings_row(annual_amount=Decimal("12_000"), destination_type="taxable"),
    ]
    plan = _single_person_plan(jobs=[_job()], contributions=plans)
    no_savings_plan = _single_person_plan(jobs=[_job()], contributions=[])

    cashflows = build_monthly_cashflows(plan, today=today)
    baseline = build_monthly_cashflows(no_savings_plan, today=today)

    roth, traditional, taxable = cashflows.contributions
    initial_taxes = baseline.taxes.stored_total[0]
    surplus_before_savings = cashflows.total_gross[0] + initial_taxes
    assert traditional.requested[0] == Decimal("10000.00")
    assert traditional.requested[0] > surplus_before_savings
    assert traditional.actual[0] == surplus_before_savings
    tax_benefit = cashflows.taxes.stored_total[0] - initial_taxes
    assert tax_benefit > Decimal("0.00")
    assert traditional.actual[0] == min(
        traditional.requested[0], surplus_before_savings
    )
    assert traditional.actual[0] < min(
        traditional.requested[0], surplus_before_savings + tax_benefit
    )
    assert roth.actual[0] == min(roth.requested[0], max(Decimal("0.00"), tax_benefit))
    assert roth.actual[0] > Decimal("0.00")
    remaining = max(Decimal("0.00"), tax_benefit - roth.actual[0])
    assert taxable.actual[0] == min(taxable.requested[0], remaining)


def test_after_tax_savings_rows_fund_in_list_order_and_clamp() -> None:
    today = date(2026, 1, 1)
    plan = _single_person_plan(
        jobs=[_job(annual_income=Decimal("24_000"))],
        contributions=[
            _savings_row(annual_amount=Decimal("18_000"), destination_type="taxable"),
            _savings_row(annual_amount=Decimal("18_000"), destination_type="roth_ira"),
        ],
    )

    cashflows = build_monthly_cashflows(plan, today=today)

    first, second = cashflows.contributions
    surplus = cashflows.total_gross[0] + cashflows.taxes.stored_total[0]
    assert first.requested[0] == Decimal("1500.00")
    assert second.requested[0] == Decimal("1500.00")
    assert first.actual[0] == min(first.requested[0], surplus)
    assert first.actual[0] == Decimal("1500.00")
    remaining = max(Decimal("0.00"), surplus - first.actual[0])
    assert second.actual[0] == min(second.requested[0], remaining)
    assert second.actual[0] < second.requested[0]
    assert cashflows.net_cashflow[0] == max(
        Decimal("0.00"), remaining - second.actual[0]
    )


def test_negative_surplus_funds_no_savings_rows_and_leaves_negative_net_cashflow() -> (
    None
):
    today = date(2026, 1, 1)
    plan = _single_person_plan(
        jobs=[_job(annual_income=Decimal("60_000"))],
        contributions=[
            _payroll_row(
                annual_amount=Decimal("60_000"),
                destination_type="traditional_401k",
            ),
            _savings_row(
                annual_amount=Decimal("12_000"), destination_type="traditional_ira"
            ),
        ],
    )

    cashflows = build_monthly_cashflows(plan, today=today)

    payroll, savings = cashflows.contributions
    assert payroll.actual[0] == Decimal("5000.00")
    assert payroll.requested[0] == Decimal("5000.00")
    assert savings.actual[0] == Decimal("0.00")
    assert cashflows.total_contributions[0] == Decimal("5000.00")
    assert cashflows.net_cashflow[0] < Decimal("0.00")
    assert (
        cashflows.net_cashflow[0] + cashflows.total_contributions[0]
        == cashflows.total_gross[0] + cashflows.taxes.stored_total[0]
    )


def test_savings_rows_request_flat_monthly_amount_through_retirement_surplus() -> None:
    today = date(2026, 1, 1)
    plan = _single_person_plan(
        jobs=[
            Job(
                annual_income=Decimal("120_000"),
                start=CalendarMonthBoundary(year=today.year, month=today.month),
                end=CalendarMonthBoundary(year=2027, month=12),
            )
        ],
        contributions=[
            _savings_row(annual_amount=Decimal("6_000"), destination_type="roth_ira")
        ],
    )
    plan.manual_income_streams = [
        TimedStream(
            label="pension-like manual income",
            monthly_amount=Decimal("2_000"),
            start=CalendarMonthBoundary(year=today.year, month=today.month),
        )
    ]
    horizon = Timeline(plan, today=today).horizon_months

    cashflows = build_monthly_cashflows(plan, today=today)

    assert len(cashflows.contributions) == 1
    series = cashflows.contributions[0]
    assert series.requested[0] == Decimal("500.00")
    assert series.requested[horizon - 1] == Decimal("500.00")
    assert series.actual[0] == Decimal("500.00")
    assert series.actual[horizon - 1] == Decimal("500.00")
    assert cashflows.total_contributions[0] == series.actual[0]
    assert cashflows.net_cashflow[0] > Decimal("0.00")


def test_zero_amount_payroll_and_savings_rows_keep_zero_series_in_plan_order() -> None:
    plan = _single_person_plan(
        jobs=[_job()],
        contributions=[
            _savings_row(
                annual_amount=Decimal("0"), destination_type="traditional_ira"
            ),
            _payroll_row(
                annual_amount=Decimal("0"), destination_type="traditional_401k"
            ),
        ],
    )
    today = date(2026, 1, 1)
    timeline = Timeline(plan, today=today)
    horizon = timeline.horizon_months

    cashflows = build_monthly_cashflows(plan, today=today)
    projection = project_job_income(plan, timeline)

    assert [series.row_index for series in cashflows.contributions] == [0, 1]
    assert [series.funding for series in cashflows.contributions] == [
        "savings",
        "payroll",
    ]
    for series in cashflows.contributions:
        assert series.requested == [Decimal("0.00")] * horizon
        assert series.actual == [Decimal("0.00")] * horizon
    assert cashflows.total_contributions == [Decimal("0.00")] * horizon
    assert len(projection.payroll_contributions) == 1
    payroll_series = projection.payroll_contributions[0]
    assert payroll_series.row_index == 1
    assert payroll_series.requested == [Decimal("0.00")] * horizon
    assert payroll_series.actual == [Decimal("0.00")] * horizon
    assert projection.total_payroll_requested == [Decimal("0.00")] * horizon
    assert projection.total_payroll_actual == [Decimal("0.00")] * horizon


def test_domain_ignores_legacy_job_deferral_without_contribution_rows() -> None:
    today = date(2026, 1, 1)
    start = CalendarMonthBoundary(year=today.year, month=today.month)
    legacy_plan = _single_person_plan(
        jobs=[
            Job(
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("12_000"),
                start=start,
            )
        ],
        contributions=[],
    )
    clean_plan = _single_person_plan(
        jobs=[Job(annual_income=Decimal("120_000"), start=start)],
        contributions=[],
    )

    legacy = build_monthly_cashflows(legacy_plan, today=today)
    clean = build_monthly_cashflows(clean_plan, today=today)
    projection = project_job_income(legacy_plan, Timeline(legacy_plan, today=today))

    assert legacy.contributions == []
    assert legacy.total_contributions == clean.total_contributions
    assert legacy.total_payroll_actual == clean.total_payroll_actual
    assert legacy.taxes.stored_total == clean.taxes.stored_total
    assert legacy.net_cashflow == clean.net_cashflow
    assert projection.payroll_contributions == []
    assert projection.total_pre_tax_payroll == [Decimal("0.00")] * len(
        legacy.net_cashflow
    )
    assert legacy_plan.household.person1.jobs[0].annual_tax_deferred == Decimal("12000")
