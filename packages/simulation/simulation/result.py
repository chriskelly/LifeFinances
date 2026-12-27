from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

import numpy as np
from core.accounts import AccountType, Owner
from core.contributions import FundingSource
from core.models import PlanningPreset
from pydantic import BaseModel, ConfigDict, model_validator

from simulation.diagnostics import SimulationDiagnostics, eq_ndarray_model
from simulation.market_data.cache import MarketDataSource
from simulation.market_data.inflation import InflationResolved
from simulation.planning_returns import PlanningReturns

# Manual inflation is user-entered; every other source is a market feed, so the
# domain is exactly `MarketDataSource` plus that one case.
InflationSource = Literal["manual"] | MarketDataSource

RAW_ARRAY_FIELDS = (
    "balance_start",
    "withdrawals_essential",
    "withdrawals_discretionary",
    "withdrawals_general",
    "withdrawals_total",
    "savings_stock_allocation",
)

HORIZON_ARRAY_FIELDS = (
    "wealth_job",
    "wealth_social_security",
    "wealth_pension",
    "wealth_manual",
    "total_contributions",
    "total_payroll_requested",
    "total_payroll_actual",
)

CONTRIBUTION_ARRAY_FIELDS = ("requested", "actual")

PUBLIC_ARRAY_FIELDS = (
    *RAW_ARRAY_FIELDS,
    *HORIZON_ARRAY_FIELDS,
)

# Equality-only: adding these to PUBLIC_ARRAY_FIELDS would expose a 2-D array
# through the /api/result/series whitelist, and eq_ndarray_model treats any
# field omitted from array_fields as a scalar.
ANALYSIS_ARRAY_FIELDS = ("withdrawals_total_by_run",)


class RawSimulationResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    ran_at: datetime
    horizon_months: int
    num_runs: int
    balance_start: np.ndarray
    withdrawals_essential: np.ndarray
    withdrawals_discretionary: np.ndarray
    withdrawals_general: np.ndarray
    withdrawals_total: np.ndarray
    savings_stock_allocation: np.ndarray
    num_runs_insufficient: int
    diagnostics: SimulationDiagnostics

    def __eq__(self, other: Any) -> bool:
        # Pydantic's generated __eq__ compares fields with `==`, which raises
        # on np.ndarray fields ("truth value of an array is ambiguous").
        if not isinstance(other, RawSimulationResult):
            return NotImplemented
        return eq_ndarray_model(self, other, array_fields=RAW_ARRAY_FIELDS)


class ResolvedAssumptions(BaseModel):
    annual_inflation: float
    annual_stock_return: float
    annual_bond_return: float
    annual_stock_log_variance: float
    planning_preset: PlanningPreset
    inflation_source: InflationSource
    inflation_observation_date: date | None = None
    sp500_source: MarketDataSource | None = None
    sp500_observation_date: date | None = None
    treasury_source: MarketDataSource | None = None
    treasury_observation_date: date | None = None

    @model_validator(mode="after")
    def _require_paired_market_provenance(self) -> ResolvedAssumptions:
        """A feed either was consumed (source + date) or was not (both unset).

        Display code reads the date whenever the source is set, so a half-set
        pair would render as an attribute error on a `None` date rather than
        being caught here.
        """
        for feed in ("sp500", "treasury"):
            source = getattr(self, f"{feed}_source")
            observation_date = getattr(self, f"{feed}_observation_date")
            if (source is None) != (observation_date is None):
                raise ValueError(
                    f"{feed} provenance must set both source and observation "
                    "date, or neither"
                )
        return self


def build_resolved_assumptions(
    *,
    inflation: InflationResolved,
    planning: PlanningReturns,
    preset: PlanningPreset,
) -> ResolvedAssumptions:
    inflation_source = (
        "manual" if inflation.source == "manual" else inflation.market_source
    )
    if inflation_source is None:
        raise ValueError("suggested inflation is missing market provenance")
    return ResolvedAssumptions(
        annual_inflation=inflation.annual,
        annual_stock_return=planning.annual_stocks,
        annual_bond_return=planning.annual_bonds,
        annual_stock_log_variance=planning.annual_stock_log_variance,
        planning_preset=preset,
        inflation_source=inflation_source,
        inflation_observation_date=inflation.observation_date,
        sp500_source=planning.sp500.source if planning.sp500 else None,
        sp500_observation_date=(
            planning.sp500.observation_date if planning.sp500 else None
        ),
        treasury_source=planning.treasury.source if planning.treasury else None,
        treasury_observation_date=(
            planning.treasury.observation_date if planning.treasury else None
        ),
    )


class ContributionSeriesResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    row_index: int
    owner: Owner
    funding: FundingSource
    destination_type: AccountType
    requested: np.ndarray
    actual: np.ndarray

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, ContributionSeriesResult):
            return NotImplemented
        return eq_ndarray_model(self, other, array_fields=CONTRIBUTION_ARRAY_FIELDS)


class SimulationResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    ran_at: datetime
    horizon_months: int
    num_runs: int
    percentiles: list[int]
    start_month: tuple[int, int]
    balance_start: np.ndarray
    withdrawals_essential: np.ndarray
    withdrawals_discretionary: np.ndarray
    withdrawals_general: np.ndarray
    withdrawals_total: np.ndarray
    # Per-run total spending for path-level analysis; retained by reference,
    # not a percentile series. Treat as read-only.
    withdrawals_total_by_run: np.ndarray
    savings_stock_allocation: np.ndarray
    wealth_job: np.ndarray
    wealth_social_security: np.ndarray
    wealth_pension: np.ndarray
    wealth_manual: np.ndarray
    contributions: tuple[ContributionSeriesResult, ...]
    total_contributions: np.ndarray
    total_payroll_requested: np.ndarray
    total_payroll_actual: np.ndarray
    num_runs_insufficient: int
    diagnostics: SimulationDiagnostics
    resolved_assumptions: ResolvedAssumptions

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, SimulationResult):
            return NotImplemented
        return eq_ndarray_model(
            self, other, array_fields=PUBLIC_ARRAY_FIELDS + ANALYSIS_ARRAY_FIELDS
        )


__all__ = [
    "CONTRIBUTION_ARRAY_FIELDS",
    "ContributionSeriesResult",
    "InflationSource",
    "HORIZON_ARRAY_FIELDS",
    "PUBLIC_ARRAY_FIELDS",
    "RAW_ARRAY_FIELDS",
    "RawSimulationResult",
    "ResolvedAssumptions",
    "SimulationDiagnostics",
    "SimulationResult",
    "build_resolved_assumptions",
]
