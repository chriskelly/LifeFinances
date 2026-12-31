"""Assemble per-month engine inputs (risk, Merton allocation, backward NPV pass).

Mirrors tpaw's `process_plan_params_server.rs` / the precompute stage of
`cuda_process_tpaw_run_x_mfn_simulated_x_mfn.cu`, using the **planning (expected)
returns** for discounting rather than per-run bootstrapped returns.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import numpy as np
from core.accounts import (
    AccountType,
    Owner,
    normalize_portfolio_accounts,
)
from core.contributions import FundingSource
from core.models import PersonHousehold, Plan
from core.streams import TimedStream
from core.timeline import Timeline, person_end_date, project_stream

from domain import build_monthly_cashflows
from simulation.buckets import ProcessedAccount
from simulation.composition import manual_stream_basis_adjustment
from simulation.market_data.inflation import InflationResolved
from simulation.market_inputs import resolve_market_inputs
from simulation.mertons import effective_mertons
from simulation.npv import backward_npv_including_current
from simulation.planning_returns import PlanningReturns
from simulation.risk import legacy_rra, rra_by_month


@dataclass(frozen=True)
class ProcessedContributionSeries:
    row_index: int
    owner: Owner
    funding: FundingSource
    destination_type: AccountType
    requested: np.ndarray
    actual: np.ndarray


@dataclass(frozen=True)
class ProcessedPlan:
    months: int
    accounts: tuple[ProcessedAccount, ...]
    income_real: np.ndarray
    total_contributions: np.ndarray
    total_payroll_requested: np.ndarray
    total_payroll_actual: np.ndarray
    contributions: tuple[ProcessedContributionSeries, ...]
    essential_real: np.ndarray
    discretionary_real: np.ndarray
    rra: np.ndarray
    stock_allocation_total_portfolio: np.ndarray
    legacy_stock_allocation: float
    spending_tilt: np.ndarray
    npv_income_without_current: np.ndarray
    npv_contributions_without_current: np.ndarray
    npv_essential_without_current: np.ndarray
    npv_discretionary_without_current: np.ndarray
    legacy_npv: np.ndarray
    cumulative_1_plus_g_over_1_plus_r: np.ndarray
    # Scalar monthly planning (expected) returns — drive the deterministic
    # "expected run" balance trajectory that establishes scheduled wealth.
    monthly_planning_stocks: float
    monthly_planning_bonds: float
    # Composition inputs: job/SS/pension/tax series are today's-dollars real;
    # gross_manual is the domain's own-basis manual total and manual_gross_real
    # is its real counterpart.
    gross_job: np.ndarray
    gross_social_security: np.ndarray
    gross_pension: np.ndarray
    gross_manual: np.ndarray
    manual_gross_real: np.ndarray
    taxes: np.ndarray
    inflation_resolved: InflationResolved
    planning_resolved: PlanningReturns

    @property
    def starting_balance(self) -> float:
        return sum(account.balance for account in self.accounts)


def _decimal_series_to_float64(series: Sequence[Decimal]) -> np.ndarray:
    return np.array([float(value) for value in series], dtype=np.float64)


def _stream_to_real(
    stream: TimedStream,
    timeline: Timeline,
    *,
    deflator: np.ndarray,
) -> np.ndarray:
    projected = _decimal_series_to_float64(project_stream(stream, timeline))
    if stream.is_nominal:
        return projected / deflator
    return projected


def _sum_streams_real(
    streams: Sequence[TimedStream],
    timeline: Timeline,
    *,
    deflator: np.ndarray,
) -> np.ndarray:
    total = np.zeros(timeline.horizon_months, dtype=np.float64)
    for stream in streams:
        total += _stream_to_real(stream, timeline, deflator=deflator)
    return total


def _current_age_months(person: PersonHousehold, today: date) -> int:
    return (today.year - person.birth_year) * 12 + (today.month - person.birth_month)


def preprocess(
    plan: Plan,
    *,
    today: date | None = None,
    allow_refresh: bool = False,
    now: datetime | None = None,
    fred_api_key: str | None = None,
    eod_api_key: str | None = None,
) -> ProcessedPlan:
    today = today or date.today()
    plan = normalize_portfolio_accounts(plan)
    timeline = Timeline(plan, today=today)
    months = timeline.horizon_months

    cashflows = build_monthly_cashflows(plan, today=today)
    if len(cashflows.net_cashflow) != months:
        raise ValueError(
            "domain cashflow horizon must match core.timeline horizon: "
            f"got {len(cashflows.net_cashflow)}, expected {months}"
        )
    inflation, planning = resolve_market_inputs(
        plan,
        today=today,
        allow_refresh=allow_refresh,
        now=now,
        fred_api_key=fred_api_key,
        eod_api_key=eod_api_key,
    )

    # The domain produces job, Social Security, pension, and tax amounts in
    # today's dollars (real), so they are used as-is; only manual income streams
    # carry their own real/nominal basis and need converting. The deflator below
    # is used for genuinely nominal streams (manual income, extra spending).
    deflator = (1.0 + inflation.monthly) ** np.arange(months, dtype=np.float64)
    net_cashflow = _decimal_series_to_float64(cashflows.net_cashflow)
    gross_manual = _decimal_series_to_float64(cashflows.gross_manual)
    total_contributions = _decimal_series_to_float64(cashflows.total_contributions)
    total_payroll_requested = _decimal_series_to_float64(
        cashflows.total_payroll_requested
    )
    total_payroll_actual = _decimal_series_to_float64(cashflows.total_payroll_actual)
    contributions = tuple(
        ProcessedContributionSeries(
            row_index=series.row_index,
            owner=series.owner,
            funding=series.funding,
            destination_type=series.destination_type,
            requested=_decimal_series_to_float64(series.requested),
            actual=_decimal_series_to_float64(series.actual),
        )
        for series in cashflows.contributions
    )
    manual_gross_real = _sum_streams_real(
        plan.manual_income_streams, timeline, deflator=deflator
    )
    income_real = net_cashflow + manual_stream_basis_adjustment(
        manual_gross_real=manual_gross_real,
        gross_manual=gross_manual,
    )
    essential_real = _sum_streams_real(
        plan.extra_essential_spending, timeline, deflator=deflator
    )
    discretionary_real = _sum_streams_real(
        plan.extra_discretionary_spending, timeline, deflator=deflator
    )

    # Per-month RRA from the longer-lived person's age glide. "Longer-lived"
    # must match core.timeline.horizon_months's own criterion (latest
    # birth_year + max_age_years), not raw max_age_years alone — two people
    # with different birth years can have the higher max_age_years but the
    # earlier absolute end date.
    people = plan.household.people
    longer = max(people, key=person_end_date)
    rra = rra_by_month(
        plan.risk,
        num_months=months,
        current_age_months=_current_age_months(longer, today),
        max_age_months=longer.max_age_years * 12,
    )

    # Per-month Merton allocation + spending tilt using planning returns.
    equity_premium = planning.annual_stocks - planning.annual_bonds
    stock_alloc = np.empty(months, dtype=np.float64)
    spending_tilt = np.empty(months, dtype=np.float64)
    for month in range(months):
        merton = effective_mertons(
            annual_bond_return=planning.annual_bonds,
            annual_equity_premium=equity_premium,
            annual_variance_stocks=planning.annual_stock_log_variance,
            rra=float(rra[month]),
            time_preference=float(plan.risk.time_preference),
            annual_additional_spending_tilt=float(
                plan.risk.additional_annual_spending_tilt
            ),
        )
        stock_alloc[month] = merton.stock_allocation
        spending_tilt[month] = merton.spending_tilt

    legacy_alloc = effective_mertons(
        annual_bond_return=planning.annual_bonds,
        annual_equity_premium=equity_premium,
        annual_variance_stocks=planning.annual_stock_log_variance,
        rra=legacy_rra(plan.risk),
        time_preference=0.0,
        annual_additional_spending_tilt=0.0,
    ).stock_allocation

    monthly_bonds = (1.0 + planning.annual_bonds) ** (1.0 / 12.0) - 1.0
    monthly_stocks = (1.0 + planning.annual_stocks) ** (1.0 / 12.0) - 1.0
    one_over_1p_bonds = 1.0 / (1.0 + monthly_bonds)
    monthly_premium = monthly_stocks - monthly_bonds

    # Backward NPV pass: income/essential discounted at the bond rate;
    # discretionary and the amortization factor at the (month-specific)
    # total-portfolio rate implied by that month's Merton allocation.
    income_including = backward_npv_including_current(
        income_real, one_over_1_plus_r=one_over_1p_bonds
    )
    essential_including = backward_npv_including_current(
        essential_real, one_over_1_plus_r=one_over_1p_bonds
    )
    npv_income = income_including - income_real
    contributions_including = backward_npv_including_current(
        total_contributions, one_over_1_plus_r=one_over_1p_bonds
    )
    npv_contributions = contributions_including - total_contributions
    npv_essential = essential_including - essential_real
    npv_discretionary = np.zeros(months, dtype=np.float64)
    cumulative = np.zeros(months, dtype=np.float64)

    discretionary_with_current = 0.0
    cumulative_running = 0.0
    for month in range(months - 1, -1, -1):
        one_plus_r_portfolio = 1.0 + (
            monthly_premium * stock_alloc[month] + monthly_bonds
        )
        one_over_r_portfolio = 1.0 / one_plus_r_portfolio

        discretionary_with_current = (
            discretionary_with_current * one_over_r_portfolio
            + discretionary_real[month]
        )

        one_plus_g_over_r = (spending_tilt[month] + 1.0) * one_over_r_portfolio
        cumulative_running = cumulative_running * one_plus_g_over_r + 1.0
        cumulative[month] = cumulative_running

        npv_discretionary[month] = (
            discretionary_with_current - discretionary_real[month]
        )

    # Legacy NPV per month at the legacy portfolio rate, months-remaining
    # (inclusive of the current month) periods out.
    legacy_target = float(plan.legacy_target)
    months_remaining = np.arange(months, 0, -1, dtype=np.float64)
    r_legacy = monthly_premium * legacy_alloc + monthly_bonds
    legacy_npv = legacy_target / np.power(1.0 + r_legacy, months_remaining)

    accounts = tuple(
        ProcessedAccount(
            index=index,
            account_type=account.account_type,
            owner=account.owner,
            balance=float(account.balance),
            basis=float(account.basis),
        )
        for index, account in enumerate(plan.portfolio.accounts)
    )
    return ProcessedPlan(
        months=months,
        accounts=accounts,
        income_real=income_real,
        total_contributions=total_contributions,
        total_payroll_requested=total_payroll_requested,
        total_payroll_actual=total_payroll_actual,
        contributions=contributions,
        essential_real=essential_real,
        discretionary_real=discretionary_real,
        rra=rra,
        stock_allocation_total_portfolio=stock_alloc,
        legacy_stock_allocation=legacy_alloc,
        spending_tilt=spending_tilt,
        npv_income_without_current=npv_income,
        npv_contributions_without_current=npv_contributions,
        npv_essential_without_current=npv_essential,
        npv_discretionary_without_current=npv_discretionary,
        legacy_npv=legacy_npv,
        cumulative_1_plus_g_over_1_plus_r=cumulative,
        monthly_planning_stocks=monthly_stocks,
        monthly_planning_bonds=monthly_bonds,
        gross_job=_decimal_series_to_float64(cashflows.gross_job),
        gross_social_security=_decimal_series_to_float64(
            cashflows.gross_social_security
        ),
        gross_pension=_decimal_series_to_float64(cashflows.gross_pension),
        gross_manual=gross_manual,
        manual_gross_real=manual_gross_real,
        taxes=_decimal_series_to_float64(cashflows.taxes.stored_total),
        inflation_resolved=inflation,
        planning_resolved=planning,
    )
