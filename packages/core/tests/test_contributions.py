from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from decimal import Decimal

import pytest
from core.accounts import Account, AccountType, Owner
from core.contributions import Contribution, migrate_legacy_deferrals
from core.job import Job
from core.models import Household, PersonHousehold, Plan, Portfolio
from core.repository import PlanRepository
from core.streams import CalendarMonthBoundary
from pydantic import ValidationError

START = CalendarMonthBoundary(year=2026, month=1)
EMPLOYER_TYPES: tuple[AccountType, ...] = (
    "traditional_401k",
    "traditional_403b",
    "traditional_457b",
    "roth_401k",
    "roth_403b",
    "roth_457b",
)


def make_contribution(**overrides: object) -> Contribution:
    data: dict[str, object] = {
        "annual_amount": Decimal("10_000"),
        "destination_type": "traditional_ira",
        "owner": "person1",
        "funding": "savings",
    }
    data.update(overrides)
    return Contribution.model_validate(data)


def make_account(
    *,
    account_type: AccountType = "traditional_401k",
    owner: Owner = "person1",
    balance: Decimal = Decimal(0),
    basis: Decimal = Decimal(0),
) -> Account:
    return Account(
        account_type=account_type,
        owner=owner,
        balance=balance,
        basis=basis,
    )


def make_job(
    *,
    label: str | None = None,
    annual_income: Decimal = Decimal("100_000"),
    annual_tax_deferred: Decimal = Decimal(0),
) -> Job:
    return Job(
        label=label,
        annual_income=annual_income,
        annual_tax_deferred=annual_tax_deferred,
        start=START,
    )


def make_plan(
    *,
    person1_jobs: Sequence[Job] = (),
    person2_jobs: Sequence[Job] | None = None,
    accounts: Sequence[Account] = (),
    contributions: Sequence[Contribution] = (),
    person2_present: bool = True,
) -> Plan:
    person2 = None
    if person2_present:
        person2 = PersonHousehold(
            birth_month=1,
            birth_year=1982,
            jobs=list(person2_jobs or []),
        )
    return Plan(
        name="Test plan",
        household=Household(
            person1=PersonHousehold(
                birth_month=1, birth_year=1980, jobs=list(person1_jobs)
            ),
            person2=person2,
        ),
        portfolio=Portfolio(
            current_savings_balance=Decimal("100_000"),
            accounts=list(accounts),
            contributions=list(contributions),
        ),
    )


def test_contribution_defaults_to_savings_funding() -> None:
    contribution = Contribution(
        annual_amount=Decimal("5_000"),
        destination_type="roth_ira",
        owner="person1",
    )

    assert contribution.label is None
    assert contribution.funding == "savings"


def test_payroll_contribution_requires_a_person_owner() -> None:
    with pytest.raises(
        ValidationError, match="payroll contributions require a person owner"
    ):
        make_contribution(
            funding="payroll", destination_type="traditional_401k", owner="joint"
        )


def test_payroll_owner_rule_is_checked_before_destination() -> None:
    with pytest.raises(
        ValidationError, match="payroll contributions require a person owner"
    ):
        make_contribution(
            funding="payroll", destination_type="traditional_ira", owner="joint"
        )


@pytest.mark.parametrize("destination", ["traditional_ira", "roth_ira", "taxable"])
def test_payroll_contribution_rejects_ira_and_taxable_destinations(
    destination: str,
) -> None:
    with pytest.raises(ValidationError, match="employer account type"):
        make_contribution(funding="payroll", destination_type=destination)


@pytest.mark.parametrize("destination", EMPLOYER_TYPES)
def test_savings_contribution_rejects_employer_destinations(destination: str) -> None:
    with pytest.raises(ValidationError, match="traditional_ira, roth_ira, or taxable"):
        make_contribution(destination_type=destination)


def test_savings_destination_rule_is_checked_before_retirement_owner() -> None:
    with pytest.raises(ValidationError, match="traditional_ira, roth_ira, or taxable"):
        make_contribution(destination_type="traditional_401k", owner="joint")


@pytest.mark.parametrize("destination", ["traditional_ira", "roth_ira"])
def test_savings_retirement_contribution_requires_a_person_owner(
    destination: str,
) -> None:
    with pytest.raises(
        ValidationError,
        match="traditional and Roth contributions require a person owner",
    ):
        make_contribution(destination_type=destination, owner="joint")


@pytest.mark.parametrize("field", ["annual_amount", "destination_type", "owner"])
def test_contribution_fields_are_required(field: str) -> None:
    data = make_contribution().model_dump()
    del data[field]

    with pytest.raises(ValidationError):
        Contribution.model_validate(data)


def test_negative_annual_amount_rejected() -> None:
    with pytest.raises(ValidationError):
        make_contribution(annual_amount=Decimal("-1"))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("destination_type", "severance"),
        ("owner", "child"),
        ("funding", "bonus"),
    ],
)
def test_unknown_contribution_values_rejected(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        make_contribution(**{field: value})


@pytest.mark.parametrize("destination", EMPLOYER_TYPES)
def test_payroll_contribution_accepts_all_employer_types(destination: str) -> None:
    contribution = make_contribution(
        funding="payroll", destination_type=destination, owner="person1"
    )

    assert contribution.destination_type == destination


@pytest.mark.parametrize(
    ("destination", "owner"),
    [
        ("traditional_ira", "person1"),
        ("roth_ira", "person2"),
        ("taxable", "person1"),
        ("taxable", "joint"),
    ],
)
def test_savings_contribution_accepts_ira_and_taxable_destinations(
    destination: str, owner: str
) -> None:
    contribution = make_contribution(destination_type=destination, owner=owner)

    assert contribution.destination_type == destination
    assert contribution.owner == owner


def test_contribution_json_round_trip() -> None:
    contribution = make_contribution(
        label="401(k)",
        funding="payroll",
        destination_type="roth_401k",
        owner="person2",
        annual_amount=Decimal("12_345.67"),
    )

    assert (
        Contribution.model_validate_json(contribution.model_dump_json()) == contribution
    )


def test_portfolio_contributions_default_to_empty() -> None:
    portfolio = Portfolio(current_savings_balance=Decimal(0))

    assert portfolio.contributions == []


def test_contribution_destination_must_exist_for_the_owner() -> None:
    with pytest.raises(
        ValidationError, match="no traditional_401k account owned by person1"
    ):
        make_plan(
            accounts=[make_account(account_type="traditional_401k", owner="person2")],
            contributions=[
                make_contribution(
                    funding="payroll",
                    destination_type="traditional_401k",
                    owner="person1",
                )
            ],
        )


def test_zero_amount_row_still_requires_its_destination() -> None:
    with pytest.raises(
        ValidationError, match="no traditional_ira account owned by person1"
    ):
        make_plan(
            contributions=[
                make_contribution(
                    annual_amount=Decimal(0), destination_type="traditional_ira"
                )
            ]
        )


def test_contribution_destination_rejected_when_accounts_are_empty() -> None:
    with pytest.raises(
        ValidationError, match="no traditional_ira account owned by person1"
    ):
        make_plan(contributions=[make_contribution(destination_type="traditional_ira")])


def test_contribution_destination_accepts_matching_account() -> None:
    contribution = make_contribution(
        destination_type="traditional_ira", owner="person1"
    )

    plan = make_plan(
        accounts=[make_account(account_type="traditional_ira", owner="person1")],
        contributions=[contribution],
    )

    assert plan.portfolio.contributions == [contribution]


def test_contribution_destination_accepts_multiple_matching_accounts() -> None:
    plan = make_plan(
        accounts=[
            make_account(account_type="traditional_ira", owner="person1"),
            make_account(account_type="traditional_ira", owner="person1"),
        ],
        contributions=[make_contribution(destination_type="traditional_ira")],
    )

    assert len(plan.portfolio.accounts) == 2


def test_contribution_destination_rejects_wrong_account_type() -> None:
    with pytest.raises(
        ValidationError, match="no traditional_ira account owned by person1"
    ):
        make_plan(
            accounts=[make_account(account_type="traditional_401k", owner="person1")],
            contributions=[make_contribution(destination_type="traditional_ira")],
        )


def test_payroll_row_above_job_income_is_accepted() -> None:
    plan = make_plan(
        person1_jobs=[make_job(annual_income=Decimal("50_000"))],
        accounts=[make_account(account_type="traditional_401k", owner="person1")],
        contributions=[
            make_contribution(
                funding="payroll",
                destination_type="traditional_401k",
                annual_amount=Decimal("200_000"),
            )
        ],
    )

    assert plan.portfolio.contributions[0].annual_amount == Decimal("200_000")


def test_payroll_row_for_owner_with_no_jobs_is_accepted() -> None:
    plan = make_plan(
        accounts=[make_account(account_type="traditional_401k", owner="person1")],
        contributions=[
            make_contribution(funding="payroll", destination_type="traditional_401k")
        ],
    )

    assert len(plan.portfolio.contributions) == 1


def test_contribution_owner_is_not_checked_against_household() -> None:
    plan = make_plan(
        person2_present=False,
        accounts=[make_account(account_type="traditional_ira", owner="person2")],
        contributions=[
            make_contribution(destination_type="traditional_ira", owner="person2")
        ],
    )

    assert plan.portfolio.contributions[0].owner == "person2"


def test_repository_round_trip_preserves_contributions_order_and_migrates_legacy_field(
    repo: PlanRepository,
) -> None:
    plan_id, _ = repo.get_or_create_default()
    rows = [
        make_contribution(
            label="401(k)",
            funding="payroll",
            destination_type="traditional_401k",
            annual_amount=Decimal("12_000"),
        ),
        make_contribution(
            label="Roth",
            funding="payroll",
            destination_type="roth_401k",
            annual_amount=Decimal("5_000"),
        ),
    ]
    plan = make_plan(
        person1_jobs=[
            make_job(
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("20_000"),
            )
        ],
        accounts=[
            make_account(account_type="traditional_401k", owner="person1"),
            make_account(account_type="roth_401k", owner="person1"),
        ],
        contributions=rows,
    )
    repo.save(plan_id, plan)

    reloaded = repo.get_by_id(plan_id)

    assert reloaded is not None
    assert [row.label for row in reloaded.portfolio.contributions] == [
        "401(k)",
        "Roth",
        None,
    ]
    assert reloaded.portfolio.contributions[:2] == rows
    migrated = reloaded.portfolio.contributions[2]
    assert migrated.owner == "person1"
    assert migrated.funding == "payroll"
    assert migrated.destination_type == "traditional_401k"
    assert migrated.annual_amount == Decimal("20_000")
    assert reloaded.portfolio.accounts == [
        make_account(account_type="traditional_401k", owner="person1"),
        make_account(account_type="roth_401k", owner="person1"),
        make_account(
            account_type="taxable",
            owner="joint",
            balance=Decimal("100_000"),
        ),
    ]
    assert reloaded.household.person1.jobs[0].annual_tax_deferred == Decimal(0)


def test_repository_save_after_load_persists_migrated_contributions_without_duplicates(
    repo: PlanRepository,
) -> None:
    plan_id, _ = repo.get_or_create_default()
    plan = make_plan(
        person1_jobs=[
            make_job(
                label="Engineer",
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("20_000"),
            )
        ]
    )
    repo.save(plan_id, plan)

    first_load = repo.get_by_id(plan_id)
    assert first_load is not None
    repo.save(plan_id, first_load)
    second_load = repo.get_by_id(plan_id)

    assert second_load is not None
    assert len(first_load.portfolio.contributions) == 1
    assert second_load.portfolio.contributions == first_load.portfolio.contributions
    assert second_load.portfolio.accounts == [
        make_account(account_type="traditional_401k", owner="person1"),
        make_account(
            account_type="taxable",
            owner="joint",
            balance=Decimal("100_000"),
        ),
    ]
    assert second_load.portfolio.accounts == first_load.portfolio.accounts
    assert second_load.household.person1.jobs[0].annual_tax_deferred == Decimal(0)


def test_stored_plan_without_contributions_key_loads_migrated_row_and_leaves_db_unchanged(
    repo: PlanRepository,
) -> None:
    plan = make_plan(
        person1_jobs=[
            make_job(
                label="Engineer",
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("20_000"),
            )
        ]
    )
    payload = plan.model_dump(mode="json")
    del payload["portfolio"]["contributions"]
    raw_json = json.dumps(payload)
    conn = sqlite3.connect(repo.db_path)
    try:
        cur = conn.execute(
            "INSERT INTO plans (name, data) VALUES (?, ?)",
            ("Legacy", raw_json),
        )
        conn.commit()
        plan_id = cur.lastrowid
    finally:
        conn.close()
    assert plan_id is not None

    loaded = repo.load_plan(plan_id)

    assert isinstance(loaded, Plan)
    assert loaded.household.person1.jobs[0].annual_tax_deferred == Decimal(0)
    assert len(loaded.portfolio.contributions) == 1
    migrated = loaded.portfolio.contributions[0]
    assert migrated.label == "Engineer"
    assert migrated.annual_amount == Decimal("20_000")
    assert migrated.destination_type == "traditional_401k"
    assert migrated.funding == "payroll"
    assert loaded.portfolio.accounts == [
        make_account(account_type="traditional_401k", owner="person1"),
        make_account(
            account_type="taxable",
            owner="joint",
            balance=Decimal("100_000"),
        ),
    ]
    conn = sqlite3.connect(repo.db_path)
    try:
        stored = conn.execute(
            "SELECT data FROM plans WHERE id = ?", (plan_id,)
        ).fetchone()[0]
    finally:
        conn.close()
    stored_payload = json.loads(stored)
    assert (
        stored_payload["household"]["person1"]["jobs"][0]["annual_tax_deferred"]
        == "20000"
    )
    assert "contributions" not in stored_payload["portfolio"]


def test_stored_plan_without_contributions_key_and_no_legacy_deferral_loads_synthesized_taxable(
    repo: PlanRepository,
) -> None:
    plan = make_plan(
        person1_jobs=[
            make_job(
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("0"),
            )
        ]
    )
    payload = plan.model_dump(mode="json")
    del payload["portfolio"]["contributions"]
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
    assert loaded.portfolio.contributions == []
    assert loaded.portfolio.accounts == [
        make_account(
            account_type="taxable",
            owner="joint",
            balance=Decimal("100_000"),
        )
    ]
    assert loaded.household.person1.jobs[0].annual_tax_deferred == Decimal(0)


def test_repository_load_appends_guaranteed_taxable_for_positive_retirement_accounts(
    repo: PlanRepository,
) -> None:
    plan_id, _ = repo.get_or_create_default()
    plan = make_plan(
        accounts=[
            make_account(
                account_type="traditional_401k",
                owner="person1",
                balance=Decimal("50_000"),
            )
        ]
    )
    repo.save(plan_id, plan)

    loaded = repo.get_by_id(plan_id)

    assert loaded is not None
    assert loaded.portfolio.accounts == [
        make_account(
            account_type="traditional_401k",
            owner="person1",
            balance=Decimal("50_000"),
        ),
        make_account(account_type="taxable", owner="joint"),
    ]
    assert loaded.portfolio.current_savings_balance == Decimal("100_000")


def test_repository_load_does_not_duplicate_guaranteed_taxable_after_save_reload(
    repo: PlanRepository,
) -> None:
    plan_id, _ = repo.get_or_create_default()
    plan = make_plan(
        accounts=[
            make_account(
                account_type="traditional_401k",
                owner="person1",
                balance=Decimal("50_000"),
            )
        ]
    )
    repo.save(plan_id, plan)

    first_load = repo.get_by_id(plan_id)
    assert first_load is not None
    repo.save(plan_id, first_load)
    second_load = repo.get_by_id(plan_id)

    assert second_load is not None
    assert second_load.portfolio.accounts == first_load.portfolio.accounts
    assert [
        (account.account_type, account.owner, account.balance)
        for account in second_load.portfolio.accounts
    ] == [
        ("traditional_401k", "person1", Decimal("50_000")),
        ("taxable", "joint", Decimal("0")),
    ]


def test_repository_load_restores_legacy_balance_without_duplicating_account(
    repo: PlanRepository,
) -> None:
    plan_id, _ = repo.get_or_create_default()
    plan = make_plan(accounts=[])
    repo.save(plan_id, plan)
    first_load = repo.get_by_id(plan_id)
    assert first_load is not None
    first_load.portfolio.accounts[0].balance = Decimal(0)
    repo.save(plan_id, first_load)

    second_load = repo.get_by_id(plan_id)
    assert second_load is not None
    second_load.portfolio.accounts[0].balance = Decimal(0)
    repo.save(plan_id, second_load)
    third_load = repo.get_by_id(plan_id)

    assert third_load is not None
    assert [
        (account.account_type, account.owner, account.balance)
        for account in third_load.portfolio.accounts
    ] == [("taxable", "joint", Decimal("100_000"))]


def test_migration_validation_failure_returns_unloadable_without_touching_db(
    repo: PlanRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = make_plan(
        person1_jobs=[
            make_job(
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("20_000"),
            )
        ]
    )
    plan_id, _ = repo.get_or_create_default()
    repo.save(plan_id, plan)

    def _broken_migration(plan: Plan) -> Plan:
        return Plan.model_validate({"name": "invalid"})

    monkeypatch.setattr("core.repository.migrate_legacy_deferrals", _broken_migration)

    loaded = repo.load_plan(plan_id)

    assert not isinstance(loaded, Plan)
    assert loaded is not None
    assert loaded.id == plan_id
    stored = repo.get_by_id(plan_id)
    assert stored is None
    conn = sqlite3.connect(repo.db_path)
    try:
        raw = conn.execute(
            "SELECT data FROM plans WHERE id = ?", (plan_id,)
        ).fetchone()[0]
    finally:
        conn.close()
    assert (
        json.loads(raw)["household"]["person1"]["jobs"][0]["annual_tax_deferred"]
        == "20000"
    )


def test_migration_maps_each_nonzero_deferral_to_a_payroll_row() -> None:
    plan = make_plan(
        person1_jobs=[
            make_job(
                label="Engineer",
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("23_000"),
            ),
            make_job(
                label="Side job",
                annual_income=Decimal("20_000"),
                annual_tax_deferred=Decimal("0"),
            ),
        ],
        person2_jobs=[
            make_job(
                label="Teacher",
                annual_income=Decimal("80_000"),
                annual_tax_deferred=Decimal("5_000"),
            ),
        ],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert [
        (c.label, c.owner, c.annual_amount, c.destination_type, c.funding)
        for c in migrated.portfolio.contributions
    ] == [
        ("Engineer", "person1", Decimal("23_000"), "traditional_401k", "payroll"),
        ("Teacher", "person2", Decimal("5_000"), "traditional_401k", "payroll"),
    ]
    assert [
        (a.owner, a.account_type, a.balance, a.basis, a.label)
        for a in migrated.portfolio.accounts
    ] == [
        ("person1", "traditional_401k", Decimal(0), Decimal(0), None),
        ("person2", "traditional_401k", Decimal(0), Decimal(0), None),
    ]
    assert migrated.portfolio.current_savings_balance == Decimal("100_000")


def test_migration_is_pure_and_preserves_the_legacy_field() -> None:
    plan = make_plan(
        person1_jobs=[
            make_job(
                annual_income=Decimal("120_000"),
                annual_tax_deferred=Decimal("23_000"),
            )
        ],
    )
    before = plan.model_dump()

    migrated = migrate_legacy_deferrals(plan)

    assert plan.model_dump() == before
    assert migrated.household.person1.jobs[0].annual_tax_deferred == Decimal("23_000")


def test_migration_does_not_share_objects_with_the_input_plan() -> None:
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
        accounts=[
            make_account(
                account_type="traditional_ira",
                owner="person1",
                balance=Decimal("5_000"),
            )
        ],
        contributions=[
            make_contribution(label="IRA", destination_type="traditional_ira")
        ],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert migrated.portfolio.accounts[0] is not plan.portfolio.accounts[0]
    assert migrated.portfolio.contributions[0] is not plan.portfolio.contributions[0]
    migrated.portfolio.accounts[0].balance = Decimal("1")
    assert plan.portfolio.accounts[0].balance == Decimal("5_000")


def test_migration_preserves_an_unnamed_job_as_a_none_label() -> None:
    plan = make_plan(
        person1_jobs=[make_job(label=None, annual_tax_deferred=Decimal("10_000"))]
    )

    migrated = migrate_legacy_deferrals(plan)

    assert migrated.portfolio.contributions[0].label is None


def test_migration_appends_after_existing_contributions() -> None:
    existing_row = make_contribution(label="IRA", destination_type="traditional_ira")
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
        accounts=[make_account(account_type="traditional_ira", owner="person1")],
        contributions=[existing_row],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert [row.label for row in migrated.portfolio.contributions] == ["IRA", None]
    assert migrated.portfolio.contributions[0] == existing_row
    assert migrated.portfolio.contributions[1].funding == "payroll"
    assert [account.account_type for account in migrated.portfolio.accounts] == [
        "traditional_ira",
        "traditional_401k",
    ]


def test_migration_reuses_an_existing_traditional_401k() -> None:
    existing_account = make_account(
        account_type="traditional_401k", owner="person1", balance=Decimal("5_000")
    )
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
        accounts=[existing_account],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert migrated.portfolio.accounts == [existing_account]
    assert migrated.portfolio.contributions[0].destination_type == "traditional_401k"
    assert migrated.portfolio.contributions[0].owner == "person1"


def test_migration_ignores_another_owners_traditional_401k() -> None:
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
        accounts=[make_account(account_type="traditional_401k", owner="person2")],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert [account.owner for account in migrated.portfolio.accounts] == [
        "person2",
        "person1",
    ]
    assert migrated.portfolio.contributions[0].owner == "person1"


def test_migration_synthesizes_one_account_for_two_jobs_on_one_owner() -> None:
    plan = make_plan(
        person1_jobs=[
            make_job(annual_tax_deferred=Decimal("10_000")),
            make_job(annual_tax_deferred=Decimal("5_000")),
        ]
    )

    migrated = migrate_legacy_deferrals(plan)

    assert len(migrated.portfolio.contributions) == 2
    assert len(migrated.portfolio.accounts) == 1


def test_migration_single_person_household() -> None:
    plan = make_plan(
        person2_present=False,
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert len(migrated.portfolio.contributions) == 1
    assert migrated.portfolio.contributions[0].owner == "person1"
    assert [account.owner for account in migrated.portfolio.accounts] == ["person1"]


def test_migration_with_zero_deferrals_returns_the_same_plan() -> None:
    existing_row = make_contribution(destination_type="traditional_ira")
    plan = make_plan(
        person1_jobs=[
            make_job(annual_income=Decimal("100_000"), annual_tax_deferred=Decimal(0))
        ],
        accounts=[make_account(account_type="traditional_ira", owner="person1")],
        contributions=[existing_row],
    )

    migrated = migrate_legacy_deferrals(plan)

    assert migrated is plan
    assert migrated.portfolio.contributions == [existing_row]


def test_migration_reports_invalid_existing_contributions() -> None:
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
    )
    plan.portfolio.contributions.append(
        make_contribution(destination_type="roth_ira", owner="person1")
    )

    with pytest.raises(ValidationError, match="no roth_ira account owned by person1"):
        migrate_legacy_deferrals(plan)


def test_migration_is_idempotent_after_legacy_fields_are_zeroed() -> None:
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("23_000"))],
    )
    migrated = migrate_legacy_deferrals(plan)
    migrated.household.person1.jobs[0].annual_tax_deferred = Decimal(0)
    contributions_before = list(migrated.portfolio.contributions)
    accounts_before = list(migrated.portfolio.accounts)

    second = migrate_legacy_deferrals(migrated)

    assert second is migrated
    assert second.portfolio.contributions == contributions_before
    assert second.portfolio.accounts == accounts_before


def test_migration_is_deterministic() -> None:
    plan = make_plan(
        person1_jobs=[make_job(annual_tax_deferred=Decimal("10_000"))],
    )

    first = migrate_legacy_deferrals(plan)
    second = migrate_legacy_deferrals(plan)

    assert first == second
    assert first.portfolio.contributions
    assert plan.portfolio.contributions == []
    assert plan.portfolio.accounts == []
