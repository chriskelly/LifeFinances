from __future__ import annotations

from decimal import Decimal

from core.accounts import (
    Account,
    ensure_taxable_account,
    normalize_portfolio_accounts,
    synthesize_legacy_balance,
)
from core.defaults import default_plan
from core.models import Plan, Portfolio


def make_account(
    *,
    account_type: str = "traditional_401k",
    owner: str = "person1",
    balance: str = "0",
    basis: str = "0",
) -> Account:
    return Account.model_validate(
        {
            "account_type": account_type,
            "owner": owner,
            "balance": Decimal(balance),
            "basis": Decimal(basis),
        }
    )


def make_plan(
    *,
    accounts: list[Account] | None = None,
    legacy_balance: str = "100_000",
) -> Plan:
    base = default_plan()
    portfolio = Portfolio(
        current_savings_balance=Decimal(legacy_balance),
        accounts=[] if accounts is None else accounts,
    )
    return base.model_copy(update={"portfolio": portfolio})


def test_legacy_balance_synthesizes_joint_taxable_with_zero_basis() -> None:
    plan = make_plan(accounts=[], legacy_balance="100_000")

    normalized = synthesize_legacy_balance(plan)

    assert normalized.portfolio.accounts == [
        make_account(
            account_type="taxable",
            owner="joint",
            balance="100_000",
            basis="0",
        )
    ]
    assert normalized.portfolio.accounts[0].label is None
    assert normalized.portfolio.current_savings_balance == Decimal("100_000")


def test_legacy_synthesis_preserves_zero_balance_accounts() -> None:
    existing = make_account(account_type="traditional_401k", owner="person1")
    plan = make_plan(accounts=[existing], legacy_balance="100_000")

    normalized = synthesize_legacy_balance(plan)

    assert normalized.portfolio.accounts[0] == existing
    assert normalized.portfolio.accounts[1] == make_account(
        account_type="taxable",
        owner="joint",
        balance="100_000",
        basis="0",
    )


def test_legacy_synthesis_ignores_legacy_when_any_account_is_positive() -> None:
    existing = make_account(
        account_type="traditional_401k",
        owner="person1",
        balance="50_000",
    )
    plan = make_plan(accounts=[existing], legacy_balance="100_000")

    normalized = synthesize_legacy_balance(plan)

    assert normalized is plan
    assert normalized.portfolio.accounts == [existing]


def test_legacy_synthesis_noop_returns_same_plan_when_no_positive_account_and_zero_legacy() -> (
    None
):
    existing = make_account(account_type="traditional_401k", owner="person1")
    plan = make_plan(accounts=[existing], legacy_balance="0")

    normalized = synthesize_legacy_balance(plan)

    assert normalized is plan
    assert normalized.portfolio.accounts == [existing]


def test_legacy_synthesis_is_idempotent() -> None:
    plan = make_plan(accounts=[], legacy_balance="100_000")

    first = synthesize_legacy_balance(plan)
    second = synthesize_legacy_balance(first)

    assert second is first
    assert second.portfolio.accounts == first.portfolio.accounts


def test_legacy_synthesis_reuses_existing_zero_balance_joint_taxable() -> None:
    existing = make_account(
        account_type="taxable",
        owner="joint",
        balance="0",
        basis="0",
    )
    existing.label = "Brokerage"
    plan = make_plan(accounts=[existing], legacy_balance="100_000")

    normalized = synthesize_legacy_balance(plan)

    expected = make_account(
        account_type="taxable",
        owner="joint",
        balance="100_000",
        basis="0",
    )
    expected.label = "Brokerage"
    assert normalized.portfolio.accounts == [expected]


def test_legacy_synthesis_appends_when_zero_joint_taxable_has_basis() -> None:
    existing = make_account(
        account_type="taxable",
        owner="joint",
        balance="0",
        basis="10_000",
    )
    plan = make_plan(accounts=[existing], legacy_balance="100_000")

    normalized = synthesize_legacy_balance(plan)

    assert normalized.portfolio.accounts == [
        existing,
        make_account(
            account_type="taxable",
            owner="joint",
            balance="100_000",
            basis="0",
        ),
    ]


def test_legacy_synthesis_appends_joint_taxable_when_zero_taxable_is_person_owned() -> (
    None
):
    existing = make_account(
        account_type="taxable",
        owner="person1",
        balance="0",
        basis="0",
    )
    plan = make_plan(accounts=[existing], legacy_balance="100_000")

    normalized = synthesize_legacy_balance(plan)

    assert normalized.portfolio.accounts == [
        existing,
        make_account(
            account_type="taxable",
            owner="joint",
            balance="100_000",
            basis="0",
        ),
    ]


def test_synthesis_does_not_mutate_input_and_does_not_share_account_objects() -> None:
    existing = make_account(account_type="traditional_401k", owner="person1")
    plan = make_plan(accounts=[existing], legacy_balance="100_000")
    before = plan.model_dump()

    normalized = synthesize_legacy_balance(plan)

    assert plan.model_dump() == before
    assert normalized.portfolio.accounts[0] is not existing

    normalized.portfolio.accounts[0].balance = Decimal("1")
    assert plan.portfolio.accounts[0].balance == Decimal("0")


def test_ensure_taxable_account_appends_zero_balance_joint_taxable_when_missing() -> (
    None
):
    traditional = make_account(
        account_type="traditional_401k",
        owner="person1",
        balance="50_000",
    )
    roth = make_account(
        account_type="roth_ira",
        owner="person2",
        balance="25_000",
        basis="30_000",
    )
    plan = make_plan(accounts=[traditional, roth], legacy_balance="100_000")

    normalized = ensure_taxable_account(plan)

    assert normalized.portfolio.accounts == [
        traditional,
        roth,
        make_account(account_type="taxable", owner="joint"),
    ]


def test_ensure_taxable_account_noop_when_taxable_exists() -> None:
    taxable = make_account(
        account_type="taxable",
        owner="person1",
        balance="0",
        basis="0",
    )
    plan = make_plan(accounts=[taxable], legacy_balance="0")

    normalized = ensure_taxable_account(plan)

    assert normalized is plan
    assert normalized.portfolio.accounts == [taxable]


def test_ensure_taxable_account_is_idempotent() -> None:
    plan = make_plan(
        accounts=[
            make_account(
                account_type="traditional_401k",
                owner="person1",
                balance="50_000",
            )
        ],
        legacy_balance="0",
    )

    first = ensure_taxable_account(plan)
    second = ensure_taxable_account(first)

    assert second is first
    assert len(second.portfolio.accounts) == 2


def test_normalize_applies_legacy_before_guaranteed_taxable() -> None:
    zero_traditional = make_account(account_type="traditional_401k", owner="person1")
    case_zero_traditional = make_plan(
        accounts=[zero_traditional], legacy_balance="100_000"
    )
    positive_traditional = make_account(
        account_type="traditional_401k",
        owner="person1",
        balance="50_000",
    )
    case_positive_traditional = make_plan(
        accounts=[positive_traditional], legacy_balance="100_000"
    )
    case_no_accounts = make_plan(accounts=[], legacy_balance="0")

    normalized_zero = normalize_portfolio_accounts(case_zero_traditional)
    normalized_positive = normalize_portfolio_accounts(case_positive_traditional)
    normalized_empty = normalize_portfolio_accounts(case_no_accounts)

    assert [
        (account.account_type, account.owner, account.balance, account.basis)
        for account in normalized_zero.portfolio.accounts
    ] == [
        ("traditional_401k", "person1", Decimal("0"), Decimal("0")),
        ("taxable", "joint", Decimal("100_000"), Decimal("0")),
    ]
    assert [
        (account.account_type, account.balance)
        for account in normalized_positive.portfolio.accounts
    ] == [
        ("traditional_401k", Decimal("50_000")),
        ("taxable", Decimal("0")),
    ]
    assert [
        (account.account_type, account.balance)
        for account in normalized_empty.portfolio.accounts
    ] == [("taxable", Decimal("0"))]


def test_normalization_noop_returns_input_plan() -> None:
    taxable = make_account(
        account_type="taxable",
        owner="joint",
        balance="50_000",
        basis="50_000",
    )
    plan = make_plan(accounts=[taxable], legacy_balance="100_000")

    assert normalize_portfolio_accounts(plan) is plan
