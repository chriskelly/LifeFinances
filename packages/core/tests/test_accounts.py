from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from typing import get_args

import pytest
from core.accounts import (
    ACCOUNT_TREATMENTS,
    ACCOUNT_TYPES,
    EMPLOYER_ACCOUNT_TYPES,
    OWNERS,
    Account,
    AccountTreatment,
    AccountType,
)
from core.defaults import DEFAULT_SAVINGS_BALANCE, default_plan
from core.models import Plan, Portfolio
from core.repository import PlanRepository
from pydantic import ValidationError

RETIREMENT_ACCOUNT_TYPES: tuple[AccountType, ...] = (
    "traditional_401k",
    "traditional_403b",
    "traditional_457b",
    "traditional_ira",
    "roth_401k",
    "roth_403b",
    "roth_457b",
    "roth_ira",
)

TRADITIONAL_ACCOUNT_TYPES: tuple[AccountType, ...] = (
    "traditional_401k",
    "traditional_403b",
    "traditional_457b",
    "traditional_ira",
)


def make_account(**overrides: object) -> Account:
    data: dict[str, object] = {
        "account_type": "taxable",
        "owner": "joint",
        "balance": Decimal("100_000"),
        "basis": Decimal("100_000"),
    }
    data.update(overrides)
    return Account.model_validate(data)


def test_account_type_contract_is_exact_and_ordered() -> None:
    expected: tuple[AccountType, ...] = (
        "traditional_401k",
        "traditional_403b",
        "traditional_457b",
        "traditional_ira",
        "roth_401k",
        "roth_403b",
        "roth_457b",
        "roth_ira",
        "taxable",
    )

    assert get_args(AccountType) == expected
    assert ACCOUNT_TYPES == expected


def test_owners_are_the_two_people_plus_joint() -> None:
    assert OWNERS == ("person1", "person2", "joint")


@pytest.mark.parametrize(
    ("account_type", "expected"),
    [
        ("traditional_401k", "traditional"),
        ("traditional_403b", "traditional"),
        ("traditional_457b", "traditional"),
        ("traditional_ira", "traditional"),
        ("roth_401k", "roth"),
        ("roth_403b", "roth"),
        ("roth_457b", "roth"),
        ("roth_ira", "roth"),
        ("taxable", "taxable"),
    ],
)
def test_treatment_is_derived_from_account_type(
    account_type: AccountType, expected: AccountTreatment
) -> None:
    account = make_account(account_type=account_type, owner="person1", basis=Decimal(0))

    assert account.treatment == expected


def test_treatment_map_covers_exactly_the_account_types() -> None:
    assert set(ACCOUNT_TREATMENTS) == set(ACCOUNT_TYPES)


def test_employer_account_types_are_the_six_employer_plans() -> None:
    expected: frozenset[AccountType] = frozenset(
        {
            "traditional_401k",
            "traditional_403b",
            "traditional_457b",
            "roth_401k",
            "roth_403b",
            "roth_457b",
        }
    )

    assert EMPLOYER_ACCOUNT_TYPES == expected


@pytest.mark.parametrize("account_type", RETIREMENT_ACCOUNT_TYPES)
def test_joint_owner_rejected_for_retirement_accounts(
    account_type: AccountType,
) -> None:
    with pytest.raises(ValidationError, match="joint"):
        make_account(account_type=account_type, owner="joint", basis=Decimal(0))


def test_joint_owner_accepted_for_taxable_account() -> None:
    account = make_account(account_type="taxable", owner="joint")

    assert account.owner == "joint"


@pytest.mark.parametrize(
    ("account_type", "owner"),
    [
        ("traditional_401k", "person1"),
        ("traditional_401k", "person2"),
        ("roth_ira", "person1"),
        ("roth_ira", "person2"),
        ("taxable", "person1"),
        ("taxable", "person2"),
    ],
)
def test_person_owners_accepted(account_type: AccountType, owner: str) -> None:
    account = make_account(account_type=account_type, owner=owner, basis=Decimal(0))

    assert account.owner == owner


@pytest.mark.parametrize("field", ["balance", "basis"])
def test_negative_amounts_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        make_account(**{field: Decimal("-1")})


@pytest.mark.parametrize("field", ["balance", "basis"])
def test_amounts_are_required(field: str) -> None:
    data = make_account().model_dump()
    del data[field]

    with pytest.raises(ValidationError):
        Account.model_validate(data)


@pytest.mark.parametrize("account_type", TRADITIONAL_ACCOUNT_TYPES)
def test_traditional_accounts_reject_nonzero_basis(
    account_type: AccountType,
) -> None:
    with pytest.raises(ValidationError, match="basis"):
        make_account(account_type=account_type, owner="person1", basis=Decimal("1"))


@pytest.mark.parametrize(
    ("account_type", "owner"),
    [("roth_ira", "person1"), ("taxable", "person1")],
)
def test_basis_above_balance_is_accepted(account_type: AccountType, owner: str) -> None:
    account = make_account(
        account_type=account_type,
        owner=owner,
        balance=Decimal("50_000"),
        basis=Decimal("80_000"),
    )

    assert account.basis == Decimal("80_000")


def test_account_json_round_trip_omits_derived_treatment() -> None:
    account = make_account(
        label="Prior employer",
        account_type="traditional_ira",
        owner="person2",
        balance=Decimal("123_456.78"),
        basis=Decimal(0),
    )

    payload = account.model_dump()

    assert "treatment" not in payload
    assert Account.model_validate_json(account.model_dump_json()) == account


def test_portfolio_accounts_default_to_empty() -> None:
    portfolio = Portfolio(current_savings_balance=Decimal(0))

    assert portfolio.accounts == []


def test_portfolio_requires_current_savings_balance() -> None:
    with pytest.raises(ValidationError):
        Portfolio.model_validate({"accounts": []})


def test_repository_round_trip_preserves_accounts_and_legacy_balance(
    repo: PlanRepository,
) -> None:
    plan_id, plan = repo.get_or_create_default()
    accounts = [
        Account(
            account_type="traditional_401k",
            owner="person1",
            balance=Decimal("200_000"),
            basis=Decimal(0),
        ),
        Account(
            label="Roth savings",
            account_type="roth_ira",
            owner="person2",
            balance=Decimal("50_000"),
            basis=Decimal("60_000"),
        ),
        Account(
            account_type="taxable",
            owner="joint",
            balance=Decimal("30_000"),
            basis=Decimal("10_000"),
        ),
    ]
    updated = plan.model_copy(
        update={
            "portfolio": Portfolio(
                current_savings_balance=Decimal("400_000"), accounts=accounts
            )
        }
    )
    repo.save(plan_id, updated)

    loaded = repo.get_by_id(plan_id)

    assert loaded is not None
    assert loaded.portfolio.current_savings_balance == Decimal("400_000")
    assert loaded.portfolio.accounts == accounts
    assert [account.treatment for account in loaded.portfolio.accounts] == [
        "traditional",
        "roth",
        "taxable",
    ]
    conn = sqlite3.connect(repo.db_path)
    try:
        stored = conn.execute(
            "SELECT data FROM plans WHERE id = ?", (plan_id,)
        ).fetchone()[0]
    finally:
        conn.close()
    stored_plan = json.loads(stored)
    assert all(
        "treatment" not in account for account in stored_plan["portfolio"]["accounts"]
    )


def test_stored_legacy_plan_without_accounts_loads_with_synthesized_taxable(
    repo: PlanRepository,
) -> None:
    payload = default_plan().model_dump(mode="json")
    del payload["portfolio"]["accounts"]
    conn = sqlite3.connect(repo.db_path)
    try:
        cur = conn.execute(
            "INSERT INTO plans (name, data) VALUES (?, ?)",
            ("Legacy", json.dumps(payload)),
        )
        conn.commit()
        plan_id = cur.lastrowid
    finally:
        conn.close()
    assert plan_id is not None

    loaded = repo.load_plan(plan_id)

    assert isinstance(loaded, Plan)
    assert loaded.portfolio.accounts == [
        Account(
            account_type="taxable",
            owner="joint",
            balance=DEFAULT_SAVINGS_BALANCE,
            basis=Decimal(0),
        )
    ]
    assert loaded.portfolio.current_savings_balance == DEFAULT_SAVINGS_BALANCE


@pytest.mark.parametrize(
    ("field", "value"),
    [("account_type", "severance"), ("owner", "child")],
)
def test_unknown_account_type_and_owner_rejected(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        make_account(**{field: value})
