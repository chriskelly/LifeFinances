from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from core.accounts import EMPLOYER_ACCOUNT_TYPES, AccountType, Owner

FundingSource = Literal["payroll", "savings"]


class Contribution(BaseModel):
    label: str | None = None
    annual_amount: Decimal = Field(ge=0)
    destination_type: AccountType
    owner: Owner
    funding: FundingSource = "savings"

    @model_validator(mode="after")
    def _validate_funding_rules(self) -> Contribution:
        if self.funding == "payroll":
            if self.owner == "joint":
                raise ValueError("payroll contributions require a person owner")
            if self.destination_type not in EMPLOYER_ACCOUNT_TYPES:
                raise ValueError(
                    "payroll contributions must use an employer account type"
                )
            return self
        if self.destination_type in EMPLOYER_ACCOUNT_TYPES:
            raise ValueError(
                "savings contributions must use traditional_ira, roth_ira, or taxable"
            )
        if self.owner == "joint" and self.destination_type != "taxable":
            raise ValueError(
                "traditional and Roth contributions require a person owner"
            )
        return self
