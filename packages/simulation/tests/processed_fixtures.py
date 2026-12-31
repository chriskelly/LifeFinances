import numpy as np
from core.models import DEFAULT_BLOCK_SIZE_MONTHS
from simulation.buckets import ProcessedAccount
from simulation.market_data.inflation import InflationResolved, annual_to_monthly
from simulation.planning_returns import PlanningReturns
from simulation.preprocess import ProcessedContributionSeries, ProcessedPlan


def _resolver_fixtures() -> tuple[InflationResolved, PlanningReturns]:
    annual_inflation = 0.02
    return (
        InflationResolved(
            annual=annual_inflation,
            monthly=annual_to_monthly(annual_inflation),
            source="manual",
        ),
        PlanningReturns(
            annual_stocks=0.05,
            annual_bonds=0.02,
            annual_stock_log_variance=0.03,
            block_size_months=DEFAULT_BLOCK_SIZE_MONTHS,
            stock_volatility_scale=1.0,
        ),
    )


def _flat_processed(
    months: int,
    *,
    starting_balance: float,
    basis: float | None = None,
    essential_real: np.ndarray | None = None,
    contributions: tuple[ProcessedContributionSeries, ...] = (),
) -> ProcessedPlan:
    zeros = np.zeros(months, dtype=np.float64)
    inflation_resolved, planning_resolved = _resolver_fixtures()
    return ProcessedPlan(
        months=months,
        accounts=(
            ProcessedAccount(
                index=0,
                account_type="taxable",
                owner="joint",
                balance=starting_balance,
                basis=starting_balance if basis is None else basis,
            ),
        ),
        income_real=zeros.copy(),
        total_contributions=zeros.copy(),
        total_payroll_requested=zeros.copy(),
        total_payroll_actual=zeros.copy(),
        contributions=contributions,
        essential_real=zeros.copy() if essential_real is None else essential_real,
        discretionary_real=zeros.copy(),
        rra=np.full(months, 4.0),
        stock_allocation_total_portfolio=np.full(months, 0.5),
        legacy_stock_allocation=0.5,
        spending_tilt=zeros.copy(),
        npv_income_without_current=zeros.copy(),
        npv_contributions_without_current=zeros.copy(),
        npv_essential_without_current=zeros.copy(),
        npv_discretionary_without_current=zeros.copy(),
        legacy_npv=zeros.copy(),
        cumulative_1_plus_g_over_1_plus_r=np.arange(months, 0, -1, dtype=np.float64),
        monthly_planning_stocks=0.0,
        monthly_planning_bonds=0.0,
        gross_job=zeros.copy(),
        gross_social_security=zeros.copy(),
        gross_pension=zeros.copy(),
        gross_manual=zeros.copy(),
        manual_gross_real=zeros.copy(),
        taxes=zeros.copy(),
        inflation_resolved=inflation_resolved,
        planning_resolved=planning_resolved,
    )
