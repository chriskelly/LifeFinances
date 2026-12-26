from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from core.models import FilingStatus
from pydantic import BaseModel

from domain.statutory.taxes import (
    EARLY_WITHDRAWAL_PENALTY_RATE,
    FEDERAL_BRACKETS,
    FEDERAL_LTCG_BRACKETS,
    FEDERAL_STANDARD_DEDUCTION,
    STATE_BRACKETS,
    STATE_STANDARD_DEDUCTION,
)
from domain.taxes.brackets import (
    annual_income_tax,
    long_term_capital_gains_tax,
    progressive_tax,
)

_CENTS = Decimal("0.01")
_ZERO = Decimal("0.00")


class AnnualTaxBreakdown(BaseModel):
    federal_ordinary: Decimal
    federal_capital_gains: Decimal
    state: Decimal
    early_withdrawal_penalty: Decimal
    total: Decimal


def _validate_amount(*, name: str, value: Decimal) -> None:
    if not value.is_finite():
        raise ValueError(f"{name} must be finite")
    if value < 0:
        raise ValueError(f"{name} must not be negative")


def annual_tax(
    *,
    filing_status: FilingStatus,
    state: str | None,
    ordinary_income: Decimal,
    social_security_income: Decimal,
    capital_gains: Decimal,
    early_withdrawal_penalty_base: Decimal,
    year: int,
) -> AnnualTaxBreakdown:
    """Federal ordinary, federal LTCG, state, and penalty tax for one year.

    ``ordinary_income`` is total federal ordinary income including
    ``social_security_income``; state tax excludes the Social Security amount.
    Tables are 2026 real dollars with full indexing, so ``year`` is reserved for
    future table generations and does not change the arithmetic today.
    """
    _validate_amount(name="ordinary_income", value=ordinary_income)
    _validate_amount(name="social_security_income", value=social_security_income)
    _validate_amount(name="capital_gains", value=capital_gains)
    _validate_amount(
        name="early_withdrawal_penalty_base",
        value=early_withdrawal_penalty_base,
    )
    if filing_status not in FEDERAL_BRACKETS:
        raise ValueError(f"unsupported filing status: {filing_status!r}")
    if state is not None and state not in STATE_BRACKETS:
        raise ValueError(f"unsupported state: {state!r}")
    if social_security_income > ordinary_income:
        raise ValueError("social_security_income must not exceed ordinary_income")

    deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]
    ordinary_taxable = max(_ZERO, ordinary_income - deduction)
    unused_deduction = max(_ZERO, deduction - ordinary_income)
    capital_gains_taxable = max(_ZERO, capital_gains - unused_deduction)

    federal_ordinary = progressive_tax(
        FEDERAL_BRACKETS[filing_status], ordinary_taxable
    )
    federal_capital_gains = long_term_capital_gains_tax(
        brackets=FEDERAL_LTCG_BRACKETS[filing_status],
        ordinary_taxable_income=ordinary_taxable,
        capital_gains_taxable=capital_gains_taxable,
    )

    if state is None:
        state_tax = _ZERO
    else:
        state_ordinary = ordinary_income - social_security_income
        state_tax = annual_income_tax(
            brackets=STATE_BRACKETS[state][filing_status],
            standard_deduction=STATE_STANDARD_DEDUCTION[state][filing_status],
            annual_income=state_ordinary + capital_gains,
        )

    early_withdrawal_penalty = (
        EARLY_WITHDRAWAL_PENALTY_RATE * early_withdrawal_penalty_base
    ).quantize(_CENTS, rounding=ROUND_HALF_UP)
    total = (
        federal_ordinary + federal_capital_gains + state_tax + early_withdrawal_penalty
    ).quantize(_CENTS, rounding=ROUND_HALF_UP)

    return AnnualTaxBreakdown(
        federal_ordinary=federal_ordinary,
        federal_capital_gains=federal_capital_gains,
        state=state_tax,
        early_withdrawal_penalty=early_withdrawal_penalty,
        total=total,
    )
