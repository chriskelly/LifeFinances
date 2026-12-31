"""Vectorized forward monthly TPAW simulation engine.

Mirrors `run_tpaw.cu::_kernel` / `_single_month`: the array axis is the run
axis, and this module advances every run one month at a time using the
per-month planning-return precompute from `preprocess.py` and the
bootstrapped stock and bond simple returns for each run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from simulation.buckets import (
    apply_growth,
    apply_income_and_spending,
    initial_buckets,
    route_contribution,
    sum_balances,
)
from simulation.diagnostics import SimulationDiagnostics, build_diagnostics
from simulation.npv import (
    FloatOrArray,
    carve_pools,
    expenses_scale_for_normal_run,
    target_general_withdrawal,
)
from simulation.preprocess import ProcessedPlan
from simulation.result import RawSimulationResult

_SAVINGS_FLOOR = 1e-5  # tpaw _get_stock_allocation limit as savings balance → 0


@dataclass(frozen=True)
class ExpectedRun:
    scheduled_wealth: np.ndarray
    elasticity_discretionary: np.ndarray
    elasticity_legacy: np.ndarray
    diagnostics: SimulationDiagnostics
    bucket_balances: np.ndarray
    bucket_bases: np.ndarray


def _stocks_from_pools(
    *,
    discretionary_pool: FloatOrArray,
    legacy_pool: FloatOrArray,
    general_pool: FloatOrArray,
    merton_alloc: FloatOrArray,
    legacy_alloc: float,
) -> FloatOrArray:
    return (
        legacy_pool * legacy_alloc + (discretionary_pool + general_pool) * merton_alloc
    )


@dataclass(frozen=True)
class SavingsCarve:
    savings_balance: FloatOrArray
    income_npv: FloatOrArray
    wealth_base: FloatOrArray
    essential_reserve: FloatOrArray
    discretionary_reserve: FloatOrArray
    legacy_reserve: FloatOrArray
    discretionary_pool: FloatOrArray
    legacy_pool: FloatOrArray
    general_pool: FloatOrArray
    stocks_target: FloatOrArray
    stock_fraction: FloatOrArray


def _savings_carve(
    *,
    processed: ProcessedPlan,
    month: int,
    balance_after_withdrawals: FloatOrArray,
    scale_discretionary: FloatOrArray,
    scale_legacy: FloatOrArray,
) -> SavingsCarve:
    """tpaw `_get_stock_allocation` carve: pool carve on post-withdrawal savings
    plus future spendable-income and contribution NPVs (without-current-month
    NPVs), returning intermediates and the saturated savings-portfolio stock
    fraction.
    """
    savings_balance = np.maximum(balance_after_withdrawals, _SAVINGS_FLOOR)
    income_npv = (
        processed.npv_income_without_current[month]
        + processed.npv_contributions_without_current[month]
    )
    wealth_base = savings_balance + income_npv
    essential_reserve = processed.npv_essential_without_current[month]
    discretionary_reserve = (
        processed.npv_discretionary_without_current[month] * scale_discretionary
    )
    legacy_reserve = processed.legacy_npv[month] * scale_legacy
    discretionary_pool, legacy_pool, general_pool = carve_pools(
        wealth=wealth_base,
        essential_reserve=essential_reserve,
        discretionary_reserve=discretionary_reserve,
        legacy_reserve=legacy_reserve,
    )
    merton_alloc = processed.stock_allocation_total_portfolio[month]
    legacy_alloc = processed.legacy_stock_allocation
    stocks_target = _stocks_from_pools(
        discretionary_pool=discretionary_pool,
        legacy_pool=legacy_pool,
        general_pool=general_pool,
        merton_alloc=merton_alloc,
        legacy_alloc=legacy_alloc,
    )
    stock_fraction = np.clip(stocks_target / savings_balance, 0.0, 1.0)
    return SavingsCarve(
        savings_balance=savings_balance,
        income_npv=income_npv,
        wealth_base=wealth_base,
        essential_reserve=essential_reserve,
        discretionary_reserve=discretionary_reserve,
        legacy_reserve=legacy_reserve,
        discretionary_pool=discretionary_pool,
        legacy_pool=legacy_pool,
        general_pool=general_pool,
        stocks_target=stocks_target,
        stock_fraction=stock_fraction,
    )


def _stock_fraction(
    processed: ProcessedPlan,
    month: int,
    *,
    balance_after_withdrawals: FloatOrArray,
    scale_discretionary: FloatOrArray,
    scale_legacy: FloatOrArray,
) -> FloatOrArray:
    """Savings-portfolio stock fraction from `_savings_carve` (MC months use this)."""
    return _savings_carve(
        processed=processed,
        month=month,
        balance_after_withdrawals=balance_after_withdrawals,
        scale_discretionary=scale_discretionary,
        scale_legacy=scale_legacy,
    ).stock_fraction


def _expected_run(processed: ProcessedPlan) -> ExpectedRun:
    """Deterministic planning-return pass (tpaw's `is_expected_run` branch, scale=1).

    Establishes, per month, the *scheduled* wealth and the elasticities of the
    discretionary/legacy goals w.r.t. wealth. Advances the balance with the same
    withdrawal + allocation steps as a normal run, using the scalar planning
    (expected) monthly returns — so scheduled wealth is consistent with a normal
    run whose realized returns equal the planning returns.
    """
    months = processed.months
    scheduled_wealth = np.zeros(months, dtype=np.float64)
    elasticity_discretionary = np.zeros(months, dtype=np.float64)
    elasticity_legacy = np.zeros(months, dtype=np.float64)
    savings_balance = np.zeros(months, dtype=np.float64)
    income_npv = np.zeros(months, dtype=np.float64)
    wealth_base = np.zeros(months, dtype=np.float64)
    essential_reserve = np.zeros(months, dtype=np.float64)
    discretionary_reserve = np.zeros(months, dtype=np.float64)
    legacy_reserve = np.zeros(months, dtype=np.float64)
    discretionary_pool = np.zeros(months, dtype=np.float64)
    legacy_pool = np.zeros(months, dtype=np.float64)
    general_pool = np.zeros(months, dtype=np.float64)
    stocks_target = np.zeros(months, dtype=np.float64)
    expected_savings_stock_fraction = np.zeros(months, dtype=np.float64)

    stock_return = processed.monthly_planning_stocks
    bond_return = processed.monthly_planning_bonds
    buckets = initial_buckets(processed.accounts)
    bucket_balances = np.zeros((len(buckets), months), dtype=np.float64)
    bucket_bases = np.zeros((len(buckets), months), dtype=np.float64)

    for month in range(months):
        income = processed.income_real[month]
        balance_start = sum_balances(buckets)
        routed_contribution = 0.0
        for series in processed.contributions:
            amount = float(series.actual[month])
            if amount > 0.0:
                route_contribution(
                    buckets,
                    destination_type=series.destination_type,
                    owner=series.owner,
                    amount=amount,
                )
                routed_contribution += amount
        contributions = float(processed.total_contributions[month])
        if not math.isclose(
            routed_contribution,
            contributions,
            rel_tol=1e-9,
            abs_tol=1e-6,
        ):
            raise ValueError(
                f"contribution series total {routed_contribution} "
                f"does not match processed.total_contributions {contributions}"
            )
        current_essential = processed.essential_real[month]
        current_discretionary = processed.discretionary_real[month]
        wealth = (
            balance_start
            + processed.npv_income_without_current[month]
            + processed.npv_contributions_without_current[month]
            + income
            + contributions
        )
        scheduled_wealth[month] = wealth

        # Wealth-based pools (current month included), scale = 1 on the expected run.
        disc_pool, leg_pool, gen_pool = carve_pools(
            wealth=wealth,
            essential_reserve=(
                processed.npv_essential_without_current[month] + current_essential
            ),
            discretionary_reserve=(
                processed.npv_discretionary_without_current[month]
                + current_discretionary
            ),
            legacy_reserve=processed.legacy_npv[month],
        )

        alloc = processed.stock_allocation_total_portfolio[month]
        legacy_alloc = processed.legacy_stock_allocation
        if wealth == 0.0:
            elasticity_wealth = (2.0 * alloc + legacy_alloc) / 3.0
        else:
            stocks = _stocks_from_pools(
                discretionary_pool=disc_pool,
                legacy_pool=leg_pool,
                general_pool=gen_pool,
                merton_alloc=alloc,
                legacy_alloc=legacy_alloc,
            )
            elasticity_wealth = stocks / wealth
        if elasticity_wealth != 0.0:
            elasticity_discretionary[month] = alloc / elasticity_wealth
            elasticity_legacy[month] = legacy_alloc / elasticity_wealth

        # Target withdrawals then advance the balance at planning returns.
        target_general = target_general_withdrawal(
            general_pool=gen_pool,
            cumulative_1_plus_g_over_1_plus_r=processed.cumulative_1_plus_g_over_1_plus_r[
                month
            ],
        )
        apply_income_and_spending(
            buckets,
            income=float(income),
            targets=(
                float(current_essential),
                float(current_discretionary),
                float(target_general),
            ),
        )
        balance_after = sum_balances(buckets)

        carve = _savings_carve(
            processed=processed,
            month=month,
            balance_after_withdrawals=balance_after,
            scale_discretionary=1.0,
            scale_legacy=1.0,
        )
        stock_fraction = float(carve.stock_fraction)
        savings_balance[month] = float(carve.savings_balance)
        income_npv[month] = float(carve.income_npv)
        wealth_base[month] = float(carve.wealth_base)
        essential_reserve[month] = float(carve.essential_reserve)
        discretionary_reserve[month] = float(carve.discretionary_reserve)
        legacy_reserve[month] = float(carve.legacy_reserve)
        discretionary_pool[month] = float(carve.discretionary_pool)
        legacy_pool[month] = float(carve.legacy_pool)
        general_pool[month] = float(carve.general_pool)
        stocks_target[month] = float(carve.stocks_target)
        expected_savings_stock_fraction[month] = stock_fraction
        growth_factor = stock_fraction * (1.0 + stock_return) + (
            1.0 - stock_fraction
        ) * (1.0 + bond_return)
        apply_growth(buckets, factor=growth_factor)
        for bucket_index, bucket in enumerate(buckets):
            bucket_balances[bucket_index, month] = bucket.balance
            bucket_bases[bucket_index, month] = bucket.basis

    diagnostics = build_diagnostics(
        processed=processed,
        scheduled_wealth=scheduled_wealth,
        elasticity_discretionary=elasticity_discretionary,
        elasticity_legacy=elasticity_legacy,
        savings_balance=savings_balance,
        income_npv=income_npv,
        wealth_base=wealth_base,
        essential_reserve=essential_reserve,
        discretionary_reserve=discretionary_reserve,
        legacy_reserve=legacy_reserve,
        discretionary_pool=discretionary_pool,
        legacy_pool=legacy_pool,
        general_pool=general_pool,
        stocks_target=stocks_target,
        expected_savings_stock_fraction=expected_savings_stock_fraction,
    )
    return ExpectedRun(
        scheduled_wealth=scheduled_wealth,
        elasticity_discretionary=elasticity_discretionary,
        elasticity_legacy=elasticity_legacy,
        diagnostics=diagnostics,
        bucket_balances=bucket_balances,
        bucket_bases=bucket_bases,
    )


def simulate_monthly(
    processed: ProcessedPlan,
    *,
    stocks_return: np.ndarray,
    bonds_return: np.ndarray,
    ran_at: datetime | None = None,
) -> RawSimulationResult:
    ran_at = ran_at or datetime.now()
    num_runs, months = stocks_return.shape
    if bonds_return.shape != stocks_return.shape:
        raise ValueError("stocks_return and bonds_return must share shape")
    if months != processed.months:
        raise ValueError(
            f"return horizon ({months}) must match processed.months ({processed.months})"
        )

    expected = _expected_run(processed)
    scheduled_wealth = expected.scheduled_wealth
    elast_disc = expected.elasticity_discretionary
    elast_legacy = expected.elasticity_legacy
    diagnostics = expected.diagnostics

    balance = np.full(num_runs, processed.starting_balance, dtype=np.float64)
    insufficient = np.zeros(num_runs, dtype=bool)

    balance_start = np.empty((num_runs, months), dtype=np.float64)
    w_essential = np.empty((num_runs, months), dtype=np.float64)
    w_discretionary = np.empty((num_runs, months), dtype=np.float64)
    w_general = np.empty((num_runs, months), dtype=np.float64)
    w_total = np.empty((num_runs, months), dtype=np.float64)
    savings_alloc = np.empty((num_runs, months), dtype=np.float64)

    for month in range(months):
        balance_start[:, month] = balance
        income = processed.income_real[month]
        contributions = processed.total_contributions[month]
        current_essential = processed.essential_real[month]
        current_discretionary = processed.discretionary_real[month]
        wealth = (
            balance
            + processed.npv_income_without_current[month]
            + processed.npv_contributions_without_current[month]
            + income
            + contributions
        )

        # Elasticity scaling of discretionary/legacy goals vs. the scheduled run.
        scale = expenses_scale_for_normal_run(
            wealth=wealth,
            scheduled_wealth=scheduled_wealth[month],
            elasticity_discretionary=elast_disc[month],
            elasticity_legacy=elast_legacy[month],
        )
        scale_disc = scale.discretionary
        scale_legacy = scale.legacy

        # Wealth-based pools (current month included) → general pool to amortize.
        _, _, general_pool = carve_pools(
            wealth=wealth,
            essential_reserve=(
                processed.npv_essential_without_current[month] + current_essential
            ),
            discretionary_reserve=(
                processed.npv_discretionary_without_current[month]
                + current_discretionary
            )
            * scale_disc,
            legacy_reserve=processed.legacy_npv[month] * scale_legacy,
        )

        target_essential = current_essential
        target_discretionary = current_discretionary * scale_disc
        target_general = target_general_withdrawal(
            general_pool=general_pool,
            cumulative_1_plus_g_over_1_plus_r=processed.cumulative_1_plus_g_over_1_plus_r[
                month
            ],
        )

        # Contributions + withdrawals (each draw clamped to the running balance).
        available = balance + contributions + income
        avail = available
        drawn_essential = np.minimum(avail, target_essential)
        avail = avail - drawn_essential
        drawn_discretionary = np.minimum(avail, target_discretionary)
        avail = avail - drawn_discretionary
        drawn_general = np.minimum(avail, target_general)
        avail = avail - drawn_general

        requested = target_essential + target_discretionary + target_general
        insufficient |= requested > available

        # Stock fraction from tpaw's separate savings-based carve, then rebalance.
        stock_fraction = _stock_fraction(
            processed,
            month,
            balance_after_withdrawals=avail,
            scale_discretionary=scale_disc,
            scale_legacy=scale_legacy,
        )
        stocks_amount = avail * stock_fraction
        bonds_amount = avail - stocks_amount
        balance = stocks_amount * (1.0 + stocks_return[:, month]) + bonds_amount * (
            1.0 + bonds_return[:, month]
        )

        w_essential[:, month] = drawn_essential
        w_discretionary[:, month] = drawn_discretionary
        w_general[:, month] = drawn_general
        w_total[:, month] = drawn_essential + drawn_discretionary + drawn_general
        savings_alloc[:, month] = stock_fraction

    return RawSimulationResult(
        ran_at=ran_at,
        horizon_months=months,
        num_runs=num_runs,
        balance_start=balance_start,
        withdrawals_essential=w_essential,
        withdrawals_discretionary=w_discretionary,
        withdrawals_general=w_general,
        withdrawals_total=w_total,
        savings_stock_allocation=savings_alloc,
        num_runs_insufficient=int(insufficient.sum()),
        diagnostics=diagnostics,
    )
