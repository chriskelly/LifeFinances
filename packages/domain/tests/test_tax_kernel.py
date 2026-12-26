from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import cast

import pytest
from core.models import FilingStatus
from domain.statutory.taxes import (
    EARLY_WITHDRAWAL_PENALTY_RATE,
    FEDERAL_BRACKETS,
    FEDERAL_LTCG_BRACKETS,
    FEDERAL_STANDARD_DEDUCTION,
    STATE_BRACKETS,
    STATE_STANDARD_DEDUCTION,
    Bracket,
)
from domain.taxes import AnnualTaxBreakdown, annual_tax
from domain.taxes.float_tables import (
    FloatAnnualTaxBreakdown,
    FloatBracket,
    FloatTaxTables,
    annual_tax_float,
    float_tax_tables,
)

_CENTS = Decimal("0.01")
_FILING_STATUSES: tuple[FilingStatus, ...] = (
    "single",
    "married_filing_jointly",
)


def _tax(
    *,
    filing_status: FilingStatus = "single",
    state: str | None = None,
    ordinary: str = "0",
    social_security: str = "0",
    gains: str = "0",
    penalty_base: str = "0",
    year: int = 2026,
) -> AnnualTaxBreakdown:
    return annual_tax(
        filing_status=filing_status,
        state=state,
        ordinary_income=Decimal(ordinary),
        social_security_income=Decimal(social_security),
        capital_gains=Decimal(gains),
        early_withdrawal_penalty_base=Decimal(penalty_base),
        year=year,
    )


def test_zero_inputs_produce_zero_breakdown() -> None:
    result = _tax(state="California")

    assert result == AnnualTaxBreakdown(
        federal_ordinary=Decimal("0.00"),
        federal_capital_gains=Decimal("0.00"),
        state=Decimal("0.00"),
        early_withdrawal_penalty=Decimal("0.00"),
        total=Decimal("0.00"),
    )


def test_year_does_not_change_real_dollar_tax() -> None:
    first = _tax(
        state="California",
        ordinary="60_000",
        gains="10_000",
        penalty_base="1_000",
        year=2026,
    )
    later = _tax(
        state="California",
        ordinary="60_000",
        gains="10_000",
        penalty_base="1_000",
        year=2050,
    )

    assert first == later


def test_negative_ordinary_income_raises() -> None:
    with pytest.raises(ValueError):
        _tax(ordinary="-1")


def test_negative_social_security_income_raises() -> None:
    with pytest.raises(ValueError):
        _tax(social_security="-1")


def test_negative_capital_gains_raises() -> None:
    with pytest.raises(ValueError):
        _tax(gains="-1")


def test_negative_penalty_base_raises() -> None:
    with pytest.raises(ValueError):
        _tax(penalty_base="-1")


def test_non_finite_inputs_raise() -> None:
    with pytest.raises(ValueError):
        _tax(ordinary="NaN")
    with pytest.raises(ValueError):
        _tax(social_security="Infinity")
    with pytest.raises(ValueError):
        _tax(gains="NaN")
    with pytest.raises(ValueError):
        _tax(penalty_base="Infinity")


def test_social_security_above_ordinary_income_raises() -> None:
    with pytest.raises(ValueError):
        _tax(ordinary="10", social_security="11")


def test_invalid_filing_status_raises() -> None:
    invalid = cast(FilingStatus, "head_of_household")

    with pytest.raises(ValueError):
        _tax(filing_status=invalid)


def test_unknown_state_raises() -> None:
    with pytest.raises(ValueError):
        _tax(ordinary="1_000", state="Texas")


def test_state_none_gives_zero_state_tax() -> None:
    result = _tax(ordinary="100_000", state=None)

    assert result.state == Decimal("0.00")


@pytest.mark.parametrize("filing_status", ["single", "married_filing_jointly"])
def test_federal_ordinary_tax_at_every_bracket_cap(
    filing_status: FilingStatus,
) -> None:
    brackets = FEDERAL_BRACKETS[filing_status]
    deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]

    for index, (_, cap, _) in enumerate(brackets[:-1]):
        gross_at_cap = cap + deduction
        at_cap = _tax(filing_status=filing_status, ordinary=str(gross_at_cap))
        assert at_cap.federal_ordinary == brackets[index + 1][2]

        above_cap = _tax(
            filing_status=filing_status,
            ordinary=str(gross_at_cap + 1),
        )
        assert above_cap.federal_ordinary == (
            brackets[index + 1][2] + brackets[index + 1][0]
        ).quantize(_CENTS, rounding=ROUND_HALF_UP)


@pytest.mark.parametrize("filing_status", ["single", "married_filing_jointly"])
def test_federal_ordinary_tax_at_standard_deduction_edge(
    filing_status: FilingStatus,
) -> None:
    deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]

    below = _tax(filing_status=filing_status, ordinary=str(deduction - 1))
    at = _tax(filing_status=filing_status, ordinary=str(deduction))
    above = _tax(filing_status=filing_status, ordinary=str(deduction + 1))

    assert below.federal_ordinary == Decimal("0.00")
    assert at.federal_ordinary == Decimal("0.00")
    assert above.federal_ordinary == Decimal("0.10")


def test_ltcg_stacks_on_ordinary_taxable_income_hand_anchor() -> None:
    result = _tax(ordinary="60_000", gains="10_000")

    assert result.federal_ordinary == Decimal("5_020.00")
    assert result.federal_capital_gains == Decimal("667.50")
    assert result.total == Decimal("5_687.50")


def test_ltcg_all_in_zero_bracket() -> None:
    result = _tax(ordinary="20_000", gains="20_000")

    assert result.federal_ordinary == Decimal("390.00")
    assert result.federal_capital_gains == Decimal("0.00")


def test_ltcg_crosses_twenty_percent_bracket() -> None:
    result = _tax(ordinary="500_000", gains="100_000")

    assert result.federal_capital_gains == Decimal("16_920.00")


def test_standard_deduction_excess_offsets_capital_gains() -> None:
    partially_offset = _tax(ordinary="10_000", gains="60_000")
    fully_offset_by_deduction = _tax(ordinary="0", gains="60_000")

    assert partially_offset.federal_ordinary == Decimal("0.00")
    assert partially_offset.federal_capital_gains == Decimal("667.50")
    assert fully_offset_by_deduction.federal_capital_gains == Decimal("0.00")


def test_capital_gains_fully_offset_by_standard_deduction() -> None:
    result = _tax(ordinary="0", gains="10_000")

    assert result.federal_ordinary == Decimal("0.00")
    assert result.federal_capital_gains == Decimal("0.00")
    assert result.total == Decimal("0.00")


@pytest.mark.parametrize("filing_status", ["single", "married_filing_jointly"])
def test_ltcg_thresholds_both_filing_statuses(
    filing_status: FilingStatus,
) -> None:
    brackets = FEDERAL_LTCG_BRACKETS[filing_status]
    deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]

    for index, (rate, cap, _) in enumerate(brackets[:-1]):
        below = _tax(
            filing_status=filing_status,
            ordinary=str(cap - 1 + deduction),
            gains="1",
        )
        at = _tax(
            filing_status=filing_status,
            ordinary=str(cap + deduction),
            gains="1",
        )

        assert below.federal_capital_gains == rate
        assert at.federal_capital_gains == brackets[index + 1][0]


def test_ny_state_anchor_excludes_social_security() -> None:
    result = _tax(
        state="New York",
        ordinary="94_000",
        social_security="34_000",
    )

    assert result.state == Decimal("2_643.00")
    assert result.federal_ordinary == Decimal("11_850.00")


def test_california_state_anchor_excludes_social_security() -> None:
    result = _tax(
        state="California",
        ordinary="94_000",
        social_security="34_000",
    )

    assert result.state == Decimal("1_731.08")
    assert result.federal_ordinary == Decimal("11_850.00")


def test_state_tax_includes_gains_and_offsets_unused_deduction() -> None:
    california = _tax(
        state="California",
        ordinary="2_000",
        gains="5_000",
    )
    new_york = _tax(
        state="New York",
        ordinary="50_000",
        gains="10_000",
    )

    assert california.state == Decimal("11.00")
    assert new_york.state == Decimal("2_643.00")


@pytest.mark.parametrize(
    ("state", "ordinary", "expected"),
    [
        ("California", "17_356", "114.56"),
        ("New York", "16_500", "331.50"),
    ],
)
def test_state_tax_at_first_bracket_cap(
    state: str,
    ordinary: str,
    expected: str,
) -> None:
    result = _tax(state=state, ordinary=ordinary)

    assert result.state == Decimal(expected)


def test_penalty_is_ten_percent_and_separate_line() -> None:
    result = _tax(
        ordinary="60_000",
        gains="10_000",
        penalty_base="1_000",
    )

    assert result.federal_ordinary == Decimal("5_020.00")
    assert result.federal_capital_gains == Decimal("667.50")
    assert result.early_withdrawal_penalty == Decimal("100.00")
    assert result.total == Decimal("5_787.50")


def test_penalty_does_not_change_income_tax_lines() -> None:
    without_penalty = _tax(state="California", ordinary="60_000", gains="10_000")
    with_penalty = _tax(
        state="California",
        ordinary="60_000",
        gains="10_000",
        penalty_base="1_000",
    )

    assert with_penalty.early_withdrawal_penalty == Decimal("100.00")
    assert with_penalty.federal_ordinary == without_penalty.federal_ordinary
    assert with_penalty.federal_capital_gains == without_penalty.federal_capital_gains
    assert with_penalty.state == without_penalty.state
    assert with_penalty.total == without_penalty.total + Decimal("100.00")


def test_penalty_rounds_half_up_to_cents() -> None:
    result = _tax(penalty_base="10.05")

    assert result.early_withdrawal_penalty == Decimal("1.01")


def test_total_is_sum_of_rounded_lines() -> None:
    result = _tax(state="California", ordinary="768_212")

    assert result.state == Decimal("74_008.46")
    assert result.total == (
        result.federal_ordinary
        + result.federal_capital_gains
        + result.state
        + result.early_withdrawal_penalty
    )
    for line in (
        result.federal_ordinary,
        result.federal_capital_gains,
        result.state,
        result.early_withdrawal_penalty,
    ):
        assert line == line.quantize(_CENTS, rounding=ROUND_HALF_UP)


def _tax_float(
    *,
    filing_status: FilingStatus = "single",
    state: str | None = None,
    ordinary: float = 0.0,
    social_security: float = 0.0,
    gains: float = 0.0,
    penalty_base: float = 0.0,
    year: int = 2026,
) -> FloatAnnualTaxBreakdown:
    return annual_tax_float(
        filing_status=filing_status,
        state=state,
        ordinary_income=ordinary,
        social_security_income=social_security,
        capital_gains=gains,
        early_withdrawal_penalty_base=penalty_base,
        year=year,
    )


def _expected_float_brackets(
    brackets: tuple[Bracket, ...],
) -> tuple[FloatBracket, ...]:
    return tuple(
        (float(rate), float(cap), float(cumulative))
        for rate, cap, cumulative in brackets
    )


def _assert_float_equivalence(
    *,
    context: str,
    filing_status: FilingStatus,
    state: str | None,
    ordinary: Decimal,
    social_security: Decimal = Decimal("0"),
    gains: Decimal = Decimal("0"),
    penalty_base: Decimal = Decimal("0"),
) -> None:
    decimal_result = _tax(
        filing_status=filing_status,
        state=state,
        ordinary=str(ordinary),
        social_security=str(social_security),
        gains=str(gains),
        penalty_base=str(penalty_base),
    )
    float_result = _tax_float(
        filing_status=filing_status,
        state=state,
        ordinary=float(ordinary),
        social_security=float(social_security),
        gains=float(gains),
        penalty_base=float(penalty_base),
    )
    for field in (
        "federal_ordinary",
        "federal_capital_gains",
        "state",
        "early_withdrawal_penalty",
    ):
        difference = abs(
            float(getattr(decimal_result, field)) - getattr(float_result, field)
        )
        assert difference <= 0.01 + 1e-9, f"{context}: {field} diff {difference}"
    total_difference = abs(float(decimal_result.total) - float_result.total)
    assert total_difference <= 0.03 + 1e-9, f"{context}: total diff {total_difference}"


def test_float_tax_tables_match_decimal_constants_converted_to_float() -> None:
    tables = float_tax_tables()

    expected_state_brackets: dict[str, dict[FilingStatus, tuple[FloatBracket, ...]]] = {
        state: {
            filing: _expected_float_brackets(brackets)
            for filing, brackets in schedules.items()
        }
        for state, schedules in STATE_BRACKETS.items()
    }
    expected = FloatTaxTables(
        federal_brackets={
            filing: _expected_float_brackets(brackets)
            for filing, brackets in FEDERAL_BRACKETS.items()
        },
        federal_standard_deduction={
            filing: float(value) for filing, value in FEDERAL_STANDARD_DEDUCTION.items()
        },
        federal_ltcg_brackets={
            filing: _expected_float_brackets(brackets)
            for filing, brackets in FEDERAL_LTCG_BRACKETS.items()
        },
        state_brackets=expected_state_brackets,
        state_standard_deduction={
            state: {filing: float(value) for filing, value in deductions.items()}
            for state, deductions in STATE_STANDARD_DEDUCTION.items()
        },
        early_withdrawal_penalty_rate=float(EARLY_WITHDRAWAL_PENALTY_RATE),
    )

    assert tables == expected


def test_float_tax_tables_are_plain_tuple_floats_and_one_instance() -> None:
    first = float_tax_tables()
    second = float_tax_tables()

    assert first is second
    assert isinstance(first.federal_brackets["single"], tuple)
    for row in first.federal_brackets["single"]:
        assert isinstance(row, tuple)
        assert len(row) == 3
        assert all(isinstance(value, float) for value in row)
    assert isinstance(first.federal_standard_deduction["single"], float)
    assert isinstance(first.state_brackets["California"]["single"], tuple)
    assert isinstance(
        first.state_standard_deduction["New York"]["married_filing_jointly"],
        float,
    )


def test_annual_tax_float_matches_decimal_on_federal_ordinary_edges() -> None:
    for filing_status in _FILING_STATUSES:
        deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]
        for _, cap, _ in FEDERAL_BRACKETS[filing_status][:-1]:
            for state in (None, "California", "New York"):
                for offset in (-1, 0, 1):
                    ordinary = cap + offset + deduction
                    _assert_float_equivalence(
                        context=(f"{filing_status} {state} cap={cap} offset={offset}"),
                        filing_status=filing_status,
                        state=state,
                        ordinary=ordinary,
                    )


def test_annual_tax_float_matches_decimal_on_ltcg_edges() -> None:
    for filing_status in _FILING_STATUSES:
        deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]
        for _, cap, _ in FEDERAL_LTCG_BRACKETS[filing_status][:-1]:
            for state in (None, "California", "New York"):
                for ordinary_taxable, gains in (
                    (cap - 1, Decimal("1")),
                    (cap, Decimal("1")),
                    (Decimal("0"), cap),
                    (Decimal("0"), cap + 1),
                ):
                    _assert_float_equivalence(
                        context=(
                            f"{filing_status} {state} ltcg cap={cap} "
                            f"ordinary_taxable={ordinary_taxable} gains={gains}"
                        ),
                        filing_status=filing_status,
                        state=state,
                        ordinary=ordinary_taxable + deduction,
                        gains=gains,
                    )


def test_annual_tax_float_matches_decimal_on_state_edges() -> None:
    for state, schedules in STATE_BRACKETS.items():
        for filing_status in _FILING_STATUSES:
            deduction = STATE_STANDARD_DEDUCTION[state][filing_status]
            for _, cap, _ in schedules[filing_status][:-1]:
                for offset in (-1, 0, 1):
                    _assert_float_equivalence(
                        context=(f"{state} {filing_status} cap={cap} offset={offset}"),
                        filing_status=filing_status,
                        state=state,
                        ordinary=cap + offset + deduction,
                    )
                _assert_float_equivalence(
                    context=(f"{state} {filing_status} cap={cap} with social security"),
                    filing_status=filing_status,
                    state=state,
                    ordinary=cap + deduction + Decimal("10_000"),
                    social_security=Decimal("10_000"),
                )
            for offset in (-1, 0, 1):
                _assert_float_equivalence(
                    context=(f"{state} {filing_status} deduction offset={offset}"),
                    filing_status=filing_status,
                    state=state,
                    ordinary=deduction + offset,
                    gains=Decimal("5_000"),
                )


def test_annual_tax_float_matches_decimal_on_special_cases() -> None:
    for filing_status in _FILING_STATUSES:
        deduction = FEDERAL_STANDARD_DEDUCTION[filing_status]
        for ordinary in (
            Decimal("0"),
            deduction - 1,
            deduction,
            deduction + 1,
        ):
            _assert_float_equivalence(
                context=f"{filing_status} deduction edge ordinary={ordinary}",
                filing_status=filing_status,
                state=None,
                ordinary=ordinary,
            )
        _assert_float_equivalence(
            context=f"{filing_status} hand anchor with California",
            filing_status=filing_status,
            state="California",
            ordinary=Decimal("60_000"),
            gains=Decimal("10_000"),
            penalty_base=Decimal("1_000"),
        )
        _assert_float_equivalence(
            context=f"{filing_status} New York social security exclusion",
            filing_status=filing_status,
            state="New York",
            ordinary=Decimal("94_000"),
            social_security=Decimal("34_000"),
        )
        _assert_float_equivalence(
            context=f"{filing_status} gains offset by deduction",
            filing_status=filing_status,
            state=None,
            ordinary=Decimal("10_000"),
            gains=Decimal("60_000"),
        )
    _assert_float_equivalence(
        context="D14 accumulated total rounding example",
        filing_status="single",
        state="New York",
        ordinary=Decimal("899_358.42"),
        social_security=Decimal("438_717.80"),
        gains=Decimal("55_850.11"),
        penalty_base=Decimal("1_370_932.05"),
    )


def test_float_kernel_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        _tax_float(ordinary=-1.0)
    with pytest.raises(ValueError):
        _tax_float(social_security=-1.0)
    with pytest.raises(ValueError):
        _tax_float(gains=-1.0)
    with pytest.raises(ValueError):
        _tax_float(penalty_base=-1.0)
    with pytest.raises(ValueError):
        _tax_float(ordinary=float("nan"))
    with pytest.raises(ValueError):
        _tax_float(ordinary=float("inf"))
    with pytest.raises(ValueError):
        _tax_float(social_security=float("nan"))
    with pytest.raises(ValueError):
        _tax_float(gains=float("inf"))
    with pytest.raises(ValueError):
        _tax_float(penalty_base=float("nan"))
    with pytest.raises(ValueError):
        _tax_float(ordinary=1.0, social_security=2.0)
    invalid_filing = cast(FilingStatus, "head_of_household")
    with pytest.raises(ValueError):
        _tax_float(filing_status=invalid_filing)
    with pytest.raises(ValueError):
        _tax_float(state="Texas")


def test_float_year_does_not_change_real_dollar_tax() -> None:
    first = _tax_float(
        state="California",
        ordinary=60_000.0,
        gains=10_000.0,
        penalty_base=1_000.0,
        year=2026,
    )
    later = _tax_float(
        state="California",
        ordinary=60_000.0,
        gains=10_000.0,
        penalty_base=1_000.0,
        year=2050,
    )

    assert first == later
