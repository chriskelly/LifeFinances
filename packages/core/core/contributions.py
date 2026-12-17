from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel, Field, model_validator

from core.accounts import EMPLOYER_ACCOUNT_TYPES, Account, AccountType, Owner
from core.streams import PersonId

if TYPE_CHECKING:
    from core.models import Plan

FundingSource = Literal["payroll", "savings"]
LEGACY_DEFERRAL_DESTINATION: AccountType = "traditional_401k"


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
    from core.models import Plan

    accounts = list(plan.portfolio.accounts)
    contributions = list(plan.portfolio.contributions)
    added = False

    person_ids: tuple[PersonId, ...] = get_args(PersonId)
    for owner, person in zip(person_ids, plan.household.people, strict=False):
        payroll_jobs = [job for job in person.jobs if job.annual_tax_deferred > 0]
        if not payroll_jobs:
            continue
        if not any(
            account.account_type == LEGACY_DEFERRAL_DESTINATION
            and account.owner == owner
            for account in accounts
        ):
            accounts.append(
                Account(
                    account_type=LEGACY_DEFERRAL_DESTINATION,
                    owner=owner,
                    balance=Decimal(0),
                    basis=Decimal(0),
                )
            )
        contributions.extend(
            Contribution(
                label=job.label,
                annual_amount=job.annual_tax_deferred,
                destination_type=LEGACY_DEFERRAL_DESTINATION,
                owner=owner,
                funding="payroll",
            )
            for job in payroll_jobs
        )
        added = True

    if not added:
        return plan

    payload = plan.model_dump()
    payload["portfolio"]["accounts"] = [account.model_dump() for account in accounts]
    payload["portfolio"]["contributions"] = [
        contribution.model_dump() for contribution in contributions
    ]
    return Plan.model_validate(payload)
