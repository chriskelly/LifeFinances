from __future__ import annotations

import math
from dataclasses import dataclass

from core.models import FilingStatus

from domain.statutory.taxes import (
    EARLY_WITHDRAWAL_PENALTY_RATE,
    FEDERAL_BRACKETS,
    FEDERAL_LTCG_BRACKETS,
    FEDERAL_STANDARD_DEDUCTION,
    STATE_BRACKETS,
    STATE_STANDARD_DEDUCTION,
    Bracket,
)

FloatBracket = tuple[float, float, float]


@dataclass(frozen=True)
class FloatTaxTables:
    federal_brackets: dict[FilingStatus, tuple[FloatBracket, ...]]
    federal_standard_deduction: dict[FilingStatus, float]
    federal_ltcg_brackets: dict[FilingStatus, tuple[FloatBracket, ...]]
    state_brackets: dict[str, dict[FilingStatus, tuple[FloatBracket, ...]]]
    state_standard_deduction: dict[str, dict[FilingStatus, float]]
    early_withdrawal_penalty_rate: float


@dataclass(frozen=True)
class FloatAnnualTaxBreakdown:
    federal_ordinary: float
    federal_capital_gains: float
    state: float
    early_withdrawal_penalty: float
    total: float


def _float_brackets(brackets: tuple[Bracket, ...]) -> tuple[FloatBracket, ...]:
    return tuple(
        (float(rate), float(cap), float(cumulative))
        for rate, cap, cumulative in brackets
    )


def _build_float_tax_tables() -> FloatTaxTables:
    return FloatTaxTables(
        federal_brackets={
            filing: _float_brackets(brackets)
            for filing, brackets in FEDERAL_BRACKETS.items()
        },
        federal_standard_deduction={
            filing: float(value) for filing, value in FEDERAL_STANDARD_DEDUCTION.items()
        },
        federal_ltcg_brackets={
            filing: _float_brackets(brackets)
            for filing, brackets in FEDERAL_LTCG_BRACKETS.items()
        },
        state_brackets={
            state: {
                filing: _float_brackets(brackets)
                for filing, brackets in schedules.items()
            }
            for state, schedules in STATE_BRACKETS.items()
        },
        state_standard_deduction={
            state: {filing: float(value) for filing, value in deductions.items()}
            for state, deductions in STATE_STANDARD_DEDUCTION.items()
        },
        early_withdrawal_penalty_rate=float(EARLY_WITHDRAWAL_PENALTY_RATE),
    )


_FLOAT_TAX_TABLES = _build_float_tax_tables()


def float_tax_tables() -> FloatTaxTables:
    return _FLOAT_TAX_TABLES


def _validate_amount(*, name: str, value: float) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if value < 0:
        raise ValueError(f"{name} must not be negative")


def _progressive_tax_float(
    *, brackets: tuple[FloatBracket, ...], taxable_income: float
) -> float:
    if taxable_income <= 0:
        return 0.0
    previous_cap = 0.0
    for rate, cap, cumulative_prior in brackets:
        if taxable_income < cap:
            return cumulative_prior + rate * (taxable_income - previous_cap)
        previous_cap = cap
    raise ValueError("annual taxable income exceeds the highest tax bracket")


def _long_term_capital_gains_tax_float(
    *,
    brackets: tuple[FloatBracket, ...],
    ordinary_taxable_income: float,
    capital_gains_taxable: float,
) -> float:
    if capital_gains_taxable <= 0:
        return 0.0
    return _progressive_tax_float(
        brackets=brackets,
        taxable_income=ordinary_taxable_income + capital_gains_taxable,
    ) - _progressive_tax_float(
        brackets=brackets,
        taxable_income=ordinary_taxable_income,
    )


def annual_tax_float(
    *,
    filing_status: FilingStatus,
    state: str | None,
    ordinary_income: float,
    social_security_income: float,
    capital_gains: float,
    early_withdrawal_penalty_base: float,
    year: int,
) -> FloatAnnualTaxBreakdown:
    """Float mirror of ``annual_tax`` using tables generated from Decimal."""
    _validate_amount(name="ordinary_income", value=ordinary_income)
    _validate_amount(name="social_security_income", value=social_security_income)
    _validate_amount(name="capital_gains", value=capital_gains)
    _validate_amount(
        name="early_withdrawal_penalty_base",
        value=early_withdrawal_penalty_base,
    )
    tables = float_tax_tables()
    if filing_status not in tables.federal_brackets:
        raise ValueError(f"unsupported filing status: {filing_status!r}")
    if state is not None and state not in tables.state_brackets:
        raise ValueError(f"unsupported state: {state!r}")
    if social_security_income > ordinary_income:
        raise ValueError("social_security_income must not exceed ordinary_income")

    deduction = tables.federal_standard_deduction[filing_status]
    ordinary_taxable = max(0.0, ordinary_income - deduction)
    unused_deduction = max(0.0, deduction - ordinary_income)
    capital_gains_taxable = max(0.0, capital_gains - unused_deduction)

    federal_ordinary = _progressive_tax_float(
        brackets=tables.federal_brackets[filing_status],
        taxable_income=ordinary_taxable,
    )
    federal_capital_gains = _long_term_capital_gains_tax_float(
        brackets=tables.federal_ltcg_brackets[filing_status],
        ordinary_taxable_income=ordinary_taxable,
        capital_gains_taxable=capital_gains_taxable,
    )

    if state is None:
        state_tax = 0.0
    else:
        state_ordinary = ordinary_income - social_security_income
        state_taxable = (
            state_ordinary
            + capital_gains
            - tables.state_standard_deduction[state][filing_status]
        )
        state_tax = _progressive_tax_float(
            brackets=tables.state_brackets[state][filing_status],
            taxable_income=state_taxable,
        )

    early_withdrawal_penalty = (
        tables.early_withdrawal_penalty_rate * early_withdrawal_penalty_base
    )
    total = (
        federal_ordinary + federal_capital_gains + state_tax + early_withdrawal_penalty
    )
    return FloatAnnualTaxBreakdown(
        federal_ordinary=federal_ordinary,
        federal_capital_gains=federal_capital_gains,
        state=state_tax,
        early_withdrawal_penalty=early_withdrawal_penalty,
        total=total,
    )
