from simulation.result import ResolvedAssumptions

from .simulation_helpers import resolved_assumptions


def test_resolved_assumptions_matches_expected_defaults() -> None:
    assert resolved_assumptions() == ResolvedAssumptions(
        annual_inflation=0.02,
        annual_stock_return=0.05,
        annual_bond_return=0.02,
        annual_stock_log_variance=0.03,
        planning_preset="fixed",
        inflation_source="manual",
    )
