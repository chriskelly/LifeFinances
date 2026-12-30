from dataclasses import replace
from datetime import datetime

import numpy as np
from core.models import DEFAULT_PERCENTILES
from simulation.aggregate import build_public_result
from simulation.composition import WealthBySource
from simulation.diagnostics import empty_diagnostics
from simulation.preprocess import ProcessedContributionSeries
from simulation.result import (
    RAW_ARRAY_FIELDS,
    ContributionSeriesResult,
    RawSimulationResult,
    ResolvedAssumptions,
)

from .processed_fixtures import _flat_processed

_NUM_RUNS = 3
_MONTHS = 2
# One distinct 2-D array per raw field so a swapped field->field mapping in
# build_public_result cannot pass. Runs ascend so percentiles [0, 50, 100]
# pick min/median/max deterministically.
_BASE = np.array([[1.0, 10.0], [2.0, 20.0], [3.0, 30.0]], dtype=np.float64)
_RAW_ARRAYS = {
    field: _BASE * float(index + 1) for index, field in enumerate(RAW_ARRAY_FIELDS)
}


def _resolved_assumptions() -> ResolvedAssumptions:
    return ResolvedAssumptions(
        annual_inflation=0.02,
        annual_stock_return=0.05,
        annual_bond_return=0.02,
        annual_stock_log_variance=0.03,
        planning_preset="fixed",
        inflation_source="manual",
    )


def _processed():
    return _flat_processed(_MONTHS, starting_balance=0.0)


def _composition() -> WealthBySource:
    zeros = np.zeros(_MONTHS, dtype=np.float64)
    return WealthBySource(
        job=zeros.copy(),
        social_security=zeros.copy(),
        pension=zeros.copy(),
        manual=zeros.copy(),
    )


def _raw() -> RawSimulationResult:
    diagnostics = empty_diagnostics(months=_MONTHS).model_copy(
        update={"scheduled_wealth": np.arange(_MONTHS, dtype=np.float64)}
    )
    return RawSimulationResult(
        ran_at=datetime(2026, 1, 1),
        horizon_months=_MONTHS,
        num_runs=_NUM_RUNS,
        num_runs_insufficient=0,
        balance_start=_RAW_ARRAYS["balance_start"],
        withdrawals_essential=_RAW_ARRAYS["withdrawals_essential"],
        withdrawals_discretionary=_RAW_ARRAYS["withdrawals_discretionary"],
        withdrawals_general=_RAW_ARRAYS["withdrawals_general"],
        withdrawals_total=_RAW_ARRAYS["withdrawals_total"],
        savings_stock_allocation=_RAW_ARRAYS["savings_stock_allocation"],
        diagnostics=diagnostics,
    )


def test_build_public_result_reduces_each_array_field_along_runs():
    percentiles = [0, 50, 100]  # min / median / max
    start_month = (2026, 1)
    raw = _raw()
    composition = _composition()

    result = build_public_result(
        raw,
        percentiles=percentiles,
        composition=composition,
        start_month=start_month,
        resolved_assumptions=_resolved_assumptions(),
        processed=_processed(),
    )

    for field, raw_array in _RAW_ARRAYS.items():
        reduced = getattr(result, field)
        assert reduced.shape == (len(percentiles), _MONTHS)
        np.testing.assert_allclose(
            reduced, np.percentile(raw_array, percentiles, axis=0)
        )

    # Hand-derived: for 3 runs ascending per column, [0, 50, 100] percentiles are
    # exactly min/median/max, i.e. the raw rows unchanged — independent of numpy.
    first_field = RAW_ARRAY_FIELDS[0]
    np.testing.assert_allclose(getattr(result, first_field), _RAW_ARRAYS[first_field])
    assert result.percentiles == percentiles
    assert result.num_runs == _NUM_RUNS
    assert result.start_month == start_month


def test_build_public_result_carries_resolved_assumptions() -> None:
    assumptions = _resolved_assumptions()
    result = build_public_result(
        _raw(),
        percentiles=list(DEFAULT_PERCENTILES),
        composition=_composition(),
        start_month=(2026, 1),
        resolved_assumptions=assumptions,
        processed=_processed(),
    )
    assert result.resolved_assumptions == assumptions


def test_build_public_result_reuses_raw_diagnostics() -> None:
    raw = _raw()

    result = build_public_result(
        raw,
        percentiles=list(DEFAULT_PERCENTILES),
        composition=_composition(),
        start_month=(2026, 1),
        resolved_assumptions=_resolved_assumptions(),
        processed=_processed(),
    )

    assert result.diagnostics is raw.diagnostics


def test_build_public_result_retains_per_run_total_withdrawals() -> None:
    # Identity is the contract; the value pin guards the fixture wiring.
    raw = _raw()

    result = build_public_result(
        raw,
        percentiles=list(DEFAULT_PERCENTILES),
        composition=_composition(),
        start_month=(2026, 1),
        resolved_assumptions=_resolved_assumptions(),
        processed=_processed(),
    )

    assert result.withdrawals_total_by_run is raw.withdrawals_total
    np.testing.assert_array_equal(
        result.withdrawals_total_by_run, _RAW_ARRAYS["withdrawals_total"]
    )


def test_build_public_result_carries_processed_contributions() -> None:
    requested = np.array([10.0, 20.0], dtype=np.float64)
    actual = np.array([5.0, 15.0], dtype=np.float64)
    processed = replace(
        _processed(),
        contributions=(
            ProcessedContributionSeries(
                row_index=0,
                owner="person1",
                funding="payroll",
                destination_type="traditional_401k",
                requested=requested,
                actual=actual,
            ),
        ),
        total_contributions=actual,
        total_payroll_requested=requested,
        total_payroll_actual=actual,
    )

    result = build_public_result(
        _raw(),
        percentiles=list(DEFAULT_PERCENTILES),
        composition=_composition(),
        start_month=(2026, 1),
        resolved_assumptions=_resolved_assumptions(),
        processed=processed,
    )

    assert result.contributions == (
        ContributionSeriesResult(
            row_index=0,
            owner="person1",
            funding="payroll",
            destination_type="traditional_401k",
            requested=requested,
            actual=actual,
        ),
    )
    np.testing.assert_array_equal(result.total_contributions, actual)
    np.testing.assert_array_equal(result.total_payroll_requested, requested)
    np.testing.assert_array_equal(result.total_payroll_actual, actual)
