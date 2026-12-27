from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlsplit

from core.repository import PlanRepository
from core.social_security import AnnualEarnings
from fastapi.testclient import TestClient
from web.app import MAX_STATEMENT_BYTES
from web.forms import CLAIM_AGE_MONTHS, CLAIM_AGE_YEARS, SS_EARNINGS_FILE
from web.routes import (
    EDITOR_SOCIAL_SECURITY,
    PLAN_SOCIAL_SECURITY,
    PLAN_SS_EARNINGS,
)
from web.sections import SOCIAL_SECURITY_TITLE

from .row_helpers import parse_fragment
from .section_helpers import assert_section_closed, assert_section_open


def _statement_xml(years: list[int]) -> str:
    rows = "\n".join(
        f'    <osss:Earnings startYear="{year}" endYear="{year}">'
        f"<osss:FicaEarnings>50000</osss:FicaEarnings></osss:Earnings>"
        for year in years
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<osss:OnlineSocialSecurityStatementData "
        'xmlns:osss="http://ssa.gov/osss/schemas/2.0">\n'
        "  <osss:EarningsRecord>\n"
        f"{rows}\n"
        "  </osss:EarningsRecord>\n"
        "</osss:OnlineSocialSecurityStatementData>\n"
    )


def test_patch_claim_age_persists_total_months_and_keeps_earnings(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    kept_year = 2019
    seeded.household.person1.social_security.earnings_record = [
        AnnualEarnings(year=kept_year, fica_earnings=Decimal("40000"))
    ]
    repo.save(plan_id, seeded)
    claim_years = 65
    claim_months = 6

    response = client.patch(
        f"{PLAN_SOCIAL_SECURITY}?plan={plan_id}&person=person1",
        data={CLAIM_AGE_YEARS: str(claim_years), CLAIM_AGE_MONTHS: str(claim_months)},
    )

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    config = after.household.person1.social_security
    assert config.claim_age_months == claim_years * 12 + claim_months
    assert config.earnings_record[0].year == kept_year


def test_upload_statement_replaces_earnings_and_triggers_refresh(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_years = [2020, 2023]

    response = client.post(
        f"{PLAN_SS_EARNINGS}?plan={plan_id}&person=person1",
        files={
            SS_EARNINGS_FILE: (
                "statement.xml",
                _statement_xml(expected_years),
                "text/xml",
            )
        },
    )

    assert response.status_code == 200
    assert_section_open(response.text, "editor-social-security")
    assert response.headers.get("HX-Trigger") == "planUpdated"
    after = repo.get_by_id(plan_id)
    assert after is not None
    years = [e.year for e in after.household.person1.social_security.earnings_record]
    assert years == expected_years


def _seed_earnings(repo: PlanRepository, plan_id: int) -> list[AnnualEarnings]:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    record = [AnnualEarnings(year=2019, fica_earnings=Decimal("40000"))]
    seeded.household.person1.social_security.earnings_record = record
    repo.save(plan_id, seeded)
    return record


def test_upload_invalid_xml_rerenders_error_without_changing_earnings(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded_record = _seed_earnings(repo, plan_id)

    response = client.post(
        f"{PLAN_SS_EARNINGS}?plan={plan_id}&person=person1",
        files={SS_EARNINGS_FILE: ("bad.xml", "<not-valid", "text/xml")},
    )

    # htmx only swaps 2xx responses, so the error has to come back as a
    # renderable partial rather than an error status the shell dumps as text.
    assert response.status_code == 200
    assert_section_open(response.text, "editor-social-security")
    assert 'class="form-error"' in response.text
    assert 'role="alert"' in response.text
    assert response.headers.get("HX-Trigger") is None
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.social_security.earnings_record == seeded_record


def test_upload_oversized_statement_is_rejected_without_changing_earnings(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded_record = _seed_earnings(repo, plan_id)
    too_large = "x" * (MAX_STATEMENT_BYTES + 1)

    response = client.post(
        f"{PLAN_SS_EARNINGS}?plan={plan_id}&person=person1",
        files={SS_EARNINGS_FILE: ("huge.xml", too_large, "text/xml")},
    )

    assert response.status_code == 200
    assert_section_open(response.text, "editor-social-security")
    assert 'class="form-error"' in response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.social_security.earnings_record == seeded_record


def test_editor_social_security_help_tooltips_and_exemptions(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_SOCIAL_SECURITY}?plan={plan_id}")
    body = unescape(response.text)

    assert response.status_code == 200
    assert 'aria-label="Help for Claim age (years)"' in body
    assert (
        "Age you start Social Security benefits (62 to 70). Starting before "
        "full retirement age (67) reduces the monthly benefit; delaying past 67 "
        "increases it up to age 70." in body
    )
    assert 'aria-label="Help for Upload ss.gov statement XML"' in body
    assert (
        "Import your SSA Statement of Earnings XML to fill historical FICA "
        "earnings. The statement is parsed locally and replaces the stored "
        "earnings record for this person." in body
    )
    assert 'aria-label="Help for + months"' not in body


def test_editor_social_security_get_renders_section(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{EDITOR_SOCIAL_SECURITY}?plan={plan_id}")

    assert response.status_code == 200
    assert SOCIAL_SECURITY_TITLE in response.text


def test_editor_social_security_get_is_closed_by_default(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_SOCIAL_SECURITY}?plan={plan_id}")

    assert response.status_code == 200
    assert_section_closed(response.text, "editor-social-security")


def test_editor_social_security_claim_age_fields_share_one_row(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_SOCIAL_SECURITY}?plan={plan_id}")

    assert response.status_code == 200
    root = parse_fragment(response.text)
    person_blocks = [
        node
        for node in root.descendants()
        if node.tag == "div" and "ss-person" in node.classes()
    ]
    claim_forms = []
    claim_persons: list[str] = []
    for node in root.descendants():
        if node.tag != "form":
            continue
        patch_url = urlsplit(node.attrs.get("hx-patch", ""))
        if patch_url.path != PLAN_SOCIAL_SECURITY:
            continue
        query = parse_qs(patch_url.query)
        persons = query.get("person", [])
        assert query.get("plan") == [str(plan_id)]
        assert len(persons) == 1
        claim_forms.append(node)
        claim_persons.append(persons[0])
    assert claim_forms
    assert len(claim_forms) == len(person_blocks)
    assert len(set(claim_persons)) == len(claim_forms)
    for form in claim_forms:
        row_blocks = [
            child
            for child in form.children
            if child.tag == "div" and "field-row" in child.classes()
        ]
        assert len(row_blocks) == 1
        row = row_blocks[0]
        assert len(row.children) == 2
        years_field, months_field = row.children
        assert years_field.tag == "div"
        assert "field-with-help" in years_field.classes()
        assert months_field.tag == "label"
        years_labels = [
            node for node in years_field.descendants() if node.tag == "label"
        ]
        assert len(years_labels) == 1
        years_inputs = [
            node
            for node in years_labels[0].descendants()
            if node.tag == "input" and node.attrs.get("name") == CLAIM_AGE_YEARS
        ]
        assert len(years_inputs) == 1
        months_inputs = [
            node
            for node in months_field.descendants()
            if node.tag == "input" and node.attrs.get("name") == CLAIM_AGE_MONTHS
        ]
        assert len(months_inputs) == 1
        years_help_tips = [
            node
            for node in years_field.descendants()
            if node.tag == "summary"
            and node.attrs.get("aria-label") == "Help for Claim age (years)"
        ]
        assert len(years_help_tips) == 1
        assert not [
            node
            for node in months_field.descendants()
            if node.tag == "details" and "help-tip" in node.classes()
        ]
