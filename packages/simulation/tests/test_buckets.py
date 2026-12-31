from __future__ import annotations

import pytest
from core.accounts import AccountType, Owner
from simulation.buckets import (
    Bucket,
    ProcessedAccount,
    apply_growth,
    apply_income_and_spending,
    deposit_surplus,
    initial_buckets,
    route_contribution,
    sum_balances,
    withdraw_from_buckets,
)


def make_bucket(
    *,
    index: int = 0,
    account_type: AccountType = "taxable",
    owner: Owner = "joint",
    balance: float = 100.0,
    basis: float = 0.0,
) -> Bucket:
    return Bucket(
        index=index,
        account_type=account_type,
        owner=owner,
        balance=balance,
        basis=basis,
    )


def test_route_contribution_uses_only_matching_destination_type_and_owner() -> None:
    buckets = [
        make_bucket(index=0, account_type="taxable", owner="joint", balance=0.0),
        make_bucket(
            index=1,
            account_type="traditional_401k",
            owner="person1",
            balance=0.0,
        ),
        make_bucket(
            index=2,
            account_type="traditional_401k",
            owner="person2",
            balance=0.0,
        ),
        make_bucket(
            index=3,
            account_type="roth_ira",
            owner="person1",
            balance=0.0,
        ),
    ]

    route_contribution(
        buckets,
        destination_type="taxable",
        owner="joint",
        amount=100.0,
    )
    route_contribution(
        buckets,
        destination_type="traditional_401k",
        owner="person1",
        amount=50.0,
    )
    route_contribution(
        buckets,
        destination_type="roth_ira",
        owner="person1",
        amount=25.0,
    )

    assert [bucket.balance for bucket in buckets] == [100.0, 50.0, 0.0, 25.0]
    assert [bucket.basis for bucket in buckets] == [100.0, 0.0, 0.0, 25.0]


def test_route_contribution_splits_equally_across_zero_balance_matching_accounts() -> (
    None
):
    buckets = [
        make_bucket(
            index=0,
            account_type="traditional_401k",
            owner="person1",
            balance=0.0,
        ),
        make_bucket(
            index=1,
            account_type="traditional_401k",
            owner="person1",
            balance=0.0,
        ),
    ]

    route_contribution(
        buckets,
        destination_type="traditional_401k",
        owner="person1",
        amount=100.0,
    )

    assert [bucket.balance for bucket in buckets] == pytest.approx([50.0, 50.0])
    assert [bucket.basis for bucket in buckets] == [0.0, 0.0]


def test_route_contribution_allocates_pro_rata_across_positive_matching_accounts() -> (
    None
):
    buckets = [
        make_bucket(
            index=0,
            account_type="roth_ira",
            owner="person1",
            balance=300.0,
            basis=100.0,
        ),
        make_bucket(
            index=1,
            account_type="roth_ira",
            owner="person1",
            balance=100.0,
            basis=50.0,
        ),
    ]

    route_contribution(
        buckets,
        destination_type="roth_ira",
        owner="person1",
        amount=40.0,
    )

    assert [bucket.balance for bucket in buckets] == pytest.approx([330.0, 110.0])
    assert [bucket.basis for bucket in buckets] == pytest.approx([130.0, 60.0])


def test_route_contribution_raises_when_no_matching_account() -> None:
    buckets = [
        make_bucket(
            account_type="traditional_401k",
            owner="person1",
            balance=100.0,
        )
    ]

    with pytest.raises(ValueError, match="no traditional_ira account owned by person1"):
        route_contribution(
            buckets,
            destination_type="traditional_ira",
            owner="person1",
            amount=10.0,
        )


def test_route_contribution_zero_amount_checks_destination_and_is_noop_when_valid() -> (
    None
):
    matching = [make_bucket(account_type="taxable", owner="joint", balance=10.0)]
    route_contribution(
        matching,
        destination_type="taxable",
        owner="joint",
        amount=0.0,
    )
    assert [bucket.balance for bucket in matching] == [10.0]

    with pytest.raises(ValueError, match="no roth_ira account owned by person1"):
        route_contribution(
            matching,
            destination_type="roth_ira",
            owner="person1",
            amount=0.0,
        )


def test_bucket_amount_helpers_reject_negative_amounts() -> None:
    buckets = [make_bucket()]

    with pytest.raises(ValueError, match="non-negative"):
        route_contribution(
            buckets,
            destination_type="taxable",
            owner="joint",
            amount=-1.0,
        )
    with pytest.raises(ValueError, match="non-negative"):
        withdraw_from_buckets(buckets, amount=-1.0)
    with pytest.raises(ValueError, match="non-negative"):
        deposit_surplus(buckets, amount=-1.0)


def test_taxable_withdrawal_realizes_gain_pro_rata_and_reduces_basis() -> None:
    buckets = [make_bucket(balance=1_000.0, basis=400.0)]

    withdraw_from_buckets(buckets, amount=100.0)

    assert buckets[0].balance == pytest.approx(900.0)
    assert buckets[0].basis == pytest.approx(360.0)


def test_taxable_full_withdrawal_above_water_ends_with_zero_basis() -> None:
    above_water = [make_bucket(balance=1_000.0, basis=400.0)]
    withdraw_from_buckets(above_water, amount=1_000.0)
    assert above_water[0].balance == 0.0
    assert above_water[0].basis == 0.0

    floating_edge = [make_bucket(balance=5486.997551362854, basis=77.04677441694339)]
    withdraw_from_buckets(floating_edge, amount=5486.997551362854)
    assert floating_edge[0].balance == pytest.approx(0.0)
    assert floating_edge[0].basis == 0.0


def test_underwater_taxable_withdrawal_reduces_basis_then_clears_on_empty() -> None:
    buckets = [make_bucket(balance=100.0, basis=150.0)]

    withdraw_from_buckets(buckets, amount=50.0)
    assert buckets[0].balance == pytest.approx(50.0)
    assert buckets[0].basis == pytest.approx(100.0)

    withdraw_from_buckets(buckets, amount=50.0)
    assert buckets[0].balance == pytest.approx(0.0)
    assert buckets[0].basis == 0.0


def test_roth_withdrawal_consumes_contribution_basis_first() -> None:
    buckets = [
        make_bucket(
            account_type="roth_ira", owner="person1", balance=1_000.0, basis=300.0
        )
    ]

    withdraw_from_buckets(buckets, amount=200.0)
    assert buckets[0].balance == pytest.approx(800.0)
    assert buckets[0].basis == pytest.approx(100.0)

    withdraw_from_buckets(buckets, amount=200.0)
    assert buckets[0].balance == pytest.approx(600.0)
    assert buckets[0].basis == 0.0

    withdraw_from_buckets(buckets, amount=100.0)
    assert buckets[0].balance == pytest.approx(500.0)
    assert buckets[0].basis == 0.0


def test_full_roth_withdrawal_clears_excess_basis() -> None:
    buckets = [
        make_bucket(account_type="roth_ira", owner="person1", balance=50.0, basis=100.0)
    ]

    withdraw_from_buckets(buckets, amount=50.0)

    assert buckets[0].balance == 0.0
    assert buckets[0].basis == 0.0


def test_traditional_withdrawal_keeps_zero_basis() -> None:
    buckets = [
        make_bucket(
            account_type="traditional_401k",
            owner="person1",
            balance=500.0,
        )
    ]

    withdraw_from_buckets(buckets, amount=200.0)

    assert buckets[0].balance == pytest.approx(300.0)
    assert buckets[0].basis == 0.0


def test_withdraw_from_buckets_allocates_pro_rata_across_accounts() -> None:
    buckets = [
        make_bucket(index=0, balance=600.0, basis=300.0),
        make_bucket(
            index=1,
            account_type="traditional_401k",
            owner="person1",
            balance=400.0,
        ),
    ]

    withdraw_from_buckets(buckets, amount=100.0)

    assert [bucket.balance for bucket in buckets] == pytest.approx([540.0, 360.0])
    assert [bucket.basis for bucket in buckets] == pytest.approx([270.0, 0.0])


def test_withdraw_from_buckets_clamps_at_total_balance() -> None:
    buckets = [make_bucket(balance=600.0, basis=300.0), make_bucket(balance=400.0)]

    withdraw_from_buckets(buckets, amount=10_000.0)

    assert [bucket.balance for bucket in buckets] == [0.0, 0.0]
    assert buckets[0].basis == 0.0
    assert buckets[1].basis == 0.0


def test_withdraw_from_buckets_zero_amount_is_noop_and_empty_is_safe() -> None:
    buckets = [make_bucket(balance=100.0, basis=50.0)]
    withdraw_from_buckets(buckets, amount=0.0)
    withdraw_from_buckets([], amount=10.0)

    assert buckets[0].balance == 100.0
    assert buckets[0].basis == 50.0


def test_withdraw_from_buckets_all_zero_balances_is_noop() -> None:
    buckets = [
        make_bucket(index=0, balance=0.0, basis=0.0),
        make_bucket(index=1, balance=0.0, basis=0.0),
    ]

    withdraw_from_buckets(buckets, amount=100.0)

    assert [bucket.balance for bucket in buckets] == [0.0, 0.0]
    assert [bucket.basis for bucket in buckets] == [0.0, 0.0]


def test_withdraw_from_buckets_skips_zero_balance_bucket_in_mixed_set() -> None:
    buckets = [
        make_bucket(index=0, balance=0.0, basis=0.0),
        make_bucket(
            index=1,
            account_type="traditional_401k",
            owner="person1",
            balance=100.0,
        ),
    ]

    withdraw_from_buckets(buckets, amount=50.0)

    assert [bucket.balance for bucket in buckets] == [0.0, 50.0]
    assert [bucket.basis for bucket in buckets] == [0.0, 0.0]


def test_deposit_surplus_adds_to_taxable_balance_and_basis_pro_rata() -> None:
    buckets = [
        make_bucket(index=0, balance=600.0, basis=100.0),
        make_bucket(index=1, owner="person1", balance=400.0, basis=50.0),
        make_bucket(
            index=2,
            account_type="traditional_401k",
            owner="person1",
            balance=500.0,
        ),
    ]

    deposit_surplus(buckets, amount=100.0)

    assert [bucket.balance for bucket in buckets] == pytest.approx(
        [660.0, 440.0, 500.0]
    )
    assert [bucket.basis for bucket in buckets] == pytest.approx([160.0, 90.0, 0.0])


def test_route_contribution_equal_split_preserves_amount_sum() -> None:
    buckets = [
        make_bucket(
            index=0, account_type="traditional_401k", owner="person1", balance=0.0
        ),
        make_bucket(
            index=1, account_type="traditional_401k", owner="person1", balance=0.0
        ),
        make_bucket(
            index=2, account_type="traditional_401k", owner="person1", balance=0.0
        ),
    ]

    route_contribution(
        buckets,
        destination_type="traditional_401k",
        owner="person1",
        amount=90.0,
    )

    assert [bucket.balance for bucket in buckets] == pytest.approx([30.0, 30.0, 30.0])
    assert sum_balances(buckets) == pytest.approx(90.0)


def test_deposit_surplus_splits_equally_across_zero_balance_taxable_accounts() -> None:
    buckets = [
        make_bucket(index=0, owner="joint", balance=0.0),
        make_bucket(index=1, owner="person1", balance=0.0),
    ]

    deposit_surplus(buckets, amount=100.0)

    assert [bucket.balance for bucket in buckets] == pytest.approx([50.0, 50.0])
    assert [bucket.basis for bucket in buckets] == pytest.approx([50.0, 50.0])


def test_deposit_surplus_zero_amount_is_noop_and_raises_without_taxable_account() -> (
    None
):
    traditional = [
        make_bucket(account_type="traditional_401k", owner="person1", balance=100.0)
    ]
    deposit_surplus(traditional, amount=0.0)
    assert traditional[0].balance == 100.0

    with pytest.raises(ValueError, match="no taxable account for surplus"):
        deposit_surplus(traditional, amount=10.0)


def test_apply_growth_scales_balances_only() -> None:
    buckets = [
        make_bucket(index=0, balance=100.0, basis=40.0),
        make_bucket(index=1, balance=200.0, basis=50.0),
    ]

    apply_growth(buckets, factor=1.1)

    assert [bucket.balance for bucket in buckets] == pytest.approx([110.0, 220.0])
    assert [bucket.basis for bucket in buckets] == [40.0, 50.0]

    apply_growth(buckets, factor=0.0)
    assert [bucket.balance for bucket in buckets] == [0.0, 0.0]
    assert [bucket.basis for bucket in buckets] == [40.0, 50.0]

    with pytest.raises(ValueError, match="non-negative"):
        apply_growth(buckets, factor=-0.1)


def test_apply_income_and_spending_rejects_negative_target_without_mutating() -> None:
    buckets = [make_bucket(balance=100.0, basis=100.0)]

    with pytest.raises(ValueError, match="non-negative"):
        apply_income_and_spending(
            buckets,
            income=10.0,
            targets=[5.0, -1.0],
        )

    assert buckets[0].balance == 100.0
    assert buckets[0].basis == 100.0


def test_initial_buckets_preserves_indices_and_fields() -> None:
    accounts = (
        ProcessedAccount(
            index=0,
            account_type="traditional_401k",
            owner="person1",
            balance=1_000.0,
            basis=0.0,
        ),
        ProcessedAccount(
            index=1,
            account_type="taxable",
            owner="joint",
            balance=500.0,
            basis=200.0,
        ),
    )

    buckets = initial_buckets(accounts)

    assert buckets == [
        Bucket(
            index=0,
            account_type="traditional_401k",
            owner="person1",
            balance=1_000.0,
            basis=0.0,
        ),
        Bucket(
            index=1,
            account_type="taxable",
            owner="joint",
            balance=500.0,
            basis=200.0,
        ),
    ]
    assert buckets[0] is not accounts[0]


def test_processed_account_and_bucket_treatments() -> None:
    account = ProcessedAccount(
        index=0,
        account_type="roth_ira",
        owner="person1",
        balance=10.0,
        basis=5.0,
    )
    bucket = make_bucket(account_type="traditional_401k", owner="person1")

    assert account.treatment == "roth"
    assert bucket.treatment == "traditional"


def test_sum_balances() -> None:
    buckets = [make_bucket(balance=12.5), make_bucket(balance=7.5)]

    assert sum_balances(buckets) == pytest.approx(20.0)
    assert sum_balances([]) == 0.0
