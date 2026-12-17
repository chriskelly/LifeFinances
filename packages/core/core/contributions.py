from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, model_validator

from core.accounts import EMPLOYER_ACCOUNT_TYPES, Account, AccountType, Owner
from core.streams import PersonId

if TYPE_CHECKING:
    from core.models import PersonHousehold, Plan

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


def migrate_legacy_deferrals(plan: Plan) -> Plan:
    from core.models import Plan, Portfolio

    accounts = list(plan.portfolio.accounts)
    contributions = list(plan.portfolio.contributions)
    added = False

    people: list[tuple[PersonId, PersonHousehold]] = [
        ("person1", plan.household.person1)
    ]
    person2 = plan.household.person2
    if person2 is not None:
        people.append(("person2", person2))

    for owner, person in people:
        payroll_jobs = [job for job in person.jobs if job.annual_tax_deferred > 0]
        if not payroll_jobs:
            continue
        if not any(
            account.account_type == "traditional_401k" and account.owner == owner
            for account in accounts
        ):
            accounts.append(
                Account(
                    account_type="traditional_401k",
                    owner=owner,
                    balance=Decimal(0),
                    basis=Decimal(0),
                )
            )
        contributions.extend(
            Contribution(
                label=job.label,
                annual_amount=job.annual_tax_deferred,
                destination_type="traditional_401k",
                owner=owner,
                funding="payroll",
            )
            for job in payroll_jobs
        )
        added = True

    if not added:
        return plan

    portfolio = Portfolio.model_validate(
        {
            **plan.portfolio.model_dump(),
            "accounts": accounts,
            "contributions": contributions,
        }
    )
    return Plan.model_validate(
        {**plan.model_dump(), "portfolio": portfolio.model_dump()}
    )
