from __future__ import annotations

import numpy as np

from simulation.composition import WealthBySource
from simulation.preprocess import ProcessedPlan
from simulation.result import (
    RAW_ARRAY_FIELDS,
    ContributionSeriesResult,
    RawSimulationResult,
    ResolvedAssumptions,
    SimulationResult,
)


def _percentile_arrays(
    raw: RawSimulationResult, *, percentiles: list[int]
) -> dict[str, np.ndarray]:
    return {
        name: np.percentile(getattr(raw, name), percentiles, axis=0)
        for name in RAW_ARRAY_FIELDS
    }


def build_public_result(
    raw: RawSimulationResult,
    *,
    percentiles: list[int],
    composition: WealthBySource,
    start_month: tuple[int, int],
    resolved_assumptions: ResolvedAssumptions,
    processed: ProcessedPlan,
) -> SimulationResult:
    reduced = _percentile_arrays(raw, percentiles=percentiles)
    contributions = tuple(
        ContributionSeriesResult(
            row_index=series.row_index,
            owner=series.owner,
            funding=series.funding,
            destination_type=series.destination_type,
            requested=series.requested,
            actual=series.actual,
        )
        for series in processed.contributions
    )
    return SimulationResult(
        ran_at=raw.ran_at,
        horizon_months=raw.horizon_months,
        num_runs=raw.num_runs,
        percentiles=list(percentiles),
        start_month=start_month,
        balance_start=reduced["balance_start"],
        withdrawals_essential=reduced["withdrawals_essential"],
        withdrawals_discretionary=reduced["withdrawals_discretionary"],
        withdrawals_general=reduced["withdrawals_general"],
        withdrawals_total=reduced["withdrawals_total"],
        withdrawals_total_by_run=raw.withdrawals_total,
        savings_stock_allocation=reduced["savings_stock_allocation"],
        wealth_job=composition.job,
        wealth_social_security=composition.social_security,
        wealth_pension=composition.pension,
        wealth_manual=composition.manual,
        contributions=contributions,
        total_contributions=processed.total_contributions,
        total_payroll_requested=processed.total_payroll_requested,
        total_payroll_actual=processed.total_payroll_actual,
        num_runs_insufficient=raw.num_runs_insufficient,
        diagnostics=raw.diagnostics,
        resolved_assumptions=resolved_assumptions,
    )
