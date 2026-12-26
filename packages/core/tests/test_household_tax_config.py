from __future__ import annotations

import json
from decimal import Decimal

import pytest
from core.defaults import default_plan
from core.models import FilingStatus, Household, Plan
from core.repository import PlanRepository
from pydantic import ValidationError


def test_household_defaults_to_married_filing_jointly() -> None:
    expected_status: FilingStatus = "married_filing_jointly"
    expected_fraction = Decimal("0.85")

    household = default_plan().household

    assert household.filing_status is None
    assert household.resolved_filing_status == expected_status
    assert household.residence_state is None
    assert household.ss_taxable_fraction == expected_fraction


def test_ss_taxable_fraction_must_be_between_zero_and_one() -> None:
    base = default_plan().household
    too_high = Decimal("1.01")

    with pytest.raises(ValidationError):
        Household(
            person1=base.person1,
            person2=base.person2,
            ss_taxable_fraction=too_high,
        )


def test_filing_status_rejects_unknown_value() -> None:
    base = default_plan().household

    with pytest.raises(ValidationError):
        assert base.person2 is not None
        Household.model_validate(
            {
                "person1": base.person1.model_dump(),
                "person2": base.person2.model_dump(),
                "filing_status": "unknown",
            }
        )


def test_household_tax_config_round_trips_through_repository(
    repo: PlanRepository,
) -> None:
    plan_id, plan = repo.get_or_create_default()
    expected_status: FilingStatus = "single"
    expected_state = "California"
    expected_fraction = Decimal("0.65")

    updated_plan = Plan(
        name=plan.name,
        household=Household(
            person1=plan.household.person1,
            person2=plan.household.person2,
            filing_status=expected_status,
            residence_state=expected_state,
            ss_taxable_fraction=expected_fraction,
        ),
        portfolio=plan.portfolio,
        manual_income_streams=plan.manual_income_streams,
    )

    repo.save(plan_id, updated_plan)
    loaded = repo.get_by_id(plan_id)

    assert loaded is not None
    assert loaded.household.filing_status == expected_status
    assert loaded.household.residence_state == expected_state
    assert loaded.household.ss_taxable_fraction == expected_fraction


def test_old_ss_pension_taxable_fraction_key_loads_stored_value() -> None:
    payload = default_plan().model_dump(mode="json")
    payload["household"].pop("ss_taxable_fraction")
    payload["household"]["ss_pension_taxable_fraction"] = "0.80"

    loaded = Plan.model_validate_json(json.dumps(payload))

    assert loaded.household.ss_taxable_fraction == Decimal("0.80")


def test_new_ss_taxable_fraction_key_wins_when_both_keys_present() -> None:
    payload = default_plan().model_dump(mode="json")
    payload["household"]["ss_taxable_fraction"] = "0.65"
    payload["household"]["ss_pension_taxable_fraction"] = "0.55"

    loaded = Plan.model_validate_json(json.dumps(payload))

    assert loaded.household.ss_taxable_fraction == Decimal("0.65")


def test_new_saves_write_only_the_new_fraction_key() -> None:
    payload = default_plan().model_dump(mode="json")
    payload["household"].pop("ss_taxable_fraction")
    payload["household"]["ss_pension_taxable_fraction"] = "0.80"
    loaded = Plan.model_validate_json(json.dumps(payload))

    dumped = loaded.model_dump_json()

    assert "ss_taxable_fraction" in dumped
    assert "ss_pension_taxable_fraction" not in dumped
