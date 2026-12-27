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
