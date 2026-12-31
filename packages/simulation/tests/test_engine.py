from dataclasses import replace

import numpy as np
import pytest
from core.accounts import AccountType, Owner
from core.contributions import FundingSource
from simulation.buckets import ProcessedAccount
from simulation.engine import _expected_run, simulate_monthly
from simulation.preprocess import ProcessedContributionSeries

from .processed_fixtures import _flat_processed


def _contribution_row(
    *,
    actual: list[float],
    row_index: int = 0,
    destination_type: AccountType = "taxable",
    owner: Owner = "joint",
    funding: FundingSource = "savings",
) -> ProcessedContributionSeries:
    values = np.asarray(actual, dtype=np.float64)
    return ProcessedContributionSeries(
        row_index=row_index,
        owner=owner,
        funding=funding,
        destination_type=destination_type,
        requested=values.copy(),
        actual=values.copy(),
    )


def _account(
    *,
    index: int,
    account_type: AccountType = "taxable",
    owner: Owner = "joint",
    balance: float = 0.0,
    basis: float = 0.0,
) -> ProcessedAccount:
    return ProcessedAccount(
        index=index,
        account_type=account_type,
        owner=owner,
        balance=balance,
        basis=basis,
    )


def _suppressed_spending(months: int) -> dict[str, np.ndarray]:
    return {"npv_essential_without_current": np.full(months, 1e12, dtype=np.float64)}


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
        contributions=(_contribution_row(actual=[100.0]),),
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
        contributions=(_contribution_row(actual=[50.0, 50.0]),),
        npv_contributions_without_current=np.array([50.0, 0.0], dtype=np.float64),
    )
    zero_returns = np.zeros((1, months), dtype=np.float64)

    raw = simulate_monthly(
        processed,
        stocks_return=zero_returns,
        bonds_return=zero_returns.copy(),
    )

    assert raw.diagnostics.scheduled_wealth[0] == pytest.approx(100.0)


def _baseline_processed():
    months = 3
    actual = np.array([15.0, 15.0, 0.0])
    return replace(
        _flat_processed(months, starting_balance=1_000.0, basis=600.0),
        income_real=np.array([200.0, 180.0, 160.0]),
        essential_real=np.array([50.0, 50.0, 50.0]),
        discretionary_real=np.array([20.0, 20.0, 20.0]),
        total_contributions=actual.copy(),
        contributions=(
            ProcessedContributionSeries(
                row_index=0,
                owner="joint",
                funding="savings",
                destination_type="taxable",
                requested=actual.copy(),
                actual=actual.copy(),
            ),
        ),
        monthly_planning_stocks=0.01,
        monthly_planning_bonds=0.004,
        stock_allocation_total_portfolio=np.array([0.6, 0.5, 0.4]),
        legacy_stock_allocation=0.3,
        npv_income_without_current=np.array([150.0, 100.0, 0.0]),
        npv_contributions_without_current=np.array([10.0, 5.0, 0.0]),
        npv_essential_without_current=np.array([80.0, 40.0, 0.0]),
        npv_discretionary_without_current=np.array([30.0, 15.0, 0.0]),
        legacy_npv=np.array([20.0, 10.0, 0.0]),
        cumulative_1_plus_g_over_1_plus_r=np.array([3.0, 2.0, 1.0]),
        rra=np.array([4.0, 4.0, 4.0]),
    )


def test_expected_run_pre_bucket_baseline() -> None:
    # Captured before bucket accounting; scheduled wealth, elasticities, and
    # diagnostics must not move when the expected run switches to account buckets.
    raw = simulate_monthly(
        _baseline_processed(),
        stocks_return=np.zeros((1, 3), dtype=np.float64),
        bonds_return=np.zeros((1, 3), dtype=np.float64),
    )
    diagnostics = raw.diagnostics

    np.testing.assert_allclose(
        diagnostics.scheduled_wealth,
        [1_375.0, 1_059.3106666666665, 585.2934206666665],
    )
    np.testing.assert_allclose(
        diagnostics.elasticity_discretionary,
        [1.1133603238866396, 1.0973779771071972, 1.0934067150269264],
    )
    np.testing.assert_allclose(
        diagnostics.elasticity_legacy,
        [0.5566801619433198, 0.6584267862643183, 0.8200550362701948],
    )
    np.testing.assert_allclose(
        diagnostics.savings_balance,
        [753.3333333333333, 422.15533333333326, 1e-05],
    )
    np.testing.assert_allclose(
        diagnostics.wealth_base,
        [913.3333333333333, 527.1553333333333, 1e-05],
    )
    np.testing.assert_allclose(diagnostics.essential_reserve, [80.0, 40.0, 0.0])
    np.testing.assert_allclose(diagnostics.discretionary_reserve, [30.0, 15.0, 0.0])
    np.testing.assert_allclose(diagnostics.legacy_reserve, [20.0, 10.0, 0.0])
    np.testing.assert_allclose(diagnostics.discretionary_pool, [30.0, 15.0, 0.0])
    np.testing.assert_allclose(diagnostics.legacy_pool, [20.0, 10.0, 0.0])
    np.testing.assert_allclose(
        diagnostics.general_pool,
        [783.3333333333333, 462.15533333333326, 1e-05],
    )
    np.testing.assert_allclose(
        diagnostics.stocks_target,
        [493.99999999999994, 241.57766666666663, 4.000000000000001e-06],
    )
    np.testing.assert_allclose(
        diagnostics.expected_savings_stock_fraction,
        [0.6557522123893805, 0.5722482877550602, 0.4],
    )


def test_expected_run_routes_contributions_to_matching_owner_and_type() -> None:
    months = 1
    total = [175.0]
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(index=0, account_type="traditional_401k", owner="person1"),
            _account(index=1, account_type="roth_ira", owner="person1"),
            _account(index=2, account_type="taxable", owner="joint"),
        ),
        total_contributions=np.array(total, dtype=np.float64),
        contributions=(
            _contribution_row(
                row_index=0,
                destination_type="traditional_401k",
                owner="person1",
                funding="payroll",
                actual=[100.0],
            ),
            _contribution_row(
                row_index=1,
                destination_type="roth_ira",
                owner="person1",
                actual=[50.0],
            ),
            _contribution_row(
                row_index=2,
                destination_type="taxable",
                owner="joint",
                actual=[25.0],
            ),
        ),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [100.0, 50.0, 25.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [0.0, 50.0, 25.0])


def test_expected_run_routes_contribution_across_multiple_matching_accounts() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(index=0, account_type="traditional_401k", owner="person1"),
            _account(index=1, account_type="traditional_401k", owner="person1"),
        ),
        total_contributions=np.array([100.0], dtype=np.float64),
        contributions=(
            _contribution_row(
                destination_type="traditional_401k",
                owner="person1",
                funding="payroll",
                actual=[100.0],
            ),
        ),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [50.0, 50.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [0.0, 0.0])


def test_expected_run_withdraws_spending_pro_rata_and_updates_basis() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(
                index=0,
                account_type="taxable",
                owner="joint",
                balance=600.0,
                basis=300.0,
            ),
            _account(
                index=1,
                account_type="traditional_401k",
                owner="person1",
                balance=400.0,
            ),
        ),
        essential_real=np.array([100.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [540.0, 360.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [270.0, 0.0])


def test_expected_run_roth_withdrawal_consumes_contribution_basis_first() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(
                index=0,
                account_type="roth_ira",
                owner="person1",
                balance=1_000.0,
                basis=300.0,
            ),
        ),
        essential_real=np.array([400.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [600.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [0.0])


def test_expected_run_underwater_taxable_withdrawal_preserves_excess_basis() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(
                index=0,
                account_type="taxable",
                owner="joint",
                balance=100.0,
                basis=150.0,
            ),
        ),
        essential_real=np.array([50.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [50.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [100.0])


def test_expected_run_deposits_leftover_income_to_taxable_and_increases_basis() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(_account(index=0, account_type="taxable", owner="joint"),),
        income_real=np.array([100.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [100.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [100.0])


def test_expected_run_deposits_leftover_across_zero_balance_taxable_accounts_equally() -> (
    None
):
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(index=0, account_type="taxable", owner="joint"),
            _account(index=1, account_type="taxable", owner="person1"),
        ),
        income_real=np.array([100.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [50.0, 50.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [50.0, 50.0])


def test_expected_run_negative_income_withdraws_from_buckets() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(
                index=0,
                account_type="taxable",
                owner="joint",
                balance=100.0,
                basis=100.0,
            ),
        ),
        income_real=np.array([-50.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [50.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [50.0])


def test_expected_run_negative_income_exceeding_balances_clamps_at_zero() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(
                index=0,
                account_type="taxable",
                owner="joint",
                balance=100.0,
                basis=100.0,
            ),
        ),
        income_real=np.array([-500.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [0.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [0.0])


def test_expected_run_clamps_spending_at_available_balance() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        accounts=(
            _account(index=0, account_type="taxable", owner="joint", balance=100.0),
        ),
        essential_real=np.array([200.0], dtype=np.float64),
    )

    run = _expected_run(processed)

    np.testing.assert_allclose(run.bucket_balances[:, 0], [0.0])
    np.testing.assert_allclose(run.bucket_bases[:, 0], [0.0])


def test_expected_run_rejects_mismatched_contribution_totals() -> None:
    months = 1
    processed = replace(
        _flat_processed(months, starting_balance=0.0),
        **_suppressed_spending(months),
        total_contributions=np.array([10.0], dtype=np.float64),
        contributions=(_contribution_row(actual=[5.0]),),
    )

    with pytest.raises(
        ValueError, match="does not match processed.total_contributions"
    ):
        _expected_run(processed)


def _split_account_baseline():
    single = _baseline_processed()
    return replace(
        single,
        accounts=(
            _account(
                index=0,
                account_type="taxable",
                owner="joint",
                balance=600.0,
                basis=300.0,
            ),
            _account(
                index=1,
                account_type="traditional_401k",
                owner="person1",
                balance=400.0,
            ),
        ),
        contributions=(
            _contribution_row(
                row_index=0,
                destination_type="taxable",
                owner="joint",
                actual=[10.0, 10.0, 0.0],
            ),
            _contribution_row(
                row_index=1,
                destination_type="traditional_401k",
                owner="person1",
                funding="payroll",
                actual=[5.0, 5.0, 0.0],
            ),
        ),
    )


def test_expected_run_bucket_totals_match_single_balance_run() -> None:
    single = _baseline_processed()
    multi = _split_account_baseline()

    single_run = _expected_run(single)
    multi_run = _expected_run(multi)

    np.testing.assert_allclose(multi_run.scheduled_wealth, single_run.scheduled_wealth)
    np.testing.assert_allclose(
        multi_run.elasticity_discretionary,
        single_run.elasticity_discretionary,
    )
    np.testing.assert_allclose(
        multi_run.elasticity_legacy, single_run.elasticity_legacy
    )
    np.testing.assert_allclose(
        multi_run.bucket_balances.sum(axis=0),
        single_run.bucket_balances.sum(axis=0),
    )
    for field in (
        "savings_balance",
        "wealth_base",
        "essential_reserve",
        "discretionary_reserve",
        "legacy_reserve",
        "discretionary_pool",
        "legacy_pool",
        "general_pool",
        "stocks_target",
        "expected_savings_stock_fraction",
    ):
        np.testing.assert_allclose(
            getattr(multi_run.diagnostics, field),
            getattr(single_run.diagnostics, field),
        )


def test_mc_loop_uses_aggregate_starting_balance_unchanged_by_bucket_split() -> None:
    single = _baseline_processed()
    multi = _split_account_baseline()
    stocks_return = np.full((2, 3), 0.01, dtype=np.float64)
    bonds_return = np.full((2, 3), 0.004, dtype=np.float64)

    single_raw = simulate_monthly(
        single, stocks_return=stocks_return, bonds_return=bonds_return
    )
    multi_raw = simulate_monthly(
        multi, stocks_return=stocks_return, bonds_return=bonds_return
    )

    np.testing.assert_array_equal(multi_raw.balance_start, single_raw.balance_start)
    np.testing.assert_array_equal(
        multi_raw.withdrawals_total, single_raw.withdrawals_total
    )
    np.testing.assert_allclose(
        multi_raw.diagnostics.scheduled_wealth,
        single_raw.diagnostics.scheduled_wealth,
    )
    np.testing.assert_allclose(
        multi_raw.diagnostics.expected_savings_stock_fraction,
        single_raw.diagnostics.expected_savings_stock_fraction,
    )
    assert (
        multi_raw.diagnostics.legacy_stock_allocation
        == single_raw.diagnostics.legacy_stock_allocation
    )


def test_contribution_and_spendable_income_have_same_spending_plan() -> None:
    months = 2
    essential = np.array([150.0, 0.0], dtype=np.float64)
    contribution_plan = replace(
        _flat_processed(months, starting_balance=1_000.0),
        essential_real=essential,
        income_real=np.array([100.0, 0.0], dtype=np.float64),
        total_contributions=np.array([100.0, 0.0], dtype=np.float64),
        contributions=(_contribution_row(actual=[100.0, 0.0]),),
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
