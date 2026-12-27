from dataclasses import replace

import numpy as np
import pytest
from simulation.engine import simulate_monthly

from .processed_fixtures import _flat_processed


def test_zero_return_zero_income_spends_down_general_pool():
    months = 3
    starting_balance = 300.0
    processed = _flat_processed(months, starting_balance=starting_balance)
    # cumulative = [3, 2, 1]; with zero returns the general pool amortizes evenly.
    returns_stocks = np.zeros((1, months), dtype=np.float64)
    returns_bonds = np.zeros((1, months), dtype=np.float64)

    result = simulate_monthly(
        processed, stocks_return=returns_stocks, bonds_return=returns_bonds
    )

    expected_monthly_withdrawal = starting_balance / months
    assert result.withdrawals_general[0, 0] == pytest.approx(
        expected_monthly_withdrawal
    )
    assert result.withdrawals_general[0, 1] == pytest.approx(
        expected_monthly_withdrawal
    )
    assert result.withdrawals_general[0, 2] == pytest.approx(
        expected_monthly_withdrawal
    )
    assert result.balance_start[0, 0] == pytest.approx(starting_balance)


def test_money_is_conserved_with_zero_returns():
    months = 4
    starting_balance = 1000.0
    processed = _flat_processed(months, starting_balance=starting_balance)
    z = np.zeros((1, months), dtype=np.float64)

    result = simulate_monthly(processed, stocks_return=z, bonds_return=z.copy())

    # With zero income and zero returns, total withdrawals cannot exceed starting balance.
    assert result.withdrawals_total.sum() <= starting_balance + 1e-6


def test_current_month_essential_is_reserved_before_general_pool():
    # Regression guard: the wealth-based pool carve must reserve the *current*
    # month's essential expense (npv_essential_without_current + current), not
    # just the future NPV. Otherwise the general pool — and therefore the first
    # general withdrawal target — is overstated. With a single future-free
    # essential expense at month 0 and zero returns, the general pool is
    # (balance - essential) and month 0 amortizes it over `cumulative[0]`.
    months = 2
    starting_balance = 1000.0
    current_essential = 200.0
    essential_real = np.array([current_essential, 0.0], dtype=np.float64)
    processed = _flat_processed(
        months, starting_balance=starting_balance, essential_real=essential_real
    )
    # cumulative = [2, 1]; no future essential NPV, zero income, zero returns.
    z = np.zeros((1, months), dtype=np.float64)

    result = simulate_monthly(processed, stocks_return=z, bonds_return=z.copy())

    cumulative_month_0 = processed.cumulative_1_plus_g_over_1_plus_r[0]
    expected_general_month_0 = (
        starting_balance - current_essential
    ) / cumulative_month_0
    assert result.withdrawals_essential[0, 0] == pytest.approx(current_essential)
    assert result.withdrawals_general[0, 0] == pytest.approx(expected_general_month_0)
    # Nothing is left unaccounted: essential + both general draws == starting balance.
    assert result.withdrawals_total.sum() == pytest.approx(starting_balance)


def test_higher_starting_balance_implies_higher_general_withdrawal():
    # End-to-end sanity check promised by the design spec: a wealthier plan
    # must never withdraw *less* from the general pool in any month.
    months = 6
    lower_balance = 100_000.0
    higher_balance = 200_000.0
    z = np.zeros((1, months), dtype=np.float64)

    lower_result = simulate_monthly(
        _flat_processed(months, starting_balance=lower_balance),
        stocks_return=z,
        bonds_return=z.copy(),
    )
    higher_result = simulate_monthly(
        _flat_processed(months, starting_balance=higher_balance),
        stocks_return=z,
        bonds_return=z.copy(),
    )

    assert np.all(
        higher_result.withdrawals_general[0] >= lower_result.withdrawals_general[0]
    )


def test_insufficient_funds_are_flagged_and_withdrawals_stay_clamped():
    # A starting balance far below the essential-expense schedule must run out
    # of money: flagged via num_runs_insufficient, and withdrawals must still
    # be clamped to what's actually available (non-negative, balance never
    # goes negative to fund the shortfall).
    months = 3
    num_runs = 1
    starting_balance = 10.0
    current_essential = 1000.0
    essential_real = np.full(months, current_essential, dtype=np.float64)
    processed = _flat_processed(
        months, starting_balance=starting_balance, essential_real=essential_real
    )
    z = np.zeros((num_runs, months), dtype=np.float64)

    result = simulate_monthly(processed, stocks_return=z, bonds_return=z.copy())

    assert result.num_runs_insufficient == num_runs
    assert np.all(result.withdrawals_essential >= 0.0)
    assert np.all(result.withdrawals_discretionary >= 0.0)
    assert np.all(result.withdrawals_general >= 0.0)
    assert np.all(result.balance_start >= 0.0)
    # Nothing is ever withdrawn beyond that month's available balance + income.
    assert np.all(result.withdrawals_total[0] <= result.balance_start[0])


def test_simulate_monthly_rejects_mismatched_bond_return_shape() -> None:
    months = 3
    processed = _flat_processed(months, starting_balance=100.0)
    stocks_return = np.zeros((2, months), dtype=np.float64)
    bonds_return = np.zeros((2, months - 1), dtype=np.float64)

    with pytest.raises(ValueError, match="share shape"):
        simulate_monthly(
            processed, stocks_return=stocks_return, bonds_return=bonds_return
        )


def test_simulate_monthly_rejects_return_horizon_mismatch() -> None:
    processed_months = 4
    return_months = 3
    processed = _flat_processed(processed_months, starting_balance=100.0)
    returns = np.zeros((1, return_months), dtype=np.float64)

    with pytest.raises(ValueError, match="processed.months"):
        simulate_monthly(processed, stocks_return=returns, bonds_return=returns)


def test_contributions_fund_withdrawals_and_raise_scheduled_wealth() -> None:
    months = 1
    processed = replace(
        _flat_processed(
            months,
            starting_balance=0.0,
            essential_real=np.array([100.0], dtype=np.float64),
        ),
        income_real=np.zeros(months, dtype=np.float64),
        total_contributions=np.array([100.0], dtype=np.float64),
    )
    zero_returns = np.zeros((1, months), dtype=np.float64)

    raw = simulate_monthly(
        processed,
        stocks_return=zero_returns,
        bonds_return=zero_returns.copy(),
    )

    assert raw.withdrawals_essential[0, 0] == pytest.approx(100.0)
    assert raw.balance_start[0, 0] == pytest.approx(0.0)
    assert raw.num_runs_insufficient == 0
    assert raw.diagnostics.scheduled_wealth[0] == pytest.approx(100.0)


def test_expected_wealth_includes_future_contribution_npv() -> None:
    months = 2
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        income_real=np.zeros(months, dtype=np.float64),
        total_contributions=np.array([50.0, 50.0], dtype=np.float64),
        npv_contributions_without_current=np.array([50.0, 0.0], dtype=np.float64),
    )
    zero_returns = np.zeros((1, months), dtype=np.float64)

    raw = simulate_monthly(
        processed,
        stocks_return=zero_returns,
        bonds_return=zero_returns.copy(),
    )

    assert raw.diagnostics.scheduled_wealth[0] == pytest.approx(100.0)


def test_contribution_and_spendable_income_have_same_spending_plan() -> None:
    months = 2
    essential = np.array([150.0, 0.0], dtype=np.float64)
    contribution_plan = replace(
        _flat_processed(months, starting_balance=1_000.0),
        essential_real=essential,
        income_real=np.array([100.0, 0.0], dtype=np.float64),
        total_contributions=np.array([100.0, 0.0], dtype=np.float64),
    )
    income_plan = replace(
        _flat_processed(months, starting_balance=1_000.0),
        essential_real=essential,
        income_real=np.array([200.0, 0.0], dtype=np.float64),
    )
    zero_returns = np.zeros((1, months), dtype=np.float64)

    with_contribution = simulate_monthly(
        contribution_plan,
        stocks_return=zero_returns,
        bonds_return=zero_returns.copy(),
    )
    with_income = simulate_monthly(
        income_plan,
        stocks_return=zero_returns,
        bonds_return=zero_returns.copy(),
    )

    assert with_contribution.withdrawals_essential[0, 0] == pytest.approx(150.0)
    assert with_contribution.num_runs_insufficient == 0
    np.testing.assert_allclose(
        with_contribution.withdrawals_total, with_income.withdrawals_total
    )
    np.testing.assert_allclose(
        with_contribution.withdrawals_essential, with_income.withdrawals_essential
    )
    np.testing.assert_allclose(
        with_contribution.diagnostics.scheduled_wealth,
        with_income.diagnostics.scheduled_wealth,
    )
