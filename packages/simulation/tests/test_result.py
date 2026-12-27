from datetime import datetime

import numpy as np
from simulation.diagnostics import empty_diagnostics
from simulation.result import (
    ANALYSIS_ARRAY_FIELDS,
    HORIZON_ARRAY_FIELDS,
    PUBLIC_ARRAY_FIELDS,
    ContributionSeriesResult,
    RawSimulationResult,
    ResolvedAssumptions,
    SimulationResult,
)


def _resolved_assumptions() -> ResolvedAssumptions:
    return ResolvedAssumptions(
        annual_inflation=0.02,
        annual_stock_return=0.05,
        annual_bond_return=0.02,
        annual_stock_log_variance=0.03,
        planning_preset="fixed",
        inflation_source="manual",
    )


def test_raw_simulation_result_holds_per_run_arrays():
    num_runs, months = 3, 4
    expected_insufficient = 0
    zeros = np.zeros((num_runs, months), dtype=np.float64)

    result = RawSimulationResult(
        ran_at=datetime(2026, 1, 1),
        horizon_months=months,
        num_runs=num_runs,
        balance_start=zeros,
        withdrawals_essential=zeros,
        withdrawals_discretionary=zeros,
        withdrawals_general=zeros,
        withdrawals_total=zeros,
        savings_stock_allocation=zeros,
        num_runs_insufficient=expected_insufficient,
        diagnostics=empty_diagnostics(months=months),
    )

    assert result.balance_start.shape == (num_runs, months)
    assert result.num_runs_insufficient == expected_insufficient


def _make_result(*, balance_start: np.ndarray, num_runs_insufficient: int = 0):
    num_runs, months = balance_start.shape
    other_zeros = np.zeros((num_runs, months), dtype=np.float64)
    return RawSimulationResult(
        ran_at=datetime(2026, 1, 1),
        horizon_months=months,
        num_runs=num_runs,
        balance_start=balance_start,
        withdrawals_essential=other_zeros,
        withdrawals_discretionary=other_zeros,
        withdrawals_general=other_zeros,
        withdrawals_total=other_zeros,
        savings_stock_allocation=other_zeros,
        num_runs_insufficient=num_runs_insufficient,
        diagnostics=empty_diagnostics(months=months),
    )


def test_raw_results_with_differing_diagnostics_compare_unequal() -> None:
    months = 2
    balance_start = np.arange(1.0, 1.0 + 2 * months).reshape(2, months)
    first = _make_result(balance_start=balance_start)
    shifted = first.diagnostics.model_copy(
        update={"scheduled_wealth": first.diagnostics.scheduled_wealth + 1.0}
    )
    second = _make_result(balance_start=balance_start)
    second = second.model_copy(update={"diagnostics": shifted})

    assert first != second


def test_equal_results_with_matching_arrays_and_scalars_compare_equal():
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0]])

    first = _make_result(balance_start=balance_start)
    second = _make_result(balance_start=balance_start.copy())

    assert first == second


def test_results_with_differing_arrays_compare_unequal():
    first = _make_result(balance_start=np.array([[1.0, 2.0], [3.0, 4.0]]))
    second = _make_result(balance_start=np.array([[1.0, 2.0], [3.0, 5.0]]))

    assert first != second


def test_results_with_differing_scalars_compare_unequal():
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0]])

    first = _make_result(balance_start=balance_start, num_runs_insufficient=0)
    second = _make_result(balance_start=balance_start, num_runs_insufficient=1)

    assert first != second


def _make_public_result(*, balance_start: np.ndarray) -> SimulationResult:
    percentiles = [5, 50, 95]
    num_runs, months = balance_start.shape
    wealth = np.zeros(months, dtype=np.float64)
    return SimulationResult(
        ran_at=datetime(2026, 1, 1),
        horizon_months=months,
        num_runs=num_runs,
        percentiles=percentiles,
        start_month=(2026, 1),
        balance_start=balance_start,
        withdrawals_essential=np.zeros((len(percentiles), months), dtype=np.float64),
        withdrawals_discretionary=np.zeros(
            (len(percentiles), months), dtype=np.float64
        ),
        withdrawals_general=np.zeros((len(percentiles), months), dtype=np.float64),
        withdrawals_total=np.zeros((len(percentiles), months), dtype=np.float64),
        withdrawals_total_by_run=np.zeros((num_runs, months), dtype=np.float64),
        savings_stock_allocation=np.zeros((len(percentiles), months), dtype=np.float64),
        wealth_job=wealth,
        wealth_social_security=wealth.copy(),
        wealth_pension=wealth.copy(),
        wealth_manual=wealth.copy(),
        contributions=(),
        total_contributions=wealth.copy(),
        total_payroll_requested=wealth.copy(),
        total_payroll_actual=wealth.copy(),
        num_runs_insufficient=0,
        diagnostics=empty_diagnostics(months=months),
        resolved_assumptions=_resolved_assumptions(),
    )


def test_public_simulation_result_equality_compares_ndarray_fields():
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]], dtype=np.float64)

    first = _make_public_result(balance_start=balance_start)
    second = _make_public_result(balance_start=balance_start.copy())

    assert first == second


def test_public_simulation_result_inequality_on_differing_wealth_band():
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]], dtype=np.float64)
    first = _make_public_result(balance_start=balance_start)
    second = first.model_copy(update={"wealth_job": first.wealth_job + 1.0})

    assert first != second


def test_public_simulation_result_inequality_on_differing_per_run_total():
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]], dtype=np.float64)
    first = _make_public_result(balance_start=balance_start)
    changed = first.withdrawals_total_by_run.copy()
    changed[-1, -1] += 1.0
    second = first.model_copy(update={"withdrawals_total_by_run": changed})

    assert first != second


def test_public_simulation_result_inequality_on_differing_assumptions():
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]], dtype=np.float64)
    first = _make_public_result(balance_start=balance_start)
    changed_inflation = first.resolved_assumptions.annual_inflation + 0.01
    second = first.model_copy(
        update={
            "resolved_assumptions": first.resolved_assumptions.model_copy(
                update={"annual_inflation": changed_inflation}
            )
        }
    )

    assert first != second


def test_analysis_array_fields_are_disjoint_from_public_array_fields() -> None:
    assert set(ANALYSIS_ARRAY_FIELDS).isdisjoint(PUBLIC_ARRAY_FIELDS)


def test_every_ndarray_field_is_in_a_comparison_tuple() -> None:
    ndarray_fields = {
        name
        for name, field in SimulationResult.model_fields.items()
        if field.annotation is np.ndarray
    }

    assert ndarray_fields <= set(PUBLIC_ARRAY_FIELDS) | set(ANALYSIS_ARRAY_FIELDS)


def test_contribution_series_result_equality_compares_arrays() -> None:
    requested = np.array([10.0, 20.0], dtype=np.float64)
    actual = np.array([5.0, 15.0], dtype=np.float64)
    first = ContributionSeriesResult(
        row_index=0,
        owner="person1",
        funding="payroll",
        destination_type="traditional_401k",
        requested=requested,
        actual=actual,
    )
    same = ContributionSeriesResult(
        row_index=0,
        owner="person1",
        funding="payroll",
        destination_type="traditional_401k",
        requested=requested.copy(),
        actual=actual.copy(),
    )
    changed = same.model_copy(
        update={"actual": np.array([5.0, 16.0], dtype=np.float64)}
    )

    assert first == same
    assert first != changed
    assert first != "not a contribution series"


def test_public_result_equality_compares_contribution_fields() -> None:
    balance_start = np.array([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]])
    first = _make_public_result(balance_start=balance_start)
    series = ContributionSeriesResult(
        row_index=0,
        owner="person1",
        funding="payroll",
        destination_type="traditional_401k",
        requested=np.array([10.0, 20.0], dtype=np.float64),
        actual=np.array([10.0, 20.0], dtype=np.float64),
    )
    with_contributions = first.model_copy(
        update={
            "contributions": (series,),
            "total_contributions": np.array([10.0, 20.0], dtype=np.float64),
            "total_payroll_requested": np.array([10.0, 20.0], dtype=np.float64),
            "total_payroll_actual": np.array([10.0, 20.0], dtype=np.float64),
        }
    )
    changed_totals = with_contributions.model_copy(
        update={
            "total_contributions": np.array([10.0, 21.0], dtype=np.float64),
        }
    )

    assert first != with_contributions
    assert with_contributions != changed_totals


def test_contribution_totals_are_horizon_public_fields() -> None:
    for name in (
        "total_contributions",
        "total_payroll_requested",
        "total_payroll_actual",
    ):
        assert name in HORIZON_ARRAY_FIELDS
        assert name in PUBLIC_ARRAY_FIELDS
