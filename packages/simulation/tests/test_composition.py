from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from core.accounts import Account
from core.contributions import Contribution
from core.defaults import default_plan
from core.job import Job
from core.models import Household, PersonHousehold, Plan, Portfolio
from core.streams import CalendarMonthBoundary, TimedStream
from simulation.composition import (
    NetIncomeBySource,
    WealthBySource,
    prorate_net_income_by_source,
    real_net_income_by_source,
    wealth_by_income_source,
)
from simulation.preprocess import ProcessedPlan, preprocess


def _plan_with_job_income(*, manual_is_nominal: bool | None = None) -> Plan:
    """Minimal plan with positive gross job income across the horizon.

    `manual_is_nominal` adds one manual income stream on that basis, so the
    real/nominal correction shared by `preprocess` and `wealth_by_income_source`
    is actually exercised (with no manual streams the correction is identically
    zero and reconciliation passes whether or not it is applied).
    """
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
    manual_streams = (
        []
        if manual_is_nominal is None
        else [
            TimedStream(
                label="rental",
                monthly_amount=Decimal("2_000"),
                start=plan_start,
                is_nominal=manual_is_nominal,
            )
        ]
    )
    return Plan(
        name="Composition Integration",
        household=Household(person1=person1, person2=base.household.person2),
        portfolio=Portfolio(current_savings_balance=Decimal("500_000")),
        manual_income_streams=manual_streams,
    )


def _npv_including_current_closed_form(
    real_series: np.ndarray, *, one_over: float
) -> np.ndarray:
    """Independent expected NPV: sum of each month's real value discounted back.

    Deliberately does NOT call the production `backward_npv_including_current`
    so the reconciliation test verifies composition's discounting rather than
    trivially restating the helper it uses internally.
    """
    months = len(real_series)
    return np.array(
        [
            sum(real_series[k] * one_over ** (k - m) for k in range(m, months))
            for m in range(months)
        ],
        dtype=np.float64,
    )


def test_prorated_nets_sum_to_net_cashflow_when_gross_positive():
    gross_job = np.array([80.0], dtype=np.float64)
    gross_ss = np.array([20.0], dtype=np.float64)
    gross_pension = np.array([0.0], dtype=np.float64)
    gross_manual = np.array([0.0], dtype=np.float64)
    # Domain stores taxes as non-positive.
    taxes = np.array([-10.0], dtype=np.float64)
    total_gross = gross_job + gross_ss + gross_pension + gross_manual
    net_cashflow = total_gross + taxes

    nets = prorate_net_income_by_source(
        gross_job=gross_job,
        gross_social_security=gross_ss,
        gross_pension=gross_pension,
        gross_manual=gross_manual,
        taxes=taxes,
    )

    summed = nets.job + nets.social_security + nets.pension + nets.manual
    np.testing.assert_allclose(summed, net_cashflow)


def test_proration_zero_gross_month_yields_zero_nets():
    zeros = np.array([0.0], dtype=np.float64)
    taxes = np.array([-5.0], dtype=np.float64)  # residual tax ignored for composition

    nets = prorate_net_income_by_source(
        gross_job=zeros,
        gross_social_security=zeros.copy(),
        gross_pension=zeros.copy(),
        gross_manual=zeros.copy(),
        taxes=taxes,
    )

    for series in (nets.job, nets.social_security, nets.pension, nets.manual):
        np.testing.assert_allclose(series, zeros)


def test_wealth_by_source_sums_to_independently_discounted_combined_income():
    months = 4
    # total_gross is positive every month, so combined nets == net cashflow and
    # the wealth bands must reconcile with the combined-income NPV.
    gross_job = np.array([100.0, 100.0, 0.0, 0.0], dtype=np.float64)
    gross_ss = np.array([0.0, 0.0, 50.0, 50.0], dtype=np.float64)
    zeros = np.zeros(months, dtype=np.float64)
    taxes = np.array([-20.0, -20.0, -5.0, -5.0], dtype=np.float64)
    monthly_bond = 0.01
    one_over = 1.0 / (1.0 + monthly_bond)

    wealth = wealth_by_income_source(
        gross_job=gross_job,
        gross_social_security=gross_ss,
        gross_pension=zeros,
        gross_manual=zeros,
        taxes=taxes,
        monthly_bond_rate=monthly_bond,
        manual_gross_real=zeros,
    )

    combined_real = gross_job + gross_ss + taxes
    expected_total = _npv_including_current_closed_form(
        combined_real, one_over=one_over
    )

    actual_total = wealth.job + wealth.social_security + wealth.pension + wealth.manual
    np.testing.assert_allclose(actual_total, expected_total)


def test_proration_zero_gross_months_stay_zero_across_horizon():
    # Composition intentionally drops residual taxes when a month has no gross
    # income (spec §7.1): those months contribute nothing to any wealth band.
    months = 3
    zeros = np.zeros(months, dtype=np.float64)
    taxes = np.array([-5.0, -3.0, -1.0], dtype=np.float64)

    nets = prorate_net_income_by_source(
        gross_job=zeros,
        gross_social_security=zeros.copy(),
        gross_pension=zeros.copy(),
        gross_manual=zeros.copy(),
        taxes=taxes,
    )

    for series in (nets.job, nets.social_security, nets.pension, nets.manual):
        np.testing.assert_allclose(series, zeros)


def test_real_net_income_by_source_sums_to_real_net_cashflow():
    months = 3
    gross_job = np.array([100.0, 100.0, 0.0], dtype=np.float64)
    gross_social_security = np.array([0.0, 60.0, 50.0], dtype=np.float64)
    gross_pension = np.array([0.0, 20.0, 0.0], dtype=np.float64)
    gross_manual = np.array([0.0, 20.0, 0.0], dtype=np.float64)
    # Month 1 tax is 25% of its gross — a deliberately large share.
    taxes = np.array([-30.0, -50.0, -5.0], dtype=np.float64)
    manual_gross_real = np.zeros(months, dtype=np.float64)
    total_gross = gross_job + gross_social_security + gross_pension + gross_manual

    flows = real_net_income_by_source(
        gross_job=gross_job,
        gross_social_security=gross_social_security,
        gross_pension=gross_pension,
        gross_manual=gross_manual,
        taxes=taxes,
        manual_gross_real=manual_gross_real,
    )

    # Real net cashflow (== preprocess's income_real): the domain already
    # produces today's-dollars amounts, so no deflation — only the manual
    # streams' own real/nominal basis correction.
    expected_total = (total_gross + taxes) + (manual_gross_real - gross_manual)
    summed = flows.job + flows.social_security + flows.pension + flows.manual
    positive_gross = total_gross > 0.0
    assert np.any(positive_gross)
    np.testing.assert_allclose(summed[positive_gross], expected_total[positive_gross])


def test_real_net_income_by_source_applies_manual_basis_adjustment():
    # Only manual income, so all tax lands on the manual source, and a nominal
    # basis makes manual_gross_real differ from the own-basis gross_manual.
    months = 2
    gross_manual = np.array([120.0, 120.0], dtype=np.float64)
    zeros = np.zeros(months, dtype=np.float64)
    taxes = np.array([-30.0, -30.0], dtype=np.float64)
    manual_gross_real = np.array([150.0, 150.0], dtype=np.float64)
    total_gross = gross_manual

    flows = real_net_income_by_source(
        gross_job=zeros,
        gross_social_security=zeros.copy(),
        gross_pension=zeros.copy(),
        gross_manual=gross_manual,
        taxes=taxes,
        manual_gross_real=manual_gross_real,
    )

    share_manual = gross_manual / total_gross
    expected_manual = (gross_manual + taxes * share_manual) + (
        manual_gross_real - gross_manual
    )
    np.testing.assert_allclose(flows.manual, expected_manual)
    for series in (flows.job, flows.social_security, flows.pension):
        np.testing.assert_allclose(series, zeros)


def test_both_income_helpers_return_net_income_by_source():
    gross_job = np.array([100.0], dtype=np.float64)
    zeros = np.zeros(1, dtype=np.float64)
    taxes = np.array([-10.0], dtype=np.float64)

    prorated = prorate_net_income_by_source(
        gross_job=gross_job,
        gross_social_security=zeros.copy(),
        gross_pension=zeros.copy(),
        gross_manual=zeros.copy(),
        taxes=taxes,
    )
    real = real_net_income_by_source(
        gross_job=gross_job,
        gross_social_security=zeros.copy(),
        gross_pension=zeros.copy(),
        gross_manual=zeros.copy(),
        taxes=taxes,
        manual_gross_real=zeros.copy(),
    )

    assert type(prorated) is type(real) is NetIncomeBySource
    np.testing.assert_allclose(prorated.job, gross_job + taxes)
    np.testing.assert_allclose(real.job, prorated.job)


def test_proration_attributes_each_net_flow_to_its_source():
    # Total gross 100, tax -10, so each source keeps its gross minus a 10% share.
    nets = prorate_net_income_by_source(
        gross_job=np.array([40.0], dtype=np.float64),
        gross_social_security=np.array([30.0], dtype=np.float64),
        gross_pension=np.array([20.0], dtype=np.float64),
        gross_manual=np.array([10.0], dtype=np.float64),
        taxes=np.array([-10.0], dtype=np.float64),
    )

    np.testing.assert_allclose(nets.job, np.array([36.0]))
    np.testing.assert_allclose(nets.social_security, np.array([27.0]))
    np.testing.assert_allclose(nets.pension, np.array([18.0]))
    np.testing.assert_allclose(nets.manual, np.array([9.0]))


def _wealth_from_processed(processed: ProcessedPlan) -> WealthBySource:
    return wealth_by_income_source(
        gross_job=processed.gross_job,
        gross_social_security=processed.gross_social_security,
        gross_pension=processed.gross_pension,
        gross_manual=processed.gross_manual,
        taxes=processed.taxes,
        monthly_bond_rate=processed.monthly_planning_bonds,
        manual_gross_real=processed.manual_gross_real,
    )


@pytest.mark.parametrize(
    "manual_is_nominal",
    [
        pytest.param(None, id="no-manual-stream"),
        pytest.param(False, id="real-basis-manual-stream"),
        pytest.param(True, id="nominal-basis-manual-stream"),
    ],
)
def test_wealth_bands_reconcile_with_preprocess_income_npv(manual_is_nominal):
    # Spec §7.2: Σ wealth_s[m] == npv_income_without_current[m] + income_real[m]
    # when composition and preprocess share the same discount path and net total.
    # Zero-gross months (spec §7.1) omit residual taxes from composition, so only
    # assert months where total_gross > 0. Running this across both manual-stream
    # bases pins that composition applies the same real/nominal correction as
    # preprocess; a band that skipped it would diverge on the real-basis case.
    today = date(2026, 1, 1)
    processed = preprocess(
        _plan_with_job_income(manual_is_nominal=manual_is_nominal), today=today
    )
    wealth = _wealth_from_processed(processed)

    total_gross = (
        processed.gross_job
        + processed.gross_social_security
        + processed.gross_pension
        + processed.gross_manual
    )
    positive_gross = total_gross > 0.0
    assert np.any(positive_gross), "fixture must include positive-gross months"

    wealth_total = wealth.job + wealth.social_security + wealth.pension + wealth.manual
    expected = (
        processed.npv_income_without_current
        + processed.npv_contributions_without_current
        + processed.income_real
        + processed.total_contributions
    )
    np.testing.assert_allclose(wealth_total[positive_gross], expected[positive_gross])


def _plan_with_payroll_contribution() -> Plan:
    base = _plan_with_job_income()
    return Plan(
        name=base.name,
        household=base.household,
        portfolio=Portfolio(
            current_savings_balance=base.portfolio.current_savings_balance,
            accounts=[
                Account(
                    account_type="traditional_401k",
                    owner="person1",
                    balance=Decimal(0),
                    basis=Decimal(0),
                )
            ],
            contributions=[
                Contribution(
                    annual_amount=Decimal("12_000"),
                    destination_type="traditional_401k",
                    owner="person1",
                    funding="payroll",
                )
            ],
        ),
    )


def test_wealth_bands_reconcile_with_positive_contributions() -> None:
    today = date(2026, 1, 1)
    processed = preprocess(_plan_with_payroll_contribution(), today=today)
    wealth = _wealth_from_processed(processed)

    assert processed.total_contributions[0] > 0.0
    assert processed.npv_contributions_without_current[0] > 0.0
    total_gross = (
        processed.gross_job
        + processed.gross_social_security
        + processed.gross_pension
        + processed.gross_manual
    )
    positive_gross = total_gross > 0.0
    wealth_total = wealth.job + wealth.social_security + wealth.pension + wealth.manual
    expected = (
        processed.npv_income_without_current
        + processed.npv_contributions_without_current
        + processed.income_real
        + processed.total_contributions
    )
    np.testing.assert_allclose(wealth_total[positive_gross], expected[positive_gross])


def test_month_zero_stack_matches_total_portfolio_wealth():
    # Spec §9.3: savings + income wealth matches hand total at month 0.
    today = date(2026, 1, 1)
    processed = preprocess(_plan_with_job_income(), today=today)
    wealth = _wealth_from_processed(processed)

    income_wealth_0 = (
        processed.npv_income_without_current[0]
        + processed.npv_contributions_without_current[0]
        + processed.income_real[0]
        + processed.total_contributions[0]
    )
    stacked_0 = (
        processed.starting_balance
        + wealth.job[0]
        + wealth.social_security[0]
        + wealth.pension[0]
        + wealth.manual[0]
    )
    hand_total_0 = processed.starting_balance + income_wealth_0
    np.testing.assert_allclose(stacked_0, hand_total_0)
