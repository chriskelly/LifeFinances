from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from core.accounts import Account
from core.contributions import Contribution
from core.defaults import default_plan
from core.job import Job
from core.models import Household, InflationConfig, PersonHousehold, Plan, Portfolio
from core.streams import CalendarMonthBoundary, TimedStream
from simulation.buckets import ProcessedAccount
from simulation.market_data.inflation import annual_to_monthly
from simulation.mertons import effective_mertons
from simulation.preprocess import ProcessedPlan, preprocess
from simulation.risk import risk_tolerance_to_rra, rra_by_month

from domain import build_monthly_cashflows


def _spending_plan(*, streams: list[TimedStream], annual_inflation: Decimal):
    plan = default_plan()
    plan.inflation = InflationConfig(mode="manual", manual_annual_rate=annual_inflation)
    plan.extra_essential_spending = streams
    return plan


def test_real_essential_spending_is_not_deflated() -> None:
    amount = Decimal("1_000")
    annual_inflation = Decimal("0.12")
    today = date(2026, 1, 1)
    sample_month = 12
    stream = TimedStream(
        monthly_amount=amount,
        start=CalendarMonthBoundary(year=today.year, month=today.month),
        is_nominal=False,
    )

    processed = preprocess(
        _spending_plan(streams=[stream], annual_inflation=annual_inflation),
        today=today,
    )

    assert processed.essential_real[sample_month] == pytest.approx(float(amount))


def test_nominal_essential_spending_is_deflated() -> None:
    amount = Decimal("1_000")
    annual_inflation = Decimal("0.12")
    today = date(2026, 1, 1)
    sample_month = 12
    monthly_inflation = annual_to_monthly(float(annual_inflation))
    expected = float(amount) / ((1.0 + monthly_inflation) ** sample_month)
    stream = TimedStream(
        monthly_amount=amount,
        start=CalendarMonthBoundary(year=today.year, month=today.month),
        is_nominal=True,
    )

    processed = preprocess(
        _spending_plan(streams=[stream], annual_inflation=annual_inflation),
        today=today,
    )

    assert processed.essential_real[sample_month] == pytest.approx(expected)


def test_mixed_spending_streams_are_converted_before_summing() -> None:
    real_amount = Decimal("1_000")
    nominal_amount = Decimal("500")
    annual_inflation = Decimal("0.12")
    today = date(2026, 1, 1)
    sample_month = 12
    monthly_inflation = annual_to_monthly(float(annual_inflation))
    deflator = (1.0 + monthly_inflation) ** sample_month
    expected = float(real_amount) + float(nominal_amount) / deflator
    start = CalendarMonthBoundary(year=today.year, month=today.month)
    streams = [
        TimedStream(monthly_amount=real_amount, start=start, is_nominal=False),
        TimedStream(monthly_amount=nominal_amount, start=start, is_nominal=True),
    ]

    processed = preprocess(
        _spending_plan(streams=streams, annual_inflation=annual_inflation),
        today=today,
    )

    assert processed.essential_real[sample_month] == pytest.approx(expected)


def _manual_income_plan(*, streams: list[TimedStream], annual_inflation: Decimal):
    plan = default_plan()
    plan.inflation = InflationConfig(mode="manual", manual_annual_rate=annual_inflation)
    plan.manual_income_streams = streams
    return plan


def test_real_manual_income_is_not_deflated() -> None:
    amount = Decimal("1_000")
    annual_inflation = Decimal("0.12")
    today = date(2026, 1, 1)
    sample_month = 12
    stream = TimedStream(
        monthly_amount=amount,
        start=CalendarMonthBoundary(year=today.year, month=today.month),
        is_nominal=False,
    )

    processed = preprocess(
        _manual_income_plan(streams=[stream], annual_inflation=annual_inflation),
        today=today,
    )

    assert processed.income_real[sample_month] == pytest.approx(float(amount))
    assert processed.manual_gross_real[sample_month] == pytest.approx(float(amount))


def test_nominal_manual_income_is_deflated() -> None:
    amount = Decimal("1_000")
    annual_inflation = Decimal("0.12")
    today = date(2026, 1, 1)
    sample_month = 12
    monthly_inflation = annual_to_monthly(float(annual_inflation))
    expected = float(amount) / ((1.0 + monthly_inflation) ** sample_month)
    stream = TimedStream(
        monthly_amount=amount,
        start=CalendarMonthBoundary(year=today.year, month=today.month),
        is_nominal=True,
    )

    processed = preprocess(
        _manual_income_plan(streams=[stream], annual_inflation=annual_inflation),
        today=today,
    )

    assert processed.income_real[sample_month] == pytest.approx(expected)
    assert processed.manual_gross_real[sample_month] == pytest.approx(expected)


def _job_only_plan(
    *,
    annual_income: Decimal,
    annual_raise: Decimal,
    annual_inflation: Decimal,
) -> Plan:
    base = default_plan()
    today = date(2026, 1, 1)
    start = CalendarMonthBoundary(year=today.year, month=today.month)
    person1 = PersonHousehold(
        birth_month=base.household.person1.birth_month,
        birth_year=base.household.person1.birth_year,
        max_age_years=base.household.person1.max_age_years,
        jobs=[
            Job(
                annual_income=annual_income,
                annual_raise=annual_raise,
                start=start,
                social_security_eligible=False,
            )
        ],
    )
    return Plan(
        name="Job Only",
        household=Household(person1=person1),
        portfolio=base.portfolio,
        inflation=InflationConfig(mode="manual", manual_annual_rate=annual_inflation),
    )


def test_real_job_income_is_flat_when_annual_raise_is_zero() -> None:
    # A job with no real raise (annual_raise=0) keeps constant today's-dollars
    # income, so real net income must not drift with inflation.
    annual_inflation = Decimal("0.05")
    plan = _job_only_plan(
        annual_income=Decimal("120_000"),
        annual_raise=Decimal("0"),
        annual_inflation=annual_inflation,
    )
    today = date(2026, 1, 1)
    sample_month = 36

    processed = preprocess(plan, today=today)

    assert processed.income_real[0] > 0
    assert processed.income_real[sample_month] == pytest.approx(
        processed.income_real[0]
    )


def test_real_job_income_grows_at_annual_raise() -> None:
    # `annual_raise` is an above-inflation (real) raise: even with inflation
    # higher than the raise, real net income grows at the raise rate.
    annual_raise = Decimal("0.03")
    plan = _job_only_plan(
        annual_income=Decimal("120_000"),
        annual_raise=annual_raise,
        annual_inflation=Decimal("0.05"),
    )
    today = date(2026, 1, 1)
    sample_month = 36
    years = sample_month // 12

    processed = preprocess(plan, today=today)

    expected_ratio = float((Decimal(1) + annual_raise) ** years)
    assert processed.income_real[sample_month] / processed.income_real[0] == (
        pytest.approx(expected_ratio, rel=0.03)
    )


def test_preprocess_shapes_and_basic_invariants():
    plan = default_plan()
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    months = processed.months
    assert isinstance(processed, ProcessedPlan)
    assert processed.income_real.shape == (months,)
    assert processed.total_contributions.shape == (months,)
    assert processed.total_payroll_requested.shape == (months,)
    assert processed.total_payroll_actual.shape == (months,)
    assert processed.contributions == ()
    assert processed.essential_real.shape == (months,)
    assert processed.discretionary_real.shape == (months,)
    assert processed.stock_allocation_total_portfolio.shape == (months,)
    assert processed.spending_tilt.shape == (months,)
    assert processed.cumulative_1_plus_g_over_1_plus_r.shape == (months,)
    assert processed.npv_income_without_current.shape == (months,)
    assert processed.npv_contributions_without_current.shape == (months,)
    # Allocation is a fraction in [0, 1].
    assert np.all(processed.stock_allocation_total_portfolio >= 0.0)
    assert np.all(processed.stock_allocation_total_portfolio <= 1.0)
    assert processed.gross_job.shape == (months,)
    assert processed.gross_social_security.shape == (months,)
    assert processed.gross_pension.shape == (months,)
    assert processed.gross_manual.shape == (months,)
    assert processed.taxes.shape == (months,)


def _contribution_plan() -> Plan:
    base = default_plan()
    today = date(2026, 1, 1)
    start = CalendarMonthBoundary(year=today.year, month=today.month)
    job = Job(
        annual_income=Decimal("120_000"),
        start=start,
        social_security_eligible=False,
    )
    account = Account(
        account_type="traditional_401k",
        owner="person1",
        balance=Decimal(0),
        basis=Decimal(0),
    )
    contribution = Contribution(
        annual_amount=Decimal("12_000"),
        destination_type="traditional_401k",
        owner="person1",
        funding="payroll",
    )
    return Plan(
        name="Contribution Plan",
        household=Household(
            person1=PersonHousehold(
                birth_month=base.household.person1.birth_month,
                birth_year=base.household.person1.birth_year,
                max_age_years=base.household.person1.max_age_years,
                jobs=[job],
            )
        ),
        portfolio=Portfolio(
            current_savings_balance=Decimal("100_000"),
            accounts=[account],
            contributions=[contribution],
        ),
    )


def test_preprocess_maps_contribution_series_and_split_npv() -> None:
    plan = _contribution_plan()
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)
    cashflows = build_monthly_cashflows(plan, today=today)

    assert processed.income_real[0] == pytest.approx(float(cashflows.net_cashflow[0]))
    assert processed.total_contributions[0] == pytest.approx(
        float(cashflows.total_contributions[0])
    )
    assert processed.total_payroll_requested[0] == pytest.approx(1000.0)
    assert processed.total_payroll_actual[0] == pytest.approx(1000.0)
    assert len(processed.contributions) == 1
    series = processed.contributions[0]
    assert series.row_index == 0
    assert series.owner == "person1"
    assert series.funding == "payroll"
    assert series.destination_type == "traditional_401k"
    assert series.requested[0] == pytest.approx(1000.0)
    assert series.actual[0] == pytest.approx(1000.0)
    assert series.requested.shape == (processed.months,)
    assert series.actual.shape == (processed.months,)
    assert processed.accounts == (
        ProcessedAccount(
            index=0,
            account_type="traditional_401k",
            owner="person1",
            balance=0.0,
            basis=0.0,
        ),
        ProcessedAccount(
            index=1,
            account_type="taxable",
            owner="joint",
            balance=100_000.0,
            basis=0.0,
        ),
    )
    assert processed.starting_balance == pytest.approx(100_000.0)

    one_over = 1.0 / (1.0 + processed.monthly_planning_bonds)
    expected_income_npv = sum(
        processed.income_real[k] * one_over**k for k in range(1, processed.months)
    )
    expected_contribution_npv = sum(
        processed.total_contributions[k] * one_over**k
        for k in range(1, processed.months)
    )
    assert processed.npv_contributions_without_current[0] > 0.0
    assert processed.npv_income_without_current[0] == pytest.approx(
        expected_income_npv, rel=1e-9, abs=1e-9
    )
    assert processed.npv_contributions_without_current[0] == pytest.approx(
        expected_contribution_npv, rel=1e-9, abs=1e-9
    )


def _portfolio_plan(
    *,
    accounts: list[Account],
    legacy_balance: Decimal = Decimal("100_000"),
    contributions: list[Contribution] | None = None,
) -> Plan:
    base = default_plan()
    return base.model_copy(
        update={
            "portfolio": Portfolio(
                current_savings_balance=legacy_balance,
                accounts=accounts,
                contributions=[] if contributions is None else contributions,
            )
        }
    )


def _account(
    *,
    account_type: str = "taxable",
    owner: str = "joint",
    balance: str = "0",
    basis: str = "0",
) -> Account:
    return Account.model_validate(
        {
            "account_type": account_type,
            "owner": owner,
            "balance": Decimal(balance),
            "basis": Decimal(basis),
        }
    )


def test_preprocess_synthesizes_legacy_balance_into_taxable_joint_account() -> None:
    plan = default_plan()
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert processed.accounts == (
        ProcessedAccount(
            index=0,
            account_type="taxable",
            owner="joint",
            balance=500_000.0,
            basis=0.0,
        ),
    )
    assert processed.starting_balance == pytest.approx(500_000.0)


def test_preprocess_preserves_zero_balance_accounts_before_synthesized_taxable() -> (
    None
):
    plan = _portfolio_plan(
        accounts=[_account(account_type="traditional_401k", owner="person1")],
        legacy_balance=Decimal("100_000"),
    )
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert processed.accounts == (
        ProcessedAccount(
            index=0,
            account_type="traditional_401k",
            owner="person1",
            balance=0.0,
            basis=0.0,
        ),
        ProcessedAccount(
            index=1,
            account_type="taxable",
            owner="joint",
            balance=100_000.0,
            basis=0.0,
        ),
    )
    assert processed.starting_balance == pytest.approx(100_000.0)


def test_preprocess_uses_positive_accounts_and_ignores_legacy_balance() -> None:
    plan = _portfolio_plan(
        accounts=[
            _account(
                account_type="traditional_401k",
                owner="person1",
                balance="50_000",
            )
        ],
        legacy_balance=Decimal("999_000"),
    )
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert processed.accounts == (
        ProcessedAccount(
            index=0,
            account_type="traditional_401k",
            owner="person1",
            balance=50_000.0,
            basis=0.0,
        ),
        ProcessedAccount(
            index=1,
            account_type="taxable",
            owner="joint",
            balance=0.0,
            basis=0.0,
        ),
    )
    assert processed.starting_balance == pytest.approx(50_000.0)


def test_preprocess_keeps_existing_taxable_account_and_ignores_legacy() -> None:
    plan = _portfolio_plan(
        accounts=[
            _account(
                account_type="taxable",
                owner="person1",
                balance="30_000",
                basis="10_000",
            )
        ],
        legacy_balance=Decimal("999_000"),
    )
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert processed.accounts == (
        ProcessedAccount(
            index=0,
            account_type="taxable",
            owner="person1",
            balance=30_000.0,
            basis=10_000.0,
        ),
    )
    assert processed.starting_balance == pytest.approx(30_000.0)


def test_preprocess_accounts_are_indexed_from_normalized_portfolio_order() -> None:
    plan = _portfolio_plan(
        accounts=[
            _account(
                account_type="roth_ira",
                owner="person2",
                balance="12_345.5",
                basis="20_000",
            ),
            _account(
                account_type="taxable",
                owner="joint",
                balance="50_000",
                basis="25_000",
            ),
        ],
        legacy_balance=Decimal("999_000"),
    )
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert processed.accounts == (
        ProcessedAccount(
            index=0,
            account_type="roth_ira",
            owner="person2",
            balance=12_345.5,
            basis=20_000.0,
        ),
        ProcessedAccount(
            index=1,
            account_type="taxable",
            owner="joint",
            balance=50_000.0,
            basis=25_000.0,
        ),
    )


def test_preprocess_contribution_total_matches_series_actual_sum() -> None:
    plan = _portfolio_plan(
        accounts=[
            _account(account_type="traditional_ira", owner="person1"),
            _account(account_type="taxable", owner="joint"),
        ],
        legacy_balance=Decimal(0),
        contributions=[
            Contribution(
                annual_amount=Decimal("12_000"),
                destination_type="traditional_ira",
                owner="person1",
            ),
            Contribution(
                annual_amount=Decimal("6_000"),
                destination_type="taxable",
                owner="joint",
            ),
        ],
    )
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert len(processed.contributions) == 2
    for month in range(processed.months):
        routed = sum(series.actual[month] for series in processed.contributions)
        assert processed.total_contributions[month] == pytest.approx(routed)


def test_legacy_npv_zero_when_no_legacy_target():
    plan = default_plan()
    expected_legacy_target = Decimal(0)
    plan.legacy_target = expected_legacy_target
    today = date(2026, 1, 1)

    processed = preprocess(plan, today=today)

    assert np.allclose(processed.legacy_npv, 0.0)


def test_default_legacy_stock_allocation_uses_tpaw_legacy_delta():
    # Pinned: the legacy carve is invested at the age-20 tolerance plus TPAW's
    # default legacy delta of 2, with no time preference or spending tilt.
    plan = default_plan()
    today = date(2026, 1, 1)
    expected_rra = risk_tolerance_to_rra(
        float(plan.risk.risk_tolerance_at_20 + Decimal(2))
    )

    processed = preprocess(plan, today=today)

    planning = processed.planning_resolved
    expected = effective_mertons(
        annual_bond_return=planning.annual_bonds,
        annual_equity_premium=planning.annual_stocks - planning.annual_bonds,
        annual_variance_stocks=planning.annual_stock_log_variance,
        rra=expected_rra,
        time_preference=0.0,
        annual_additional_spending_tilt=0.0,
    )
    assert processed.legacy_stock_allocation == pytest.approx(expected.stock_allocation)


def test_age_glide_rra_tracks_person_with_latest_end_date_not_highest_max_age():
    # Regression guard: the age-glide RRA must be driven by whichever person's
    # plan ends *latest in absolute calendar time* (matching
    # core.timeline.horizon_months's own criterion: birth_year + max_age_years),
    # not by whoever has the numerically larger max_age_years. person1 here has
    # the higher max_age_years but an earlier absolute end date (born earlier);
    # person2 has the lower max_age_years but ends later and therefore defines
    # both the simulation horizon and the age-glide reference.
    plan = default_plan()
    plan.household.person1 = PersonHousehold(
        birth_month=1, birth_year=1960, max_age_years=90
    )
    plan.household.person2 = PersonHousehold(
        birth_month=1, birth_year=1990, max_age_years=85
    )
    plan.risk.delta_at_max_age = Decimal(10)
    today = date(2026, 1, 1)
    person2 = plan.household.person2
    person2_current_age_months = (today.year - person2.birth_year) * 12 + (
        today.month - person2.birth_month
    )
    person2_max_age_months = person2.max_age_years * 12

    processed = preprocess(plan, today=today)

    expected_rra = rra_by_month(
        plan.risk,
        num_months=processed.months,
        current_age_months=person2_current_age_months,
        max_age_months=person2_max_age_months,
    )
    assert np.allclose(processed.rra, expected_rra)


def test_cashflow_horizon_mismatch_raises_value_error(monkeypatch):
    import sys

    # `simulation/__init__.py` re-exports the `preprocess` function under the
    # same name as this submodule, shadowing `simulation.preprocess` as a
    # package attribute — so fetch the real module via sys.modules instead of
    # `import simulation.preprocess as ...`.
    preprocess_module = sys.modules["simulation.preprocess"]

    plan = default_plan()
    today = date(2026, 1, 1)

    class _MismatchedCashflows:
        net_cashflow = [0.0]  # deliberately shorter than the real horizon

    monkeypatch.setattr(
        preprocess_module,
        "build_monthly_cashflows",
        lambda plan, *, today: _MismatchedCashflows(),
    )

    with pytest.raises(ValueError, match="horizon"):
        preprocess(plan, today=today)


def test_negative_planning_bond_return_raises_value_error():
    invalid_return = Decimal("-1.5")
    plan = default_plan()
    plan.planning_returns.preset = "fixed"
    plan.planning_returns.expected_annual_return_bonds = invalid_return
    today = date(2026, 1, 1)

    with pytest.raises(ValueError, match="bond"):
        preprocess(plan, today=today)


def test_negative_planning_stock_return_raises_value_error():
    invalid_return = Decimal("-1.5")
    plan = default_plan()
    plan.planning_returns.preset = "fixed"
    plan.planning_returns.expected_annual_return_stocks = invalid_return
    today = date(2026, 1, 1)

    with pytest.raises(ValueError, match="stock"):
        preprocess(plan, today=today)
