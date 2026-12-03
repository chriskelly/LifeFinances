from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from email.message import Message
from urllib.error import HTTPError
from urllib.request import Request

import pytest
from simulation.market_data.fetch import (
    EOD_SP500_SYMBOL,
    FRED_T10YIE_SERIES_ID,
    eod_gspc_close,
    fred_observations,
    parse_eod_close,
    parse_fred_observations,
    parse_treasury_real_yields,
    treasury_real_yield_curve,
)


def test_parse_fred_observations_skips_non_numeric_rows() -> None:
    payload = json.dumps(
        {
            "observations": [
                {"date": "2026-01-02", "value": "2.35"},
                {"date": "2026-01-05", "value": "."},
                {"date": "2026-01-06", "value": "2.40"},
            ]
        }
    )

    pairs = parse_fred_observations(payload)

    assert pairs == [
        (date(2026, 1, 2), Decimal("2.35")),
        (date(2026, 1, 6), Decimal("2.40")),
    ]


def test_fred_series_constant_names_t10yie() -> None:
    # Contract test: this is the FRED series tpaw uses for suggested inflation.
    assert FRED_T10YIE_SERIES_ID == "T10YIE"


class _FakeResponse:
    def __init__(self, body: str) -> None:
        self._body = body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def read(self) -> bytes:
        return self._body.encode("utf-8")


def test_fred_observations_builds_official_json_api_request() -> None:
    captured: dict[str, object] = {}
    expected_key = "fred-request-key"
    observation_start = date(2026, 1, 1)
    payload = json.dumps({"observations": [{"date": "2026-01-02", "value": "2.35"}]})
    timeout = 7.5

    def opener(request: Request, timeout: float):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return _FakeResponse(payload)

    pairs = fred_observations(
        api_key=expected_key,
        observation_start=observation_start,
        timeout_seconds=timeout,
        opener=opener,
    )

    assert pairs == [(date(2026, 1, 2), Decimal("2.35"))]
    assert "series_id=T10YIE" in str(captured["url"])
    assert f"api_key={expected_key}" in str(captured["url"])
    assert "file_type=json" in str(captured["url"])
    assert f"observation_start={observation_start.isoformat()}" in str(captured["url"])
    assert captured["timeout"] == timeout


def test_fred_observations_logs_fetch_failure(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR)

    def opener(request: Request, timeout: float):
        raise RuntimeError("network unavailable")

    with pytest.raises(RuntimeError, match="network unavailable"):
        fred_observations(
            api_key="fred-request-key",
            observation_start=date(2026, 1, 1),
            opener=opener,
        )

    assert "FRED T10YIE fetch failed" in caplog.text


def test_parse_fred_observations_logs_api_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    payload = json.dumps({"error_code": 400, "error_message": "Bad Request"})

    pairs = parse_fred_observations(payload)

    assert pairs == []
    assert "FRED API returned an error" in caplog.text


def test_parse_eod_close_reads_close_and_skips_bad_rows() -> None:
    good_date = date(2026, 1, 2)
    good_close = Decimal("4700.10")
    skipped_date = date(2026, 1, 5)
    second_good_date = date(2026, 1, 6)
    second_good_close = Decimal("4725.50")
    payload = json.dumps(
        [
            {
                "date": good_date.isoformat(),
                "close": float(good_close),
                "adjusted_close": float(good_close),
            },
            {
                "date": skipped_date.isoformat(),
                "close": "bad",
                "adjusted_close": 4725.50,
            },
            {
                "date": second_good_date.isoformat(),
                "close": float(second_good_close),
                "adjusted_close": float(second_good_close),
            },
        ]
    )

    pairs = parse_eod_close(payload)

    assert pairs == [
        (good_date, good_close),
        (second_good_date, second_good_close),
    ]


def test_eod_gspc_close_builds_request() -> None:
    captured: dict[str, object] = {}
    expected_key = "eod-request-key"
    from_date = date(2026, 1, 1)
    observed = date(2026, 1, 2)
    expected_close = Decimal("4700.10")
    payload = json.dumps(
        [
            {
                "date": observed.isoformat(),
                "close": float(expected_close),
                "adjusted_close": float(expected_close),
            }
        ]
    )

    def opener(request: Request, timeout: float):
        captured["url"] = request.full_url
        return _FakeResponse(payload)

    pairs = eod_gspc_close(api_key=expected_key, from_date=from_date, opener=opener)

    assert pairs == [(observed, expected_close)]
    assert EOD_SP500_SYMBOL in str(captured["url"])
    assert f"api_token={expected_key}" in str(captured["url"])
    assert "fmt=json" in str(captured["url"])
    assert f"from={from_date.isoformat()}" in str(captured["url"])


# Pinned to Treasury.gov daily TIPS real-yield CSV column contract (external format).
_TREASURY_CSV_HEADER = 'Date,"5 YR","7 YR","10 YR","20 YR","30 YR"'
# The combined 2003-2023 archive uses lowercase headers.
_TREASURY_COMBINED_CSV_HEADER = "date,5 yr,7 yr,10 yr,20 yr,30 yr"


def test_parse_treasury_real_yields_normalizes_percent_to_decimal() -> None:
    observed = date(2026, 1, 2)
    percent_by_tenor = {
        "5": "1.85",
        "7": "1.90",
        "10": "1.95",
        "20": "2.05",
        "30": "2.15",
    }
    csv_text = "\n".join(
        [
            _TREASURY_CSV_HEADER,
            f"01/02/2026,{percent_by_tenor['5']},{percent_by_tenor['7']},{percent_by_tenor['10']},{percent_by_tenor['20']},{percent_by_tenor['30']}",
        ]
    )

    rows = parse_treasury_real_yields(csv_text)

    expected_yields = {
        tenor: Decimal(value) / Decimal(100)
        for tenor, value in percent_by_tenor.items()
    }
    assert rows == [(observed, expected_yields)]


def test_parse_treasury_real_yields_skips_blank_cells() -> None:
    observed = date(2026, 1, 2)
    twenty_yr_percent = "2.05"
    csv_text = "\n".join(
        [
            _TREASURY_CSV_HEADER,
            f"01/02/2026,1.85,1.90,1.95,{twenty_yr_percent},",
        ]
    )

    rows = parse_treasury_real_yields(csv_text)

    assert rows[0][0] == observed
    assert rows[0][1]["20"] == Decimal(twenty_yr_percent) / Decimal(100)
    assert "30" not in rows[0][1]


@pytest.mark.parametrize(
    ("year", "archive_suffix"),
    [
        (2003, "2003-2023"),
        (2023, "2003-2023"),
        (2024, "2024"),
        (2026, "2026"),
        (2027, "2027"),
    ],
)
def test_treasury_real_yield_curve_builds_request(
    year: int, archive_suffix: str
) -> None:
    captured: dict[str, object] = {}
    observed = date(year, 1, 2)
    csv_text = "\n".join(
        [
            _TREASURY_CSV_HEADER,
            f"01/02/{year},1.85,1.90,1.95,2.05,2.15",
        ]
    )

    def opener(request: Request, timeout: float):
        captured["url"] = request.full_url
        return _FakeResponse(csv_text)

    rows = treasury_real_yield_curve(year=year, opener=opener)

    assert rows[0][0] == observed
    assert str(captured["url"]).endswith(
        f"/daily-treasury-rate-archives/par-real-yield-curve-rates-{archive_suffix}.csv"
    )


def test_treasury_real_yield_curve_filters_combined_archive_by_year() -> None:
    captured: dict[str, object] = {}
    csv_text = "\n".join(
        [
            _TREASURY_COMBINED_CSV_HEADER,
            "12/31/2022,1.50,1.55,1.60,1.70,1.80",
            "01/03/2023,1.85,1.90,1.95,2.05,2.15",
        ]
    )

    def opener(request: Request, timeout: float):
        captured["url"] = request.full_url
        return _FakeResponse(csv_text)

    rows = treasury_real_yield_curve(year=2023, opener=opener)

    assert str(captured["url"]).endswith(
        "/daily-treasury-rate-archives/par-real-yield-curve-rates-2003-2023.csv"
    )
    expected_yields = {
        "5": Decimal("0.0185"),
        "7": Decimal("0.0190"),
        "10": Decimal("0.0195"),
        "20": Decimal("0.0205"),
        "30": Decimal("0.0215"),
    }
    assert rows == [(date(2023, 1, 3), expected_yields)]


def test_treasury_real_yield_curve_rejects_year_before_archive() -> None:
    def opener(request: Request, timeout: float):
        raise AssertionError("opener must not be called")

    with pytest.raises(ValueError, match="2003"):
        treasury_real_yield_curve(year=2002, opener=opener)


def test_treasury_real_yield_curve_propagates_http_error() -> None:
    def opener(request: Request, timeout: float):
        raise HTTPError(request.full_url, 404, "Not Found", Message(), None)

    with pytest.raises(HTTPError):
        treasury_real_yield_curve(year=2026, opener=opener)


@pytest.mark.parametrize(
    ("parse", "expected_message"),
    [
        (parse_fred_observations, "FRED T10YIE response was not valid JSON"),
        (parse_eod_close, "EOD GSPC.INDX response was not valid JSON"),
    ],
    ids=["fred-observations", "eod-close"],
)
def test_parse_rejects_invalid_json(
    parse: Callable[[str], list[tuple[date, Decimal]]],
    expected_message: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR)

    with pytest.raises(json.JSONDecodeError):
        parse("{not json")

    assert expected_message in caplog.text


def test_parse_eod_close_returns_empty_for_non_array_json(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)

    # A scalar is not iterable, so deleting the guard raises instead of returning [].
    assert parse_eod_close(json.dumps(5)) == []
    assert "was not a JSON array" in caplog.text


@pytest.mark.parametrize(
    "csv_text",
    [
        "",
        _TREASURY_CSV_HEADER,
        _TREASURY_CSV_HEADER + "\n\n",
        _TREASURY_CSV_HEADER + "\nnot-a-date,1.85,1.90,1.95,2.05,2.15",
        _TREASURY_CSV_HEADER + "\n01/02/2026",
    ],
    ids=["empty-body", "header-only", "blank-row", "unparsable-date", "short-row"],
)
def test_parse_treasury_real_yields_returns_no_rows_for_malformed_csv(
    csv_text: str,
) -> None:
    assert parse_treasury_real_yields(csv_text) == []
