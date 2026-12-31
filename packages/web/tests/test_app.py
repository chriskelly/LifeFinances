import re
import sqlite3
from datetime import date
from decimal import Decimal
from html import unescape
from xml.etree import ElementTree

import httpx2 as httpx
import pytest
import web.forms as forms_module
from core.defaults import DEFAULT_PLAN_NAME, default_plan
from core.job import Job
from core.models import AppSettings, InflationConfig, PlanningReturnsConfig
from core.plan_names import copy_plan_name
from core.repository import PlanRepository
from core.settings_repository import SettingsRepository
from core.social_security import AnnualEarnings
from core.streams import CalendarMonthBoundary, PersonMaxAgeBoundary
from fastapi.testclient import TestClient
from simulation.preprocess import preprocess as simulation_preprocess
from web.app import (
    _ASSUMPTIONS_FAILURE_MESSAGE,
    _SIMULATION_FAILURE_MESSAGE,
    _figure_json,
)
from web.currency import INVALID_CURRENCY_MESSAGE, format_usd
from web.forms import (
    CLEAR_EOD_API_KEY,
    CLEAR_FRED_API_KEY,
    CURRENT_SAVINGS_BALANCE,
    EOD_API_KEY,
    FILING_STATUS,
    FRED_API_KEY,
    HAS_PARTNER,
    MONTH_OF_BIRTH_LABEL,
    PERSON1_BIRTH_MONTH,
    PERSON1_BIRTH_YEAR,
    PERSON1_MAX_AGE_YEARS,
    PERSON2_BIRTH_MONTH,
    PERSON2_BIRTH_YEAR,
    PERSON2_MAX_AGE_YEARS,
    PLAN_NAME,
    REMOVE_PARTNER_CONFIRM,
    RESIDENCE_STATE,
    RESIDENCE_STATE_NONE,
    RESIDENCE_STATE_NONE_LABEL,
    RESIDENCE_STATE_REQUEST_ISSUE_URL,
    RESIDENCE_STATE_REQUEST_LINK_TEXT,
    RETURN_PLAN,
    SS_TAXABLE_FRACTION,
    TAX_MODELED_STATES,
    HouseholdForm,
)
from web.resolved_assumptions import UNAVAILABLE_MESSAGE
from web.routes import (
    EDITOR_HOUSEHOLD,
    EDITOR_MARKET_ASSUMPTIONS,
    EDITOR_PORTFOLIO,
    EDITOR_SETTINGS,
    FAVICON,
    FAVICON_SVG,
    HOME,
    PLAN_CREATE,
    PLAN_DELETE,
    PLAN_DUPLICATE,
    PLAN_HOUSEHOLD,
    PLAN_PORTFOLIO,
    PLAN_RENAME,
    PLAN_SET_DEFAULT,
    PLAN_SETTINGS,
    RESULTS,
    STATIC,
)
from web.sections import (
    CLEAR_EOD_API_KEY_LABEL,
    EOD_API_KEY_SET_PLACEHOLDER,
    HOUSEHOLD_TITLE,
    JOBS_TITLE,
    MANUAL_INCOME_TITLE,
    MARKET_ASSUMPTIONS_TITLE,
    PORTFOLIO_TITLE,
    RISK_TITLE,
    SETTINGS_TITLE,
    SIMULATION_DETAILS_TITLE,
    SOCIAL_SECURITY_TITLE,
    SPENDING_GOALS_TITLE,
)
from web.spending_summary import (
    INITIAL_SPENDING_LABEL,
    LOWEST_PERCENTILE_YEAR_LABEL,
    MEDIAN_FINAL_YEAR_LABEL,
)
from web.theme import PICO_STYLESHEET_HREF, PRIMARY

from simulation import assumptions as simulation_assumptions
from web import charts as web_charts

from .section_helpers import assert_section_closed, assert_section_open


def test_figure_json_escapes_script_breakout_sequences() -> None:
    figure = {"data": [{"name": "</script><img onerror=alert(1)>"}]}

    dumped = _figure_json(figure)

    assert "</script>" not in dumped
    assert "\\u003c/script>" in dumped


def _household_form_data() -> dict[str, str]:
    plan = default_plan()
    p1 = plan.household.person1
    p2 = plan.household.person2
    assert p2 is not None
    return {
        PERSON1_BIRTH_MONTH: str(p1.birth_month),
        PERSON1_BIRTH_YEAR: str(p1.birth_year),
        PERSON1_MAX_AGE_YEARS: str(p1.max_age_years),
        FILING_STATUS: plan.household.resolved_filing_status,
        PERSON2_BIRTH_MONTH: str(p2.birth_month),
        PERSON2_BIRTH_YEAR: str(p2.birth_year),
        PERSON2_MAX_AGE_YEARS: str(p2.max_age_years),
    }


def _single_person_form_data() -> dict[str, str]:
    form_data = _household_form_data()
    del form_data[PERSON2_BIRTH_MONTH]
    del form_data[PERSON2_BIRTH_YEAR]
    del form_data[PERSON2_MAX_AGE_YEARS]
    form_data[FILING_STATUS] = "single"
    return form_data


def _count_run_simulation(monkeypatch) -> dict[str, int]:
    import sys

    app_module = sys.modules["web.simulation_cache"]
    real_run_simulation = app_module.run_simulation
    call_count = {"n": 0}

    def spy_run_simulation(plan, **kwargs):
        call_count["n"] += 1
        return real_run_simulation(plan, **kwargs)

    monkeypatch.setattr(app_module, "run_simulation", spy_run_simulation)
    return call_count


EDITOR_SECTIONS = [
    ("editor-household", HOUSEHOLD_TITLE),
    ("editor-jobs", JOBS_TITLE),
    ("editor-portfolio", PORTFOLIO_TITLE),
    ("editor-social-security", SOCIAL_SECURITY_TITLE),
    ("editor-manual-income", MANUAL_INCOME_TITLE),
    ("editor-spending", SPENDING_GOALS_TITLE),
    ("editor-risk", RISK_TITLE),
    ("editor-market-assumptions", MARKET_ASSUMPTIONS_TITLE),
    ("editor-simulation-details", SIMULATION_DETAILS_TITLE),
    ("editor-settings", SETTINGS_TITLE),
]


def test_home_shows_both_editor_sections(client: TestClient) -> None:
    response: httpx.Response = client.get(HOME)

    assert response.status_code == 200
    assert HOUSEHOLD_TITLE in response.text
    assert PORTFOLIO_TITLE in response.text


def test_editor_household_collapses_birth_month_and_year(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{EDITOR_HOUSEHOLD}?plan={plan_id}")

    assert response.status_code == 200
    assert MONTH_OF_BIRTH_LABEL in response.text
    assert "birth-month-fields" in response.text
    assert "Birth month" not in response.text
    assert "Birth year" not in response.text


def test_editor_household_residence_state_is_modeled_state_dropdown(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{EDITOR_HOUSEHOLD}?plan={plan_id}")

    assert response.status_code == 200
    assert f'<select name="{RESIDENCE_STATE}">' in response.text
    assert RESIDENCE_STATE_NONE_LABEL in response.text
    for state in TAX_MODELED_STATES:
        assert f">{state}</option>" in response.text
    assert RESIDENCE_STATE_REQUEST_ISSUE_URL in response.text
    assert RESIDENCE_STATE_REQUEST_LINK_TEXT in response.text


def _help_bubble(body: str, label: str) -> str:
    marker = f'aria-label="Help for {label}"'
    start = body.index(marker)
    bubble_start = body.index('<div class="help-tip-bubble">', start)
    bubble_end = body.index("</details>", bubble_start)
    return body[bubble_start:bubble_end]


def test_editor_household_residence_state_help_contains_request_link(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_HOUSEHOLD}?plan={plan_id}")
    body = unescape(response.text)

    assert response.status_code == 200
    assert body.count(f'href="{RESIDENCE_STATE_REQUEST_ISSUE_URL}"') == 1
    assert 'aria-label="Help for Residence state"' in body
    assert "data-help-tip" in body
    assert 'role="tooltip"' not in body
    bubble = _help_bubble(body, "Residence state")
    assert f'href="{RESIDENCE_STATE_REQUEST_ISSUE_URL}"' in bubble
    assert (
        "State income tax is modeled only for the states offered in this menu."
        in bubble
    )
    assert RESIDENCE_STATE_REQUEST_LINK_TEXT in bubble
    assert 'title="Vote for additional state income-tax models"' in bubble
    assert 'target="_blank"' in bubble
    assert 'rel="noopener"' in bubble


def test_editor_household_remaining_help_tooltips_and_exemptions(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_HOUSEHOLD}?plan={plan_id}")
    body = unescape(response.text)

    assert response.status_code == 200
    assert body.count('aria-label="Help for Max age"') == 2
    assert (
        "When the simulation ends. The simulation runs until the later of you "
        "or your partner's Max age." in body
    )
    assert 'aria-label="Help for Include a partner"' in body
    assert (
        "Adds a partner to the household so you can enter their birth date, "
        "jobs, Social Security, and earnings. Turning this off removes their "
        "jobs and Social Security earnings when saved." in body
    )
    assert 'aria-label="Help for Social Security taxable fraction"' in body
    taxable_bubble = _help_bubble(body, "Social Security taxable fraction")
    assert (
        "Share of Social Security benefits included in federal ordinary "
        "income and therefore subject to taxation (85% is the max). Read more "
        "here:" in taxable_bubble
    )
    assert (
        '<a href="https://www.ssa.gov/faqs/en/questions/KA-02471.html" '
        'target="_blank" rel="noopener">'
        "https://www.ssa.gov/faqs/en/questions/KA-02471.html</a>. State tax "
        "excludes Social Security in both modeled states." in taxable_bubble
    )
    assert 'aria-label="Help for Social Security trust factor"' in body
    assert (
        "How much you trust social security (100% = full projected benefits). "
        "Scales each person's payments by this amount." in body
    )
    assert 'aria-label="Help for Month of Birth"' not in body
    assert 'aria-label="Help for Filing status"' not in body


def test_editor_portfolio_moves_note_into_savings_balance_help(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_PORTFOLIO}?plan={plan_id}")
    body = unescape(response.text)

    assert response.status_code == 200
    assert '<p class="helper-text">' not in body
    assert 'aria-label="Help for Total savings balance"' in body
    assert (
        "Current portfolio balance in today's dollars. For more accurate "
        "results, use post-tax value of accounts and exclude home equity and "
        "real estate." in body
    )


def test_editor_settings_key_help_contains_api_key_links(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_SETTINGS}?plan={plan_id}")
    body = unescape(response.text)

    assert response.status_code == 200
    assert 'aria-label="Help for FRED API key"' in body
    fred_bubble = _help_bubble(body, "FRED API key")
    assert (
        "Optional FRED API key used to refresh suggested inflation (T10YIE). "
        "Without one, you're using the older cached values. The key is "
        "available for free here:" in fred_bubble
    )
    assert (
        '<a href="https://fred.stlouisfed.org/docs/api/api_key.html" '
        'target="_blank" rel="noopener">'
        "https://fred.stlouisfed.org/docs/api/api_key.html</a>" in fred_bubble
    )
    assert 'aria-label="Help for EOD API key"' in body
    eod_bubble = _help_bubble(body, "EOD API key")
    assert (
        "Optional EOD Historical Data API key used to refresh the S&P 500 "
        "close for CAPE-based planning returns. Without one, you're using the "
        "older cached values. The key is available for free here:" in eod_bubble
    )
    assert (
        '<a href="https://eodhd.com/" target="_blank" rel="noopener">'
        "https://eodhd.com/</a>" in eod_bubble
    )


def test_editor_household_partner_toggle_always_confirms_on_remove(
    client: TestClient, plan_id: int
) -> None:
    # Confirm must not depend on a render-time has-data flag: jobs/SS can be
    # added in other sections without refreshing the household partial.
    response = client.get(f"{EDITOR_HOUSEHOLD}?plan={plan_id}")

    assert response.status_code == 200
    assert "data-confirm-partner-remove" in response.text
    assert "data-partner-has-data" not in response.text
    assert REMOVE_PARTNER_CONFIRM in response.text


def test_home_shows_settings_section(client: TestClient) -> None:
    response: httpx.Response = client.get(HOME)

    assert response.status_code == 200
    assert SETTINGS_TITLE in response.text


def test_home_shows_all_income_sections(client: TestClient, plan_id: int) -> None:

    response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert JOBS_TITLE in response.text
    assert SOCIAL_SECURITY_TITLE in response.text
    assert MANUAL_INCOME_TITLE in response.text


def test_home_renders_all_sections_as_closed_details(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{HOME}?plan={plan_id}")
    body = response.text

    assert response.status_code == 200
    for section_id, title in EDITOR_SECTIONS:
        assert re.search(
            rf'<summary class="editor-section-summary">\s*'
            rf"<h2>{re.escape(title)}</h2>\s*</summary>",
            body,
        ), section_id
        assert_section_closed(body, section_id)
    assert body.count('class="editor-section"') == len(EDITOR_SECTIONS)


def test_home_renders_editor_sections_in_order(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    rendered = re.findall(
        r'<details class="editor-section" id="([^"]+)"', response.text
    )

    assert rendered == [section_id for section_id, _ in EDITOR_SECTIONS]


def test_home_renders_editor_rail(client: TestClient, plan_id: int) -> None:
    response = client.get(f"{HOME}?plan={plan_id}")
    body = response.text

    assert response.status_code == 200
    assert 'class="pane-rail"' in body
    assert 'id="toggle-editor"' in body
    rail_start = body.index('class="pane-rail"')
    button_start = body.index("<button", rail_start)
    button_end = body.index("</button>", button_start)
    button = body[button_start:button_end]
    assert 'aria-controls="editor-pane"' in button
    assert 'aria-expanded="true"' in button
    assert 'aria-label="Editor"' in button
    assert 'title="Collapse editor pane"' in button
    assert 'class="pane-rail-chevron"' in button
    assert 'class="pane-rail-label"' in button
    assert 'id="editor-pane"' in body
    assert body.index('class="pane-rail"') < body.index('id="toggle-editor"')
    assert body.index('id="toggle-editor"') < body.index('id="editor-pane"')
    assert body.index('id="editor-pane"') < body.index('id="results-panel"')
    assert body.index("lifeFinances.panes") < body.index("<header")
    assert body.index("lifeFinances.panes") < body.index('class="layout"')
    assert f"{STATIC}/editor_layout.js" in body
    assert client.get(f"{STATIC}/editor_layout.js").status_code == 200


def test_home_auto_creates_default_plan(
    client: TestClient, repo: PlanRepository
) -> None:
    assert repo.get_by_id(1) is None

    response: httpx.Response = client.get(HOME)

    assert response.status_code == 200
    plan = repo.get_by_id(1)

    assert plan is not None
    assert plan.name == DEFAULT_PLAN_NAME


def test_home_without_plan_redirects_to_default(
    client: TestClient, plan_id: int
) -> None:
    response: httpx.Response = client.get(HOME, follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == f"{HOME}?plan={plan_id}"


def test_home_with_unknown_plan_returns_404(client: TestClient, plan_id: int) -> None:
    response: httpx.Response = client.get(f"{HOME}?plan=999999")

    assert response.status_code == 404


def test_home_with_plan_serves_shell(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    plan = repo.get_by_id(plan_id)
    assert plan is not None

    response: httpx.Response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert plan.name in response.text


def test_home_loads_plotly_and_results_partial(
    client: TestClient, plan_id: int
) -> None:

    response: httpx.Response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert 'id="plotly-cdn"' in response.text
    assert "renderResultsChart" in response.text
    assert 'id="results-chart"' in response.text
    assert "results-stub" not in response.text


def test_home_forces_light_pico_theme_from_module(
    client: TestClient, plan_id: int
) -> None:
    response: httpx.Response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert 'data-theme="light"' in response.text
    assert PICO_STYLESHEET_HREF in response.text
    assert "--pico-primary:" in response.text


def test_favicon_ico_serves_the_linked_svg(client: TestClient) -> None:
    response: httpx.Response = client.get(FAVICON, follow_redirects=False)

    assert response.status_code == 200
    assert "location" not in response.headers
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.content == client.get(FAVICON_SVG).content


def test_favicon_ico_answers_head_with_headers_only(client: TestClient) -> None:
    response: httpx.Response = client.head(FAVICON)

    assert response.status_code == 200
    assert int(response.headers["content-length"]) == len(
        client.get(FAVICON_SVG).content
    )


def test_static_serves_parseable_favicon_svg(client: TestClient) -> None:
    response: httpx.Response = client.get(FAVICON_SVG)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    root = ElementTree.fromstring(response.text)
    assert root.tag == "{http://www.w3.org/2000/svg}svg"


def test_favicon_svg_uses_theme_primary_color(client: TestClient) -> None:
    response: httpx.Response = client.get(FAVICON_SVG)

    # The asset cannot read theme.py, so a PRIMARY retint fails this test
    # until favicon.svg is edited to match.
    rect = ElementTree.fromstring(response.text).find(
        ".//{http://www.w3.org/2000/svg}rect"
    )
    assert rect is not None
    assert rect.get("fill") == PRIMARY


def test_home_declares_svg_favicon_link(client: TestClient, plan_id: int) -> None:
    response: httpx.Response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    # Pinned verbatim: the tag is the contract this test protects.
    icon_tag = f'<link rel="icon" type="image/svg+xml" href="{FAVICON_SVG}">'
    assert icon_tag in response.text


def test_patch_portfolio_persists_balance_change(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_balance = Decimal("750000")

    response: httpx.Response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: str(expected_balance)},
    )

    assert response.status_code == 200
    plan = repo.get_by_id(plan_id)
    assert plan is not None
    assert plan.portfolio.current_savings_balance == expected_balance


def test_patch_portfolio_preserves_cent_balance_when_usd_display_is_echoed(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    stored_balance = Decimal("750000.50")
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.portfolio.current_savings_balance = stored_balance
    repo.save(plan_id, seeded)

    response: httpx.Response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: format_usd(stored_balance)},
    )

    assert response.status_code == 200
    plan = repo.get_by_id(plan_id)
    assert plan is not None
    assert plan.portfolio.current_savings_balance == stored_balance


def test_patch_portfolio_after_normalized_load_keeps_accounts_as_source(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    loaded = repo.get_by_id(plan_id)
    assert loaded is not None
    assert [
        (account.account_type, account.owner, account.balance)
        for account in loaded.portfolio.accounts
    ] == [("taxable", "joint", Decimal("500000"))]

    response: httpx.Response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: "750000"},
    )

    assert response.status_code == 200
    reloaded = repo.get_by_id(plan_id)
    assert reloaded is not None
    assert reloaded.portfolio.current_savings_balance == Decimal("750000")
    assert [
        (account.account_type, account.owner, account.balance)
        for account in reloaded.portfolio.accounts
    ] == [("taxable", "joint", Decimal("500000"))]
    processed = simulation_preprocess(reloaded, today=date(2026, 1, 1))
    assert processed.starting_balance == pytest.approx(500_000.0)


def test_patch_portfolio_negative_balance_returns_422_without_persisting(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    original = repo.get_by_id(plan_id)
    assert original is not None
    invalid_balance = Decimal("-1")

    response: httpx.Response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: str(invalid_balance)},
    )

    assert response.status_code == 422
    assert response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.portfolio.current_savings_balance == (
        original.portfolio.current_savings_balance
    )


def test_patch_portfolio_oversized_balance_returns_422_without_persisting(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    original = repo.get_by_id(plan_id)
    assert original is not None

    response: httpx.Response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: "1e30"},
    )

    assert response.status_code == 422
    assert INVALID_CURRENCY_MESSAGE in response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.portfolio.current_savings_balance == (
        original.portfolio.current_savings_balance
    )


def test_patch_portfolio_updates_only_queried_plan(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    b_id, _ = repo.create(name="Other")
    expected_balance = Decimal("750000")

    response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={b_id}",
        data={CURRENT_SAVINGS_BALANCE: str(expected_balance)},
    )

    assert response.status_code == 200
    plan_a = repo.get_by_id(plan_id)
    plan_b = repo.get_by_id(b_id)
    assert plan_a is not None and plan_b is not None
    assert plan_b.portfolio.current_savings_balance == expected_balance
    assert plan_a.portfolio.current_savings_balance != expected_balance


def test_patch_settings_persists_fred_api_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    expected_key = "fred-ui-key"
    response: httpx.Response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}",
        data={FRED_API_KEY: expected_key},
    )

    assert response.status_code == 200
    loaded = SettingsRepository(db_path=db_path).get()
    assert loaded.fred_api_key == expected_key


def test_settings_section_never_echoes_stored_api_key(
    client: TestClient, db_path
) -> None:
    secret_key = "fred-secret-value"
    SettingsRepository(db_path=db_path).save(AppSettings(fred_api_key=secret_key))

    response: httpx.Response = client.get(HOME)

    assert response.status_code == 200
    assert secret_key not in response.text
    assert "FRED API key is set" in response.text
    assert "<button" in response.text
    assert "Clear stored FRED API key" in response.text


def test_blank_settings_patch_keeps_existing_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    expected_key = "keep-existing-key"
    SettingsRepository(db_path=db_path).save(AppSettings(fred_api_key=expected_key))

    response: httpx.Response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}", data={FRED_API_KEY: ""}
    )

    assert response.status_code == 200
    assert SettingsRepository(db_path=db_path).get().fred_api_key == expected_key


def test_blank_eod_settings_patch_keeps_existing_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    expected_key = "keep-existing-eod-key"
    SettingsRepository(db_path=db_path).save(AppSettings(eod_api_key=expected_key))

    response: httpx.Response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}", data={EOD_API_KEY: ""}
    )

    assert response.status_code == 200
    assert SettingsRepository(db_path=db_path).get().eod_api_key == expected_key


def test_clear_settings_patch_removes_existing_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    SettingsRepository(db_path=db_path).save(AppSettings(fred_api_key="clear-me"))

    response: httpx.Response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}",
        data={CLEAR_FRED_API_KEY: "true"},
    )

    assert response.status_code == 200
    assert SettingsRepository(db_path=db_path).get().fred_api_key is None


def test_patch_settings_persists_eod_api_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    expected_key = "eod-ui-key"
    response: httpx.Response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}",
        data={EOD_API_KEY: expected_key},
    )

    assert response.status_code == 200
    assert SettingsRepository(db_path=db_path).get().eod_api_key == expected_key


def test_clear_eod_settings_patch_removes_existing_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    key_to_clear = "clear-me"
    SettingsRepository(db_path=db_path).save(AppSettings(eod_api_key=key_to_clear))
    response: httpx.Response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}",
        data={CLEAR_EOD_API_KEY: "true"},
    )

    assert response.status_code == 200
    assert SettingsRepository(db_path=db_path).get().eod_api_key is None


def test_settings_section_never_echoes_stored_eod_key(
    client: TestClient, plan_id: int, db_path
) -> None:
    secret_key = "eod-secret-value"
    SettingsRepository(db_path=db_path).save(AppSettings(eod_api_key=secret_key))
    response: httpx.Response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert secret_key not in response.text
    assert EOD_API_KEY_SET_PLACEHOLDER in response.text
    assert CLEAR_EOD_API_KEY_LABEL in response.text


def test_patch_household_without_partner_saves_single_person(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    form_data = _single_person_form_data()

    response: httpx.Response = client.patch(
        f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data
    )

    assert response.status_code == 200
    loaded = repo.get_by_id(plan_id)
    assert loaded is not None
    assert loaded.household.person2 is None
    assert loaded.household.resolved_filing_status == "single"


def test_patch_household_with_partner_saves_two_people(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"

    response: httpx.Response = client.patch(
        f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data
    )

    assert response.status_code == 200
    loaded = repo.get_by_id(plan_id)
    assert loaded is not None
    assert loaded.household.person2 is not None
    assert loaded.household.resolved_filing_status == "married_filing_jointly"


def test_patch_household_preserves_jobs_ss_and_tax_fields(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    expected_job_label = "Engineer"
    expected_year = 2022
    expected_state = TAX_MODELED_STATES[0]
    job_start = CalendarMonthBoundary(year=2010, month=1)
    seeded.household.person1.jobs = [
        Job(
            label=expected_job_label,
            annual_income=Decimal("120000"),
            start=job_start,
        )
    ]
    seeded.household.person1.social_security.earnings_record = [
        AnnualEarnings(year=expected_year, fica_earnings=Decimal("100000"))
    ]
    seeded.household.residence_state = expected_state
    repo.save(plan_id, seeded)

    form_data = _single_person_form_data()

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert [j.label for j in after.household.person1.jobs] == [expected_job_label]
    assert after.household.person1.social_security.earnings_record[0].year == (
        expected_year
    )
    assert after.household.residence_state == expected_state


def test_patch_household_clears_residence_state_when_none_selected(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    modeled_state = TAX_MODELED_STATES[0]
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.residence_state = modeled_state
    repo.save(plan_id, seeded)
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"
    form_data[RESIDENCE_STATE] = RESIDENCE_STATE_NONE

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.residence_state is None


def test_patch_household_sets_residence_state_to_modeled_state(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    modeled_state = TAX_MODELED_STATES[0]
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"
    form_data[RESIDENCE_STATE] = modeled_state

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.residence_state == modeled_state


def test_patch_household_removing_partner_referenced_by_a_boundary_returns_422(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            annual_income=Decimal("120000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=PersonMaxAgeBoundary(person="person2"),
        )
    ]
    repo.save(plan_id, seeded)
    form_data = _household_form_data()
    form_data.pop(HAS_PARTNER, None)

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 422
    assert "person2" in response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person2 is not None


def test_patch_household_rejects_unmodeled_residence_state(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    modeled_state = TAX_MODELED_STATES[0]
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.residence_state = modeled_state
    repo.save(plan_id, seeded)
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"
    form_data[RESIDENCE_STATE] = "Atlantis"

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 422
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.residence_state == modeled_state


def test_patch_household_preserves_stored_percent_fields_when_omitted(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    stored_taxable_fraction = Decimal("0.55")
    stored_trust_factor = Decimal("0.75")
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.ss_taxable_fraction = stored_taxable_fraction
    seeded.household.social_security_trust_factor = stored_trust_factor
    repo.save(plan_id, seeded)
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.ss_taxable_fraction == stored_taxable_fraction
    assert after.household.social_security_trust_factor == stored_trust_factor


def test_patch_household_sets_ss_taxable_fraction(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"
    form_data[SS_TAXABLE_FRACTION] = "65"

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.ss_taxable_fraction == Decimal("0.65")


def test_patch_household_ignores_old_ss_pension_fraction_form_field(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    stored_taxable_fraction = Decimal("0.55")
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.ss_taxable_fraction = stored_taxable_fraction
    repo.save(plan_id, seeded)
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"
    form_data["ss_pension_taxable_fraction"] = "99"

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.ss_taxable_fraction == stored_taxable_fraction


def test_editor_household_renders_ss_taxable_fraction_field(
    client: TestClient, plan_id: int
) -> None:
    response: httpx.Response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert "Social Security taxable fraction" in response.text
    assert f'name="{SS_TAXABLE_FRACTION}"' in response.text
    assert "SS &amp; pension taxable fraction" not in response.text


def test_household_form_drops_old_ss_pension_fraction_name() -> None:
    assert not hasattr(forms_module, "SS_PENSION_TAXABLE_FRACTION")
    assert "ss_pension_taxable_fraction" not in HouseholdForm.model_fields
    assert SS_TAXABLE_FRACTION in HouseholdForm.model_fields


def test_patch_household_keeps_explicit_single_status_with_partner(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    chosen_status = "single"
    form_data = _household_form_data()
    form_data[HAS_PARTNER] = "on"
    form_data[FILING_STATUS] = chosen_status

    response = client.patch(f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.filing_status == chosen_status


def test_patch_household_invalid_value_returns_422_without_persisting(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    original = repo.get_by_id(plan_id)
    assert original is not None
    invalid_max_age = "-200"
    form_data = _household_form_data()
    form_data[PERSON1_MAX_AGE_YEARS] = invalid_max_age

    response: httpx.Response = client.patch(
        f"{PLAN_HOUSEHOLD}?plan={plan_id}", data=form_data
    )

    assert response.status_code == 422
    assert response.text  # surfaces a human-readable message
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household == original.household


@pytest.mark.parametrize("route", [HOME, RESULTS])
def test_real_run_passes_stored_keys_with_live_refresh_enabled(
    client: TestClient, plan_id: int, db_path, monkeypatch, route: str
) -> None:
    import sys

    expected_fred_key = "fred-secret"
    expected_eod_key = "eod-secret"
    allow_live_refresh = True
    SettingsRepository(db_path=db_path).save(
        AppSettings(fred_api_key=expected_fred_key, eod_api_key=expected_eod_key)
    )

    app_module = sys.modules["web.simulation_cache"]
    real_run_simulation = app_module.run_simulation
    captured: dict = {}

    def spy_run_simulation(plan, **kwargs):
        captured.update(kwargs)
        return real_run_simulation(plan, **kwargs)

    monkeypatch.setattr(app_module, "run_simulation", spy_run_simulation)

    client.get(f"{route}?plan={plan_id}")

    assert captured.get("allow_refresh") is allow_live_refresh
    assert captured.get("fred_api_key") == expected_fred_key
    assert captured.get("eod_api_key") == expected_eod_key


def test_results_returns_chart_after_balance_update(
    client: TestClient, plan_id: int
) -> None:
    expected_balance = Decimal("750000")
    patch_response: httpx.Response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: str(expected_balance)},
    )
    assert patch_response.status_code == 200

    response: httpx.Response = client.get(f"{RESULTS}?plan={plan_id}")

    assert response.status_code == 200
    assert 'id="chart-config"' in response.text


def test_results_renders_default_chart_selected(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{RESULTS}?plan={plan_id}")

    assert response.status_code == 200
    assert 'id="results-chart"' in response.text
    assert f'value="{web_charts.DEFAULT_CHART}" selected' in response.text


def test_results_shows_spending_levels(client: TestClient, plan_id: int) -> None:
    response = client.get(f"{RESULTS}?plan={plan_id}")

    assert response.status_code == 200
    assert INITIAL_SPENDING_LABEL in response.text
    assert LOWEST_PERCENTILE_YEAR_LABEL in response.text
    assert MEDIAN_FINAL_YEAR_LABEL in response.text
    assert 'id="spending-summary"' in response.text


def test_results_invalid_chart_falls_back_to_default(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{RESULTS}?plan={plan_id}&chart=bogus")

    assert response.status_code == 200
    assert f'value="{web_charts.DEFAULT_CHART}" selected' in response.text


def test_results_honors_valid_chart(client: TestClient, plan_id: int) -> None:
    chosen = web_charts.PORTFOLIO

    response = client.get(f"{RESULTS}?plan={plan_id}&chart={chosen}")

    assert response.status_code == 200
    assert f'value="{chosen}" selected' in response.text


def test_results_caches_simulation_until_plan_changes(
    client: TestClient, plan_id: int, monkeypatch
) -> None:
    call_count = _count_run_simulation(monkeypatch)

    first = client.get(f"{RESULTS}?plan={plan_id}&chart={web_charts.DEFAULT_CHART}")
    second = client.get(f"{RESULTS}?plan={plan_id}&chart={web_charts.PORTFOLIO}")

    assert first.status_code == 200
    assert second.status_code == 200
    assert call_count["n"] == 1
    assert first.text != second.text
    assert f'value="{web_charts.DEFAULT_CHART}" selected' in first.text
    assert f'value="{web_charts.PORTFOLIO}" selected' in second.text

    updated_balance = Decimal("750000")
    patch_response = client.patch(
        f"{PLAN_PORTFOLIO}?plan={plan_id}",
        data={CURRENT_SAVINGS_BALANCE: str(updated_balance)},
    )
    assert patch_response.status_code == 200

    after_edit = client.get(f"{RESULTS}?plan={plan_id}")
    assert after_edit.status_code == 200
    assert call_count["n"] == 2


def test_results_reruns_simulation_after_settings_key_change(
    client: TestClient, plan_id: int, monkeypatch
) -> None:
    call_count = _count_run_simulation(monkeypatch)

    warm = client.get(f"{RESULTS}?plan={plan_id}")
    assert warm.status_code == 200
    assert call_count["n"] == 1

    new_fred_key = "fred-after-cache-warm"
    patch_response = client.patch(
        f"{PLAN_SETTINGS}?plan={plan_id}",
        data={FRED_API_KEY: new_fred_key},
    )
    assert patch_response.status_code == 200

    after_key_change = client.get(f"{RESULTS}?plan={plan_id}")
    assert after_key_change.status_code == 200
    assert call_count["n"] == 2

    same_key_again = client.get(
        f"{RESULTS}?plan={plan_id}&chart={web_charts.PORTFOLIO}"
    )
    assert same_key_again.status_code == 200
    assert call_count["n"] == 2


def test_home_and_results_share_simulation_cache(
    client: TestClient, plan_id: int, monkeypatch
) -> None:
    call_count = _count_run_simulation(monkeypatch)

    home = client.get(f"{HOME}?plan={plan_id}")
    results = client.get(f"{RESULTS}?plan={plan_id}&chart={web_charts.PORTFOLIO}")

    assert home.status_code == 200
    assert results.status_code == 200
    assert call_count["n"] == 1


def test_results_shows_message_when_simulation_fails(
    client: TestClient, plan_id: int, monkeypatch, caplog
) -> None:
    import logging
    import sys

    app_module = sys.modules["web.simulation_cache"]
    failure_detail = "engine exploded"

    def boom_run_simulation(plan, **kwargs):
        raise RuntimeError(failure_detail)

    monkeypatch.setattr(app_module, "run_simulation", boom_run_simulation)

    with caplog.at_level(logging.ERROR, logger="web.simulation_cache"):
        response = client.get(f"{RESULTS}?plan={plan_id}&chart={web_charts.PORTFOLIO}")

    assert response.status_code == 200
    assert _SIMULATION_FAILURE_MESSAGE in response.text
    assert failure_detail not in response.text
    assert 'id="chart-config"' not in response.text
    assert 'id="results-chart"' not in response.text
    assert 'id="chart-select"' in response.text
    assert f'value="{web_charts.PORTFOLIO}" selected' in response.text
    assert any(
        record.exc_info is not None and "plan_id" in record.getMessage()
        for record in caplog.records
    )


def test_home_shows_simulation_failure_in_results_panel(
    client: TestClient, plan_id: int, monkeypatch
) -> None:
    import sys

    app_module = sys.modules["web.simulation_cache"]
    failure_detail = "preprocess broke"

    def boom_run_simulation(plan, **kwargs):
        raise RuntimeError(failure_detail)

    monkeypatch.setattr(app_module, "run_simulation", boom_run_simulation)

    response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert HOUSEHOLD_TITLE in response.text
    assert _SIMULATION_FAILURE_MESSAGE in response.text
    assert failure_detail not in response.text
    assert 'id="chart-config"' not in response.text
    assert_section_open(response.text, "editor-market-assumptions")
    assert_section_closed(response.text, "editor-household")


def test_home_results_panel_reads_chart_from_select(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert 'id="results-panel"' in response.text
    assert "hx-vals=" in response.text
    assert "chart-select" in response.text
    assert "results-meta" not in response.text


def _assert_assumptions_failure(body: str, caplog) -> None:
    assert _ASSUMPTIONS_FAILURE_MESSAGE in body
    assert _SIMULATION_FAILURE_MESSAGE not in body
    assert UNAVAILABLE_MESSAGE in body
    assert 'class="resolved-assumptions"' not in body
    assert any(
        record.name == "web.app"
        and record.exc_info is not None
        and "plan_id" in record.getMessage()
        for record in caplog.records
    )


def test_market_assumptions_editor_does_not_run_simulation(
    client: TestClient, plan_id: int, monkeypatch
) -> None:
    import sys

    stub = sys.modules["simulation.stub"]
    preprocess_module = sys.modules["simulation.preprocess"]

    def boom(*args, **kwargs):
        raise AssertionError("simulation pipeline must not run")

    monkeypatch.setattr(stub, "simulate_monthly", boom)
    monkeypatch.setattr(stub, "build_return_paths", boom)
    monkeypatch.setattr(preprocess_module, "build_monthly_cashflows", boom)
    monkeypatch.setattr(preprocess_module, "Timeline", boom)

    response = client.get(f"{EDITOR_MARKET_ASSUMPTIONS}?plan={plan_id}")

    body = response.text
    assert response.status_code == 200
    assert _ASSUMPTIONS_FAILURE_MESSAGE not in body
    assert _SIMULATION_FAILURE_MESSAGE not in body
    assert UNAVAILABLE_MESSAGE not in body
    assert "Inflation source:" in body


def test_market_assumptions_editor_ignores_configured_api_keys(
    client: TestClient, plan_id: int, db_path, monkeypatch
) -> None:
    SettingsRepository(db_path=db_path).save(
        AppSettings(fred_api_key="fred-secret", eod_api_key="eod-secret")
    )
    captured: dict = {}
    real_resolver = simulation_assumptions.resolve_assumptions

    def spy_resolver(plan, **kwargs):
        captured.update(kwargs)
        return real_resolver(plan, **kwargs)

    monkeypatch.setattr(simulation_assumptions, "resolve_assumptions", spy_resolver)

    response = client.get(f"{EDITOR_MARKET_ASSUMPTIONS}?plan={plan_id}")

    body = response.text
    assert response.status_code == 200
    assert UNAVAILABLE_MESSAGE not in body
    assert "Inflation source:" in body
    assert captured.get("allow_refresh") is False
    assert "fred_api_key" not in captured
    assert "eod_api_key" not in captured


def test_market_assumptions_editor_shows_failure_message_when_resolution_fails(
    client: TestClient, plan_id: int, monkeypatch, caplog
) -> None:
    import logging

    resolver_detail = "resolver exploded"

    def boom(plan, **kwargs):
        raise RuntimeError(resolver_detail)

    monkeypatch.setattr(simulation_assumptions, "resolve_assumptions", boom)

    with caplog.at_level(logging.ERROR, logger="web.app"):
        response = client.get(f"{EDITOR_MARKET_ASSUMPTIONS}?plan={plan_id}")

    body = response.text
    assert response.status_code == 200
    assert resolver_detail not in body
    _assert_assumptions_failure(body, caplog)


def test_market_assumptions_editor_shows_failure_for_non_compounding_returns(
    client: TestClient, repo: PlanRepository, plan_id: int, caplog
) -> None:
    import logging

    plan = repo.get_by_id(plan_id)
    assert plan is not None
    plan.planning_returns = PlanningReturnsConfig(
        preset="custom",
        custom_stocks_base="historical",
        custom_bonds_base="historical",
        custom_stocks_delta=Decimal("-10"),
    )
    repo.save(plan_id, plan)

    with caplog.at_level(logging.ERROR, logger="web.app"):
        response = client.get(f"{EDITOR_MARKET_ASSUMPTIONS}?plan={plan_id}")

    body = response.text
    assert response.status_code == 200
    _assert_assumptions_failure(body, caplog)
    assert any(
        record.exc_info is not None
        and isinstance(record.exc_info[1], ValueError)
        and "total loss" in str(record.exc_info[1])
        for record in caplog.records
    )


def test_market_assumptions_editor_shows_failure_for_non_compounding_inflation(
    client: TestClient, repo: PlanRepository, plan_id: int, caplog
) -> None:
    import logging

    plan = repo.get_by_id(plan_id)
    assert plan is not None
    plan.inflation = InflationConfig(
        mode="manual",
        manual_annual_rate=Decimal("-1.5"),
    )
    repo.save(plan_id, plan)

    with caplog.at_level(logging.ERROR, logger="web.app"):
        response = client.get(f"{EDITOR_MARKET_ASSUMPTIONS}?plan={plan_id}")

    body = response.text
    assert response.status_code == 200
    _assert_assumptions_failure(body, caplog)
    assert any(
        record.exc_info is not None
        and isinstance(record.exc_info[1], ValueError)
        and "deflation" in str(record.exc_info[1])
        for record in caplog.records
    )


def test_market_assumptions_editor_matches_full_simulation_summary(
    client: TestClient, plan_id: int, monkeypatch
) -> None:
    import sys

    frozen = date(2026, 1, 2)

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return frozen

    monkeypatch.setattr("simulation.market_inputs.date", FrozenDate)
    monkeypatch.setattr("web.simulation_cache.date", FrozenDate)

    treasury = sys.modules["simulation.market_data.treasury"]
    # /results runs the simulation with allow_refresh=True, and Treasury
    # refreshes without an API key. Disable staleness so both routes read the
    # same files and the comparison cannot race a live fetch. Both requests
    # also read the real market cache; a concurrent refresh script could still
    # change files between them.
    monkeypatch.setattr(treasury, "is_cache_stale", lambda **kwargs: False)

    editor = client.get(f"{EDITOR_MARKET_ASSUMPTIONS}?plan={plan_id}")
    results = client.get(f"{RESULTS}?plan={plan_id}")

    marker = 'id="resolved-assumptions-summary"'

    def summary(html: str) -> str:
        return html.split(marker, 1)[1].split(">", 1)[1].split("</div>", 1)[0].strip()

    assert editor.status_code == 200
    assert results.status_code == 200
    assert editor.text.count(marker) == 1
    assert results.text.count(marker) == 1
    assert 'class="resolved-assumptions"' in editor.text
    assert summary(editor.text) == summary(results.text)


def test_create_plan_redirects_to_new_plan(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    response = client.post(PLAN_CREATE, follow_redirects=False)

    assert response.status_code == 302
    new_summaries = repo.list()
    assert len(new_summaries) == 2
    new_id = max(s.id for s in new_summaries)
    assert response.headers["location"] == f"{HOME}?plan={new_id}"


def test_create_plan_sets_default_when_unset(client: TestClient, db_path) -> None:
    plans = PlanRepository(db_path=db_path)
    settings = SettingsRepository(db_path=db_path)
    assert plans.list() == []
    assert settings.get().default_plan_id is None

    response = client.post(PLAN_CREATE, follow_redirects=False)

    assert response.status_code == 302
    summaries = plans.list()
    assert len(summaries) == 1
    new_id = summaries[0].id
    assert settings.get().default_plan_id == new_id
    assert response.headers["location"] == f"{HOME}?plan={new_id}"


def test_duplicate_plan_redirects_to_copy(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    source = repo.get_by_id(plan_id)
    assert source is not None
    expected_balance = Decimal("123456")
    source.portfolio.current_savings_balance = expected_balance
    repo.save(plan_id, source)
    expected_copy_name = copy_plan_name(
        original_name=source.name, existing=[source.name]
    )

    response = client.post(
        PLAN_DUPLICATE.format(plan_id=plan_id),
        follow_redirects=False,
    )

    assert response.status_code == 302
    new_id = max(s.id for s in repo.list())
    assert new_id != plan_id
    assert response.headers["location"] == f"{HOME}?plan={new_id}"
    copied = repo.get_by_id(new_id)
    assert copied is not None
    assert copied.name == expected_copy_name
    assert copied.portfolio.current_savings_balance == expected_balance


def test_rename_plan_updates_name(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    expected_name = "Renamed"

    response = client.post(
        PLAN_RENAME.format(plan_id=plan_id),
        data={PLAN_NAME: expected_name},
        follow_redirects=False,
    )

    assert response.status_code == 302
    loaded = repo.get_by_id(plan_id)
    assert loaded is not None
    assert loaded.name == expected_name


def test_rename_plan_with_blank_name_returns_400(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    original_plan = repo.get_by_id(plan_id)
    assert original_plan is not None
    original_name = original_plan.name

    response = client.post(
        PLAN_RENAME.format(plan_id=plan_id),
        data={PLAN_NAME: "   "},
    )

    assert response.status_code == 400
    loaded = repo.get_by_id(plan_id)
    assert loaded is not None
    assert loaded.name == original_name


def test_set_default_updates_settings(
    client: TestClient, plan_id: int, db_path, repo: PlanRepository
) -> None:
    settings = SettingsRepository(db_path=db_path)
    second_name = "Second"
    second_id, _ = repo.create(name=second_name)

    response = client.post(
        PLAN_SET_DEFAULT.format(plan_id=second_id),
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert settings.get().default_plan_id == second_id
    assert plan_id != second_id


def test_delete_plan_reassigns_default_when_needed(
    client: TestClient, plan_id: int, db_path, repo: PlanRepository
) -> None:
    settings_repo = SettingsRepository(db_path=db_path)
    second_name = "Second"
    second_id, _ = repo.create(name=second_name)
    settings_repo.save(
        settings_repo.get().model_copy(update={"default_plan_id": second_id})
    )

    response = client.post(
        PLAN_DELETE.format(plan_id=second_id),
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert repo.get_by_id(second_id) is None
    assert settings_repo.get().default_plan_id == plan_id
    assert response.headers["location"] == f"{HOME}?plan={plan_id}"


def test_delete_plan_redirects_to_real_id_when_default_is_none(
    client: TestClient, plan_id: int, db_path, repo: PlanRepository
) -> None:
    settings_repo = SettingsRepository(db_path=db_path)
    second_name = "Second"
    second_id, _ = repo.create(name=second_name)
    settings_repo.save(settings_repo.get().model_copy(update={"default_plan_id": None}))

    response = client.post(
        PLAN_DELETE.format(plan_id=second_id),
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert repo.get_by_id(second_id) is None
    assert settings_repo.get().default_plan_id == plan_id
    assert response.headers["location"] == f"{HOME}?plan={plan_id}"


def test_delete_last_plan_rejected(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    response = client.post(PLAN_DELETE.format(plan_id=plan_id))

    assert response.status_code == 400
    assert len(repo.list()) == 1


def test_delete_last_loadable_rejected_when_corrupt_sibling_exists(
    client: TestClient, plan_id: int, db_path, repo: PlanRepository
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO plans (name, data) VALUES (?, ?)",
            ("Corrupt", "{not-valid-plan-json"),
        )
        conn.commit()
    finally:
        conn.close()

    response = client.post(PLAN_DELETE.format(plan_id=plan_id))

    assert response.status_code == 400
    assert repo.get_by_id(plan_id) is not None
    assert len(repo.list()) == 2


def test_delete_sibling_keeps_active_plan(
    client: TestClient, plan_id: int, db_path, repo: PlanRepository
) -> None:
    settings = SettingsRepository(db_path=db_path)
    sibling_id, _ = repo.create(name="Sibling")
    other_id, _ = repo.create(name="Other")
    settings.save(settings.get().model_copy(update={"default_plan_id": other_id}))

    response = client.post(
        PLAN_DELETE.format(plan_id=sibling_id),
        data={RETURN_PLAN: str(plan_id)},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert repo.get_by_id(sibling_id) is None
    assert response.headers["location"] == f"{HOME}?plan={plan_id}"


def test_delete_unknown_plan_returns_404(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    before = repo.list()

    response = client.post(PLAN_DELETE.format(plan_id=999_999))

    assert response.status_code == 404
    assert repo.list() == before


def test_results_without_plan_returns_404(client: TestClient, plan_id: int) -> None:
    response = client.get(RESULTS)

    assert response.status_code == 404


def test_patch_portfolio_without_plan_returns_404(
    client: TestClient, plan_id: int
) -> None:
    response = client.patch(
        PLAN_PORTFOLIO,
        data={CURRENT_SAVINGS_BALANCE: "1000"},
    )

    assert response.status_code == 404


def test_delete_unparseable_plan_succeeds_without_loading_json(
    client: TestClient, plan_id: int, db_path, repo: PlanRepository
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO plans (name, data) VALUES (?, ?)",
            ("Corrupt", "{not-valid-plan-json"),
        )
        conn.commit()
        corrupt_id = cur.lastrowid
    finally:
        conn.close()
    assert corrupt_id is not None

    response = client.post(
        PLAN_DELETE.format(plan_id=corrupt_id),
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert repo.get_by_id(corrupt_id) is None
    assert repo.exists(plan_id)
    assert response.headers["location"] == f"{HOME}?plan={plan_id}"


def test_home_delete_form_requires_confirm(
    client: TestClient, plan_id: int, repo: PlanRepository
) -> None:
    repo.create(name="Second")

    response = client.get(f"{HOME}?plan={plan_id}")

    assert response.status_code == 200
    assert 'onsubmit="return confirm(' in response.text
    assert PLAN_DELETE.format(plan_id=plan_id) in response.text
