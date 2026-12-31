from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from core.accounts import (
    ACCOUNT_TREATMENTS,
    AccountTreatment,
    AccountType,
    Owner,
)


@dataclass(frozen=True)
class ProcessedAccount:
    index: int
    account_type: AccountType
    owner: Owner
    balance: float
    basis: float

    @property
    def treatment(self) -> AccountTreatment:
        return ACCOUNT_TREATMENTS[self.account_type]


@dataclass
class Bucket:
    index: int
    account_type: AccountType
    owner: Owner
    balance: float
    basis: float

    @property
    def treatment(self) -> AccountTreatment:
        return ACCOUNT_TREATMENTS[self.account_type]


def _validate_non_negative(value: float, *, name: str) -> None:
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{name} must be non-negative and finite")


def _allocate_pro_rata(*, amount: float, weights: Sequence[float]) -> list[float]:
    clamped_weights = [max(0.0, weight) for weight in weights]
    total_weight = sum(clamped_weights)
    if total_weight > 0.0:
        shares = [weight / total_weight for weight in clamped_weights]
    else:
        equal_share = 1.0 / len(clamped_weights)
        shares = [equal_share] * len(clamped_weights)
    allocations: list[float] = []
    remaining = amount
    last_index = len(shares) - 1
    for index, share in enumerate(shares):
        if index == last_index:
            allocations.append(max(0.0, remaining))
        else:
            portion = amount * share
            allocations.append(portion)
            remaining -= portion
    return allocations


def initial_buckets(accounts: tuple[ProcessedAccount, ...]) -> list[Bucket]:
    return [
        Bucket(
            index=account.index,
            account_type=account.account_type,
            owner=account.owner,
            balance=account.balance,
            basis=account.basis,
        )
        for account in accounts
    ]


def sum_balances(buckets: Sequence[Bucket]) -> float:
    return sum(bucket.balance for bucket in buckets)


def route_contribution(
    buckets: list[Bucket],
    *,
    destination_type: AccountType,
    owner: Owner,
    amount: float,
) -> None:
    _validate_non_negative(amount, name="amount")
    matching = [
        bucket
        for bucket in buckets
        if bucket.account_type == destination_type and bucket.owner == owner
    ]
    if not matching:
        raise ValueError(f"no {destination_type} account owned by {owner}")
    if amount == 0.0:
        return
    allocations = _allocate_pro_rata(
        amount=amount,
        weights=[bucket.balance for bucket in matching],
    )
    for bucket, allocation in zip(matching, allocations, strict=True):
        bucket.balance += allocation
        if bucket.treatment in ("taxable", "roth"):
            bucket.basis += allocation


def withdraw_from_buckets(buckets: list[Bucket], *, amount: float) -> None:
    _validate_non_negative(amount, name="amount")
    if amount == 0.0 or not buckets:
        return
    total = sum_balances(buckets)
    if total <= 0.0:
        return
    if amount >= total:
        withdrawals = [bucket.balance for bucket in buckets]
    else:
        withdrawals = _allocate_pro_rata(
            amount=amount,
            weights=[bucket.balance for bucket in buckets],
        )
    for bucket, requested in zip(buckets, withdrawals, strict=True):
        balance_before = bucket.balance
        if balance_before <= 0.0:
            continue
        withdrawal = min(requested, balance_before)
        if bucket.treatment == "taxable":
            gain = withdrawal * max(
                0.0, (balance_before - bucket.basis) / balance_before
            )
            bucket.basis = max(0.0, bucket.basis - (withdrawal - gain))
        elif bucket.treatment == "roth":
            bucket.basis = max(0.0, bucket.basis - withdrawal)
        new_balance = max(0.0, balance_before - withdrawal)
        if new_balance == 0.0:
            bucket.basis = 0.0
        bucket.balance = new_balance


def apply_income_and_spending(
    buckets: list[Bucket],
    *,
    income: float,
    targets: Sequence[float],
) -> None:
    for target in targets:
        _validate_non_negative(target, name="target")
    cash = float(income)
    if cash < 0.0:
        withdraw_from_buckets(buckets, amount=-cash)
        cash = 0.0
    for target in targets:
        available = sum_balances(buckets) + cash
        drawn = min(available, target)
        from_cash = min(cash, drawn)
        cash -= from_cash
        from_buckets = drawn - from_cash
        if from_buckets > 0.0:
            withdraw_from_buckets(buckets, amount=from_buckets)
    if cash > 0.0:
        deposit_surplus(buckets, amount=cash)


def deposit_surplus(buckets: list[Bucket], *, amount: float) -> None:
    _validate_non_negative(amount, name="amount")
    if amount == 0.0:
        return
    taxable = [bucket for bucket in buckets if bucket.treatment == "taxable"]
    if not taxable:
        raise ValueError("no taxable account for surplus")
    allocations = _allocate_pro_rata(
        amount=amount,
        weights=[bucket.balance for bucket in taxable],
    )
    for bucket, allocation in zip(taxable, allocations, strict=True):
        bucket.balance += allocation
        bucket.basis += allocation


def apply_growth(buckets: list[Bucket], *, factor: float) -> None:
    _validate_non_negative(factor, name="factor")
    for bucket in buckets:
        bucket.balance *= factor
