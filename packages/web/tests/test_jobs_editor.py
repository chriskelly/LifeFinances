import re
from decimal import Decimal
from html import unescape

from core.job import AgeFactor, FormulaPension, Job, SabbaticalWindow
from core.repository import PlanRepository
from core.streams import CalendarMonthBoundary, PersonAgeBoundary
from domain.statutory.pension import (
    CALSTRS_2_AT_62_AGE_FACTORS,
    age_factors_from_statutory,
)
from fastapi.testclient import TestClient
from markupsafe import escape
from web.currency import INVALID_CURRENCY_MESSAGE, format_usd
from web.forms import (
    INVALID_AGE_FACTOR_TABLE_MESSAGE,
    INVALID_AVERAGING_MONTHS_MESSAGE,
)
from web.percent import format_percent
from web.routes import EDITOR_JOBS, PLAN_JOBS
from web.sections import JOBS_TITLE

from web import forms

from .row_helpers import (
    Node,
    assert_row_collapsed,
    assert_row_templates,
    assert_sabbatical_rows_nested_in_job,
    input_attrs,
    rendered_rows,
    row_summary_labels,
    template_rows,
)


def test_patch_jobs_adds_job_to_person1(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_label = "Engineer"
    expected_income = "150000"
    data = {
        "jobs[0].label": expected_label,
        "jobs[0].annual_income": expected_income,
        "jobs[0].annual_raise": "0",
        "jobs[0].social_security_eligible": "on",
        "jobs[0].start_kind": "now",
        "jobs[0].end_kind": "none",
    }

    response = client.patch(f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    jobs = after.household.person1.jobs
    assert [j.label for j in jobs] == [expected_label]
    assert jobs[0].annual_income == Decimal(expected_income)


def test_patch_jobs_stores_whitespace_label_as_none(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data={
            "jobs[0].label": "   ",
            "jobs[0].annual_income": "150000",
            "jobs[0].annual_raise": "0",
            "jobs[0].social_security_eligible": "on",
            "jobs[0].start_kind": "now",
            "jobs[0].end_kind": "none",
        },
    )

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].label is None


def test_patch_jobs_blank_annual_income_returns_422(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_income = Decimal("150000")
    job_start = CalendarMonthBoundary(year=2010, month=1)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(annual_income=expected_income, start=job_start)
    ]
    repo.save(plan_id, seeded)
    invalid_income = ""

    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data={
            "jobs[0].annual_income": invalid_income,
            "jobs[0].start_kind": "now",
            "jobs[0].end_kind": "none",
        },
    )

    assert response.status_code == 422
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].annual_income == expected_income


def test_patch_jobs_oversized_annual_income_returns_422_without_changing(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_income = Decimal("150000")
    job_start = CalendarMonthBoundary(year=2010, month=1)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(annual_income=expected_income, start=job_start)
    ]
    repo.save(plan_id, seeded)

    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data={
            "jobs[0].annual_income": "1e30",
            "jobs[0].start_kind": "now",
            "jobs[0].end_kind": "none",
        },
    )

    assert response.status_code == 422
    assert INVALID_CURRENCY_MESSAGE in response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].annual_income == expected_income


def test_patch_jobs_empty_form_clears_jobs(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    job_start = CalendarMonthBoundary(year=2010, month=1)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(annual_income=Decimal("100000"), start=job_start)
    ]
    repo.save(plan_id, seeded)

    response = client.patch(f"{PLAN_JOBS}?plan={plan_id}&person=person1", data={})

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs == []


def test_patch_jobs_sparse_indices_attribute_nested_sabbaticals_to_correct_job(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    # Mimics mint-max+1 after removing a middle job: gaps in job and sabbatical
    # indices must not misattribute nested rows.
    first_label = "Kept job"
    second_label = "Later job"
    sab_fraction = "25%"
    data = {
        "jobs[0].label": first_label,
        "jobs[0].annual_income": "100000",
        "jobs[0].start_kind": "now",
        "jobs[0].end_kind": "none",
        "jobs[2].label": second_label,
        "jobs[2].annual_income": "120000",
        "jobs[2].start_kind": "now",
        "jobs[2].end_kind": "none",
        "jobs[2].sabbaticals[5].start_kind": "calendar_month",
        "jobs[2].sabbaticals[5].start_year": "2030",
        "jobs[2].sabbaticals[5].start_month": "1",
        "jobs[2].sabbaticals[5].end_kind": "calendar_month",
        "jobs[2].sabbaticals[5].end_year": "2030",
        "jobs[2].sabbaticals[5].end_month": "6",
        "jobs[2].sabbaticals[5].remaining_fraction": sab_fraction,
    }

    response = client.patch(f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    jobs = after.household.person1.jobs
    assert [j.label for j in jobs] == [first_label, second_label]
    assert jobs[0].sabbaticals == []
    assert len(jobs[1].sabbaticals) == 1
    assert jobs[1].sabbaticals[0].remaining_fraction == Decimal("0.25")


def _calstrs_job_form_data(*, end_kind: str) -> dict[str, str]:
    return {
        "jobs[0].annual_income": "100000",
        "jobs[0].start_kind": "now",
        "jobs[0].end_kind": end_kind,
        "jobs[0].end_person": "person1",
        "jobs[0].pension": forms.PENSION_CALSTRS_2_AT_62,
        "jobs[0].pension_service_start_kind": "calendar_month",
        "jobs[0].pension_service_start_year": "2015",
        "jobs[0].pension_service_start_month": "8",
        "jobs[0].pension_claim_kind": "person_age",
        "jobs[0].pension_claim_person": "person1",
        "jobs[0].pension_claim_age_years": "62",
        "jobs[0].pension_claim_age_months": "0",
    }


def test_patch_jobs_attaches_calstrs_pension(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_table = age_factors_from_statutory(CALSTRS_2_AT_62_AGE_FACTORS)

    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data=_calstrs_job_form_data(end_kind="person_max_age"),
    )

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    pension = after.household.person1.jobs[0].pension
    assert pension is not None
    assert pension.age_factor_table == expected_table


def test_patch_jobs_rejects_pension_without_a_job_end(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data=_calstrs_job_form_data(end_kind="none"),
    )

    assert response.status_code == 422
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs == []


def test_editor_jobs_help_tooltips_and_pension_link(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")
    body = unescape(response.text)

    assert response.status_code == 200
    expected_copy = (
        "Gross annual pay in today's dollars before taxes. It grows by the "
        "annual raise while the job is active.",
        "Expected annual raise above inflation while this job is active. Enter "
        "0% for flat real pay.",
        "Whether this job's earnings count toward Social Security benefits and "
        "the Social Security wage base. Uncheck for work not covered by Social "
        "Security.",
        "Optional pension formula for this job. CalSTRS 2% at 62 uses "
        "California's statutory age factors; other pension types are not editable "
        "yet.",
        "Share of the job's pay that continues during the sabbatical (100% = "
        "fully paid leave, 0% = unpaid leave). It also reduces pension service "
        "credit by the unpaid share.",
        "Date pension service credit begins. Credit runs from this date to the "
        "job's end, minus unpaid sabbatical time.",
        "Age or date when the pension benefit starts. The age at claim selects "
        "the age factor for defined-benefit formulas.",
        "Number of months of final salary averaged to set final compensation for "
        "the pension formula. CalSTRS uses 36 months.",
        "How much you trust the pension (100% = full calculated benefit). Scales "
        "your benefit by this amount. Lower it to stress-test pension funding "
        "risk.",
        "Annual increase above inflation in the pension benefit after payments "
        "start. Enter 0% for a benefit that only increases by inflation.",
    )
    for label in (
        "Annual income",
        "Annual raise (above inflation)",
        "Social Security eligible",
        "Remaining fraction",
        forms.PENSION_LABEL,
        "Service start",
        "Claim",
        "Averaging months",
        "Trust factor",
        "Benefit real growth",
    ):
        assert f'aria-label="Help for {label}"' in body
    for copy in expected_copy:
        assert copy in body

    link_token = f'href="{forms.PENSION_REQUEST_ISSUE_URL}"'
    assert link_token in body
    assert body.count(f'aria-label="Help for {forms.PENSION_LABEL}"') == body.count(
        link_token
    )
    for match in re.finditer(re.escape(link_token), body):
        tip_start = body.rindex('<details class="help-tip"', 0, match.start())
        bubble_start = body.index('<div class="help-tip-bubble">', tip_start)
        details_end = body.index("</details>", tip_start)
        assert tip_start < bubble_start < match.start() < details_end
        link = body[match.start() : details_end]
        assert forms.PENSION_REQUEST_LINK_TEXT in link
        assert forms.PENSION_REQUEST_LINK_TITLE in link
        assert 'target="_blank"' in link
        assert 'rel="noopener"' in link

    for exempt in ("Label", "Start", "End"):
        assert f'aria-label="Help for {exempt}"' not in body


def test_editor_jobs_pension_dropdown_defaults_to_none(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert forms.PENSION_LABEL in response.text
    assert f'value="{forms.PENSION_NONE}"' in response.text
    assert f">{forms.PENSION_NONE_LABEL}</option>" in response.text
    assert f'value="{forms.PENSION_CALSTRS_2_AT_62}"' in response.text
    assert f">{forms.PENSION_CALSTRS_2_AT_62_LABEL}</option>" in response.text


def test_editor_jobs_hides_legacy_annual_tax_deferred(
    client: TestClient, plan_id: int
) -> None:
    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert "annual_tax_deferred" not in response.text
    assert "Annual tax-deferred" not in response.text


def test_patch_jobs_ignores_legacy_annual_tax_deferred_and_keeps_contribution(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    expected_income = Decimal("120000")
    job_start = CalendarMonthBoundary(year=2020, month=1)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Engineer",
            annual_income=expected_income,
            annual_tax_deferred=Decimal("5000"),
            start=job_start,
        )
    ]
    repo.save(plan_id, seeded)
    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data={
            "jobs[0].label": "Engineer",
            "jobs[0].annual_income": "120000",
            "jobs[0].annual_tax_deferred": "9999",
            "jobs[0].start_kind": "calendar_month",
            "jobs[0].start_year": "2020",
            "jobs[0].start_month": "1",
            "jobs[0].end_kind": "none",
            "jobs[0].social_security_eligible": "on",
        },
    )

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].annual_tax_deferred == Decimal(0)
    assert len(after.portfolio.contributions) == 1
    migrated = after.portfolio.contributions[0]
    assert migrated.label == "Engineer"
    assert migrated.annual_amount == Decimal("5000")
    assert migrated.funding == "payroll"
    assert migrated.destination_type == "traditional_401k"


def test_editor_jobs_renders_collapsible_job_and_sabbatical_rows(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Engineer",
            annual_income=Decimal("150000"),
            start=CalendarMonthBoundary(year=2020, month=1),
            sabbaticals=[
                SabbaticalWindow(
                    start=CalendarMonthBoundary(year=2027, month=1),
                    end=CalendarMonthBoundary(year=2027, month=7),
                    remaining_fraction=Decimal("0.5"),
                )
            ],
        ),
        Job(
            label="   ",
            annual_income=Decimal("90000"),
            start=CalendarMonthBoundary(year=2021, month=1),
        ),
    ]
    repo.save(plan_id, seeded)

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")
    body = response.text
    labels = row_summary_labels(body)

    assert response.status_code == 200
    assert labels == ["Engineer", "Sabbatical", "Untitled job"]
    assert len(rendered_rows(body, "job-row")) == 2
    assert len(rendered_rows(body, "sabbatical-row")) == 1
    assert_row_collapsed(body, "job-row")
    assert_row_collapsed(body, "sabbatical-row")
    assert_sabbatical_rows_nested_in_job(body)
    assert_row_templates(
        body,
        prefix="jobs",
        row_class="job-row",
        empty_label="Untitled job",
        summary_label="Untitled job",
    )
    assert_row_templates(
        body,
        prefix="sabbaticals",
        row_class="sabbatical-row",
        empty_label=None,
        summary_label="Sabbatical",
    )
    assert "data-summary-source" in input_attrs(body, "jobs[0].label")


def test_editor_jobs_shows_custom_pension_when_table_is_not_calstrs(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    custom_table = [AgeFactor(age_months=60 * 12, factor=Decimal("0.015"))]
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            annual_income=Decimal("100000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=CalendarMonthBoundary(year=2040, month=1),
            pension=FormulaPension(
                service_start=CalendarMonthBoundary(year=2010, month=1),
                claim=PersonAgeBoundary(person="person1", age_months=60 * 12),
                age_factor_table=custom_table,
            ),
        )
    ]
    repo.save(plan_id, seeded)

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert f'value="{forms.PENSION_CUSTOM}"' in response.text
    assert forms.PENSION_CUSTOM_LABEL in response.text
    assert 'data-pension-is-custom="true"' in response.text
    assert "data-pension-select" in response.text
    assert "data-remove-row" in response.text


def test_patch_jobs_preserves_custom_age_factor_table_when_custom_selected(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    custom_table = [AgeFactor(age_months=60 * 12, factor=Decimal("0.015"))]
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Teacher",
            annual_income=Decimal("100000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=CalendarMonthBoundary(year=2040, month=1),
            pension=FormulaPension(
                service_start=CalendarMonthBoundary(year=2010, month=1),
                claim=PersonAgeBoundary(person="person1", age_months=60 * 12),
                age_factor_table=custom_table,
            ),
        )
    ]
    repo.save(plan_id, seeded)
    data = {
        f"jobs[0].{forms.EXISTING_INDEX}": "0",
        "jobs[0].label": "Teacher",
        "jobs[0].annual_income": "100000",
        "jobs[0].start_kind": "calendar_month",
        "jobs[0].start_year": "2010",
        "jobs[0].start_month": "1",
        "jobs[0].end_kind": "calendar_month",
        "jobs[0].end_year": "2040",
        "jobs[0].end_month": "1",
        "jobs[0].pension": forms.PENSION_CUSTOM,
        f"jobs[0].{forms.PENSION_AGE_FACTOR_TABLE}": forms.encode_age_factor_table(
            custom_table
        ),
        "jobs[0].pension_service_start_kind": "calendar_month",
        "jobs[0].pension_service_start_year": "2010",
        "jobs[0].pension_service_start_month": "1",
        "jobs[0].pension_claim_kind": "person_age",
        "jobs[0].pension_claim_person": "person1",
        "jobs[0].pension_claim_age_years": "60",
        "jobs[0].pension_claim_age_months": "0",
    }

    response = client.patch(f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    pension = after.household.person1.jobs[0].pension
    assert pension is not None
    assert pension.age_factor_table == custom_table


def test_patch_jobs_preserves_custom_pension_when_existing_index_is_stale(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    # Mimics hx-swap=none after deleting an earlier job: the remaining custom
    # row still posts the pre-delete existing_index, which is out of range for
    # the post-delete list. The age-factor table must travel with the form.
    custom_table = [AgeFactor(age_months=60 * 12, factor=Decimal("0.015"))]
    kept_label = "Kept custom"
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label=kept_label,
            annual_income=Decimal("100000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=CalendarMonthBoundary(year=2040, month=1),
            pension=FormulaPension(
                service_start=CalendarMonthBoundary(year=2010, month=1),
                claim=PersonAgeBoundary(person="person1", age_months=60 * 12),
                age_factor_table=custom_table,
            ),
        )
    ]
    repo.save(plan_id, seeded)
    stale_existing_index = "1"
    data = {
        f"jobs[2].{forms.EXISTING_INDEX}": stale_existing_index,
        "jobs[2].label": kept_label,
        "jobs[2].annual_income": "100000",
        "jobs[2].start_kind": "calendar_month",
        "jobs[2].start_year": "2010",
        "jobs[2].start_month": "1",
        "jobs[2].end_kind": "calendar_month",
        "jobs[2].end_year": "2040",
        "jobs[2].end_month": "1",
        "jobs[2].pension": forms.PENSION_CUSTOM,
        f"jobs[2].{forms.PENSION_AGE_FACTOR_TABLE}": forms.encode_age_factor_table(
            custom_table
        ),
        "jobs[2].pension_service_start_kind": "calendar_month",
        "jobs[2].pension_service_start_year": "2010",
        "jobs[2].pension_service_start_month": "1",
        "jobs[2].pension_claim_kind": "person_age",
        "jobs[2].pension_claim_person": "person1",
        "jobs[2].pension_claim_age_years": "60",
        "jobs[2].pension_claim_age_months": "0",
    }

    response = client.patch(f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    jobs = after.household.person1.jobs
    assert len(jobs) == 1
    assert jobs[0].label == kept_label
    assert jobs[0].pension is not None
    assert jobs[0].pension.age_factor_table == custom_table


def test_editor_jobs_embeds_custom_age_factor_table_for_round_trip(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    custom_table = [AgeFactor(age_months=60 * 12, factor=Decimal("0.015"))]
    encoded = forms.encode_age_factor_table(custom_table)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            annual_income=Decimal("100000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=CalendarMonthBoundary(year=2040, month=1),
            pension=FormulaPension(
                service_start=CalendarMonthBoundary(year=2010, month=1),
                claim=PersonAgeBoundary(person="person1", age_months=60 * 12),
                age_factor_table=custom_table,
            ),
        )
    ]
    repo.save(plan_id, seeded)

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert forms.PENSION_AGE_FACTOR_TABLE in response.text
    assert str(escape(encoded)) in response.text


def test_patch_jobs_preserves_cent_income_when_usd_display_is_echoed(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    stored_income = Decimal("120000.50")
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Keep cents",
            annual_income=stored_income,
            start=CalendarMonthBoundary(year=2010, month=1),
        )
    ]
    repo.save(plan_id, seeded)
    data = {
        f"jobs[0].{forms.EXISTING_INDEX}": "0",
        "jobs[0].label": "Keep cents",
        "jobs[0].annual_income": format_usd(stored_income),
        "jobs[0].start_kind": "calendar_month",
        "jobs[0].start_year": "2010",
        "jobs[0].start_month": "1",
        "jobs[0].end_kind": "none",
    }

    response = client.patch(f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=data)

    assert response.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].annual_income == stored_income


def test_patch_jobs_preserves_cent_incomes_across_stale_existing_index_after_delete(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    # Mimics hx-swap=none: delete job[0], then two saves that still post the
    # pre-delete existing_index values (1 and 2) against a compacted list.
    first_income = Decimal("200.60")
    second_income = Decimal("300.40")
    start = CalendarMonthBoundary(year=2010, month=1)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(label="Removed", annual_income=Decimal("100.10"), start=start),
        Job(label="Kept A", annual_income=first_income, start=start),
        Job(label="Kept B", annual_income=second_income, start=start),
    ]
    repo.save(plan_id, seeded)

    def _stale_payload() -> dict[str, str]:
        return {
            f"jobs[1].{forms.EXISTING_INDEX}": "1",
            "jobs[1].label": "Kept A",
            "jobs[1].annual_income": format_usd(first_income),
            "jobs[1].start_kind": "calendar_month",
            "jobs[1].start_year": "2010",
            "jobs[1].start_month": "1",
            "jobs[1].end_kind": "none",
            f"jobs[2].{forms.EXISTING_INDEX}": "2",
            "jobs[2].label": "Kept B",
            "jobs[2].annual_income": format_usd(second_income),
            "jobs[2].start_kind": "calendar_month",
            "jobs[2].start_year": "2010",
            "jobs[2].start_month": "1",
            "jobs[2].end_kind": "none",
        }

    first = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=_stale_payload()
    )
    assert first.status_code == 200
    mid = repo.get_by_id(plan_id)
    assert mid is not None
    assert [j.annual_income for j in mid.household.person1.jobs] == [
        first_income,
        second_income,
    ]

    second = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1", data=_stale_payload()
    )
    assert second.status_code == 200
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert [j.annual_income for j in after.household.person1.jobs] == [
        first_income,
        second_income,
    ]


def test_patch_jobs_rejects_corrupt_custom_age_factor_table(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    custom_table = [AgeFactor(age_months=60 * 12, factor=Decimal("0.015"))]
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Teacher",
            annual_income=Decimal("100000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=CalendarMonthBoundary(year=2040, month=1),
            pension=FormulaPension(
                service_start=CalendarMonthBoundary(year=2010, month=1),
                claim=PersonAgeBoundary(person="person1", age_months=60 * 12),
                age_factor_table=custom_table,
            ),
        )
    ]
    repo.save(plan_id, seeded)
    corrupt_table = "{not-json"

    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data={
            f"jobs[0].{forms.EXISTING_INDEX}": "0",
            "jobs[0].label": "Teacher",
            "jobs[0].annual_income": "100000",
            "jobs[0].start_kind": "calendar_month",
            "jobs[0].start_year": "2010",
            "jobs[0].start_month": "1",
            "jobs[0].end_kind": "calendar_month",
            "jobs[0].end_year": "2040",
            "jobs[0].end_month": "1",
            "jobs[0].pension": forms.PENSION_CUSTOM,
            f"jobs[0].{forms.PENSION_AGE_FACTOR_TABLE}": corrupt_table,
            "jobs[0].pension_service_start_kind": "calendar_month",
            "jobs[0].pension_service_start_year": "2010",
            "jobs[0].pension_service_start_month": "1",
            "jobs[0].pension_claim_kind": "person_age",
            "jobs[0].pension_claim_person": "person1",
            "jobs[0].pension_claim_age_years": "60",
            "jobs[0].pension_claim_age_months": "0",
        },
    )

    assert response.status_code == 422
    assert INVALID_AGE_FACTOR_TABLE_MESSAGE in response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].pension is not None
    assert after.household.person1.jobs[0].pension.age_factor_table == custom_table


def test_patch_jobs_rejects_blank_averaging_months(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Teacher",
            annual_income=Decimal("100000"),
            start=CalendarMonthBoundary(year=2010, month=1),
            end=CalendarMonthBoundary(year=2040, month=1),
            pension=FormulaPension(
                service_start=CalendarMonthBoundary(year=2010, month=1),
                claim=PersonAgeBoundary(person="person1", age_months=62 * 12),
                age_factor_table=age_factors_from_statutory(
                    CALSTRS_2_AT_62_AGE_FACTORS
                ),
            ),
        )
    ]
    repo.save(plan_id, seeded)
    blank_months = ""

    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person1",
        data={
            "jobs[0].label": "Teacher",
            "jobs[0].annual_income": "100000",
            "jobs[0].start_kind": "calendar_month",
            "jobs[0].start_year": "2010",
            "jobs[0].start_month": "1",
            "jobs[0].end_kind": "calendar_month",
            "jobs[0].end_year": "2040",
            "jobs[0].end_month": "1",
            "jobs[0].pension": forms.PENSION_CALSTRS_2_AT_62,
            "jobs[0].pension_service_start_kind": "calendar_month",
            "jobs[0].pension_service_start_year": "2010",
            "jobs[0].pension_service_start_month": "1",
            "jobs[0].pension_claim_kind": "person_age",
            "jobs[0].pension_claim_person": "person1",
            "jobs[0].pension_claim_age_years": "62",
            "jobs[0].pension_claim_age_months": "0",
            "jobs[0].pension_averaging_months": blank_months,
        },
    )

    assert response.status_code == 422
    assert INVALID_AVERAGING_MONTHS_MESSAGE in response.text
    after = repo.get_by_id(plan_id)
    assert after is not None
    assert after.household.person1.jobs[0].pension is not None


def test_patch_jobs_for_absent_partner_returns_422(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    single = repo.get_by_id(plan_id)
    assert single is not None
    single.household.person2 = None
    repo.save(plan_id, single)

    response = client.patch(
        f"{PLAN_JOBS}?plan={plan_id}&person=person2",
        data={
            "jobs[0].annual_income": "1000",
            "jobs[0].start_kind": "now",
            "jobs[0].end_kind": "none",
        },
    )

    assert response.status_code == 422


def test_editor_jobs_formats_income_as_usd(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    income = Decimal("150000")
    expected_display = format_usd(income)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(annual_income=income, start=CalendarMonthBoundary(year=2010, month=1))
    ]
    repo.save(plan_id, seeded)

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert f'value="{expected_display}"' in response.text


def test_editor_jobs_formats_raise_as_percent(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    raise_rate = Decimal("0.035")
    expected_display = format_percent(raise_rate)
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            annual_income=Decimal("100000"),
            annual_raise=raise_rate,
            start=CalendarMonthBoundary(year=2010, month=1),
        )
    ]
    repo.save(plan_id, seeded)

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert f'value="{expected_display}"' in response.text


def test_editor_jobs_get_renders_section(client: TestClient, plan_id: int) -> None:

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert JOBS_TITLE in response.text


def test_editor_jobs_start_omits_plan_start_option(
    client: TestClient, plan_id: int
) -> None:

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    assert "Plan start" not in response.text
    assert "Plan horizon" in response.text
    assert 'value="now"' in response.text


def _job_row_fields(row: Node) -> Node:
    return next(
        child
        for child in row.children
        if child.tag == "div" and "row-fields" in child.classes()
    )


def _job_control_names(row: Node) -> list[str]:
    row_fields = _job_row_fields(row)
    names: list[str] = []

    def collect(node: Node) -> None:
        for child in node.children:
            if child.tag == "template":
                continue
            if child.tag in {"input", "select"} and child.attrs.get("type") != "hidden":
                name = child.attrs.get("name")
                if name:
                    names.append(name)
            collect(child)

    collect(row_fields)
    return names


def _job_field_block_markers(row: Node) -> list[str]:
    row_fields = _job_row_fields(row)
    markers: list[str] = []
    for child in row_fields.children:
        if child.tag != "div":
            continue
        if "pension-fields" in child.classes():
            markers.append("pension-fields")
        elif child.attrs.get("data-prefix") == "sabbaticals":
            markers.append("sabbaticals")
    return markers


def test_editor_jobs_orders_label_start_end_annual_pension_then_sabbaticals(
    client: TestClient, repo: PlanRepository, plan_id: int
) -> None:
    seeded = repo.get_by_id(plan_id)
    assert seeded is not None
    seeded.household.person1.jobs = [
        Job(
            label="Engineer",
            annual_income=Decimal("150000"),
            start=CalendarMonthBoundary(year=2020, month=1),
            sabbaticals=[
                SabbaticalWindow(
                    start=CalendarMonthBoundary(year=2027, month=1),
                    end=CalendarMonthBoundary(year=2027, month=7),
                    remaining_fraction=Decimal("0.5"),
                )
            ],
        )
    ]
    repo.save(plan_id, seeded)

    response = client.get(f"{EDITOR_JOBS}?plan={plan_id}")

    assert response.status_code == 200
    existing_rows = rendered_rows(response.text, "job-row")
    assert len(existing_rows) == 1
    job_templates = template_rows(response.text, prefix="jobs", row_class="job-row")
    assert job_templates
    expected_job_order = [
        "jobs[0].label",
        "jobs[0].start_kind",
        "jobs[0].end_kind",
        "jobs[0].annual_income",
        "jobs[0].annual_raise",
        "jobs[0].social_security_eligible",
        "jobs[0].pension",
        "jobs[0].pension_service_start_kind",
        "jobs[0].pension_claim_kind",
        "jobs[0].pension_averaging_months",
        "jobs[0].pension_trust_factor",
        "jobs[0].pension_growth",
    ]
    sabbatical_order = [
        "jobs[0].sabbaticals[0].start_kind",
        "jobs[0].sabbaticals[0].end_kind",
        "jobs[0].sabbaticals[0].remaining_fraction",
    ]
    existing_names: list[str] = []
    for row in [*existing_rows, *job_templates]:
        names = _job_control_names(row)
        order_indices = [names.index(name) for name in expected_job_order]
        assert order_indices == sorted(order_indices)
        assert names[0] == "jobs[0].label"
        assert _job_field_block_markers(row) == ["pension-fields", "sabbaticals"]
        if row is existing_rows[0]:
            existing_names = names

    expected_existing_order = [*expected_job_order, *sabbatical_order]
    existing_indices = [existing_names.index(name) for name in expected_existing_order]
    assert existing_indices == sorted(existing_indices)
