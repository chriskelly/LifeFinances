"""Contribution cashflow series shared across payroll and cashflow projections."""

from __future__ import annotations

from decimal import Decimal

from core.accounts import AccountType, Owner
from core.contributions import FundingSource
from pydantic import BaseModel


class ContributionSeries(BaseModel):
    row_index: int
    owner: Owner
    funding: FundingSource
    destination_type: AccountType
    requested: list[Decimal]
    actual: list[Decimal]


def clamp_requested(
    *, requested: list[Decimal], remaining: list[Decimal]
) -> tuple[list[Decimal], list[Decimal]]:
    actual: list[Decimal] = []
    updated_remaining: list[Decimal] = []
    for request, available_amount in zip(requested, remaining, strict=True):
        available = max(available_amount, Decimal("0.00"))
        funded = min(request, available)
        actual.append(funded)
        updated_remaining.append(available_amount - funded)
    return actual, updated_remaining
