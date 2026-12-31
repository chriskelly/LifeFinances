from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import BaseModel, Field, model_validator

from core.streams import PersonId

if TYPE_CHECKING:
    from core.models import Plan

AccountTreatment = Literal["traditional", "roth", "taxable"]

AccountType = Literal[
    "traditional_401k",
    "traditional_403b",
    "traditional_457b",
    "traditional_ira",
    "roth_401k",
    "roth_403b",
    "roth_457b",
    "roth_ira",
    "taxable",
]

Owner = PersonId | Literal["joint"]
OWNERS: tuple[Owner, ...] = (*get_args(PersonId), "joint")

ACCOUNT_TYPES: tuple[AccountType, ...] = get_args(AccountType)

ACCOUNT_TREATMENTS: dict[AccountType, AccountTreatment] = {
    "traditional_401k": "traditional",
    "traditional_403b": "traditional",
    "traditional_457b": "traditional",
    "traditional_ira": "traditional",
    "roth_401k": "roth",
    "roth_403b": "roth",
    "roth_457b": "roth",
    "roth_ira": "roth",
    "taxable": "taxable",
}

EMPLOYER_ACCOUNT_TYPES: frozenset[AccountType] = frozenset(
    {
        "traditional_401k",
        "traditional_403b",
        "traditional_457b",
        "roth_401k",
        "roth_403b",
        "roth_457b",
    }
)


class Account(BaseModel):
    label: str | None = None
    account_type: AccountType
    owner: Owner
    balance: Decimal = Field(ge=0)
    basis: Decimal = Field(ge=0)

    @property
    def treatment(self) -> AccountTreatment:
        return ACCOUNT_TREATMENTS[self.account_type]

    @model_validator(mode="after")
    def _validate_joint_owner(self) -> Account:
        if self.owner == "joint" and self.treatment != "taxable":
            raise ValueError("joint ownership is allowed only for taxable accounts")
        return self

    @model_validator(mode="after")
    def _validate_traditional_basis(self) -> Account:
        if self.treatment == "traditional" and self.basis != 0:
            raise ValueError("traditional accounts must have zero basis")
        return self


def _taxable_joint_account(*, balance: Decimal) -> Account:
    return Account(
        account_type="taxable",
        owner="joint",
        balance=balance,
        basis=Decimal(0),
    )


def synthesize_legacy_balance(plan: Plan) -> Plan:
    if any(account.balance > 0 for account in plan.portfolio.accounts):
        return plan
    legacy_balance = plan.portfolio.current_savings_balance
    if legacy_balance <= 0:
        return plan
    copied = plan.model_copy(deep=True)
    for account in copied.portfolio.accounts:
        if (
            account.account_type == "taxable"
            and account.owner == "joint"
            and account.balance == 0
            and account.basis == 0
        ):
            account.balance = legacy_balance
            return copied
    copied.portfolio.accounts.append(_taxable_joint_account(balance=legacy_balance))
    return copied


def ensure_taxable_account(plan: Plan) -> Plan:
    if any(account.account_type == "taxable" for account in plan.portfolio.accounts):
        return plan
    copied = plan.model_copy(deep=True)
    copied.portfolio.accounts.append(_taxable_joint_account(balance=Decimal(0)))
    return copied


def normalize_portfolio_accounts(plan: Plan) -> Plan:
    return ensure_taxable_account(synthesize_legacy_balance(plan))
