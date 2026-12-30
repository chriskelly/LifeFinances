from __future__ import annotations

from decimal import Decimal

from core.accounts import Account
from core.contributions import Contribution


def accounts_for_contributions(contributions: list[Contribution]) -> list[Account]:
    accounts: list[Account] = []
    seen: set[tuple[str, str]] = set()
    for contribution in contributions:
        key = (contribution.owner, contribution.destination_type)
        if key in seen:
            continue
        seen.add(key)
        accounts.append(
            Account(
                account_type=contribution.destination_type,
                owner=contribution.owner,
                balance=Decimal(0),
                basis=Decimal(0),
            )
        )
    return accounts
