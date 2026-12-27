from itertools import pairwise

from playwright.sync_api import FloatRect, Locator, Page, expect

from browser_tests.support import (
    add_row,
    open_section,
    section_rows,
    wait_for_existing_index,
)

PLOTLY_STUB = """
() => {
  window.__plotlyResizeTargets = [];
  window.Plotly = {
    Plots: {
      resize: function (element) {
        window.__plotlyResizeTargets.push(element.id);
      },
    },
  };
  document.getElementById("results-chart").classList.add("js-plotly-plot");
}
"""


def test_pane_toggle_updates_class_aria_and_storage(editor_page: Page) -> None:
    root = editor_page.locator("html")
    button = editor_page.locator("#toggle-editor")

    expect(button).to_have_attribute("aria-expanded", "true")
    button.click()
    assert root.evaluate("element => element.classList.contains('editor-hidden')")
    expect(button).to_have_attribute("aria-expanded", "false")
    assert editor_page.evaluate(
        "JSON.parse(localStorage.getItem('lifeFinances.panes'))"
    ) == {"editorHidden": True}

    button.click()
    assert not root.evaluate("element => element.classList.contains('editor-hidden')")
    expect(button).to_have_attribute("aria-expanded", "true")
    assert editor_page.evaluate(
        "JSON.parse(localStorage.getItem('lifeFinances.panes'))"
    ) == {"editorHidden": False}


def test_pane_toggle_resizes_chart(editor_page: Page) -> None:
    expect(editor_page.locator("#results-chart")).to_have_count(1)
    editor_page.evaluate(PLOTLY_STUB)
    button = editor_page.locator("#toggle-editor")

    button.click()
    editor_page.wait_for_function(
        "window.__plotlyResizeTargets.length === 1", timeout=5_000
    )
    assert editor_page.evaluate("window.__plotlyResizeTargets[0]") == "results-chart"

    button.click()
    editor_page.wait_for_function(
        "window.__plotlyResizeTargets.length === 2", timeout=5_000
    )
    assert editor_page.evaluate("window.__plotlyResizeTargets[1]") == "results-chart"


def test_corrupt_panes_storage_falls_back_to_visible(editor_page: Page) -> None:
    root = editor_page.locator("html")
    button = editor_page.locator("#toggle-editor")
    editor_page.evaluate(
        "localStorage.setItem('lifeFinances.panes', '{\"editorHidden\": true}')"
    )
    editor_page.reload()
    assert root.evaluate("element => element.classList.contains('editor-hidden')")

    errors: list[str] = []
    editor_page.on("pageerror", lambda error: errors.append(str(error)))
    editor_page.evaluate("localStorage.setItem('lifeFinances.panes', '{not json')")
    editor_page.reload()

    assert not root.evaluate("element => element.classList.contains('editor-hidden')")
    expect(button).to_have_attribute("aria-expanded", "true")
    assert errors == []

    button.click()
    assert root.evaluate("element => element.classList.contains('editor-hidden')")
    assert editor_page.evaluate(
        "JSON.parse(localStorage.getItem('lifeFinances.panes'))"
    ) == {"editorHidden": True}


def _measured_box(locator: Locator) -> FloatRect:
    box = locator.bounding_box()
    assert box is not None
    return box


def _assert_stacked_boxes(boxes: list[FloatRect]) -> None:
    for upper, lower in pairwise(boxes):
        assert upper["y"] + upper["height"] <= lower["y"] + 1, (upper, lower)


SABBATICALS_SELECTOR = ":scope > .row-fields > div.rows[data-prefix='sabbaticals']"


def _job_field_boxes(
    row: Locator, *, include_pension_fields: bool = False
) -> list[FloatRect]:
    fields = [
        ":scope > .row-fields > label:has(input[name$='.label'])",
        ":scope > .row-fields > div.boundary-field:has(select[name$='.start_kind'])",
        ":scope > .row-fields > div.boundary-field:has(select[name$='.end_kind'])",
        ":scope > .row-fields > div.field-with-help:has(input[name$='.annual_income'])",
        ":scope > .row-fields > div.field-with-help:has(input[name$='.annual_tax_deferred'])",
        ":scope > .row-fields > div.field-with-help:has(input[name$='.annual_raise'])",
        ":scope > .row-fields > div.field-with-help:has(input[name$='.social_security_eligible'])",
        ":scope > .row-fields > div.field-with-help:has(select[name$='.pension'])",
    ]
    if include_pension_fields:
        fields.append(":scope > .row-fields > div.pension-fields")
    fields.append(SABBATICALS_SELECTOR)
    return [_measured_box(row.locator(selector)) for selector in fields]


def _assert_sabbaticals_top_level(row: Locator) -> None:
    row_fields_box = _measured_box(row.locator(":scope > .row-fields"))
    sabbatical_row = (
        row.locator(SABBATICALS_SELECTOR)
        .locator(":scope > details.sabbatical-row")
        .first
    )
    expect(sabbatical_row).to_be_visible()
    sabbatical_row_box = _measured_box(sabbatical_row)
    assert abs(sabbatical_row_box["x"] - row_fields_box["x"]) <= 1
    assert (
        abs(
            sabbatical_row_box["x"]
            + sabbatical_row_box["width"]
            - row_fields_box["x"]
            - row_fields_box["width"]
        )
        <= 1
    )
    summary_box = _measured_box(sabbatical_row.locator(":scope > summary"))
    assert abs(summary_box["x"] - row_fields_box["x"]) <= 2


def test_job_rows_order_label_start_end_annual_pension_then_sabbaticals(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-jobs")
    jobs = section_rows(page=editor_page, section="#editor-jobs", prefix="jobs")
    cloned = add_row(container=jobs, add_label="Add job")
    _assert_stacked_boxes(_job_field_boxes(cloned))

    cloned.locator(":scope > .row-fields input[data-summary-source]").fill("Engineer")
    wait_for_existing_index(cloned)
    add_row(
        container=cloned.locator(SABBATICALS_SELECTOR),
        add_label="Add sabbatical",
    )
    _assert_stacked_boxes(_job_field_boxes(cloned))
    _assert_sabbaticals_top_level(cloned)

    editor_page.reload()
    open_section(page=editor_page, section="#editor-jobs")
    jobs = section_rows(page=editor_page, section="#editor-jobs", prefix="jobs")
    existing = jobs.locator(":scope > details.row.job-row").first
    existing.locator(":scope > summary").click()
    expect(existing).to_have_js_property("open", True)
    # Set the value without dispatching change so the debounced PATCH does not
    # race this layout check with blank pension and sabbatical boundaries.
    existing.locator("select[name$='.pension']").evaluate(
        "el => { el.value = el.dataset.pensionCalstrs; }"
    )
    expect(
        existing.locator(":scope > .row-fields > div.pension-fields")
    ).to_be_visible()
    add_row(
        container=existing.locator(SABBATICALS_SELECTOR),
        add_label="Add sabbatical",
    )
    _assert_stacked_boxes(_job_field_boxes(existing, include_pension_fields=True))
    _assert_sabbaticals_top_level(existing)


def _claim_age_fields(editor_page: Page) -> tuple[Locator, Locator, Locator]:
    rows = editor_page.locator("#editor-social-security .field-row")
    assert (
        rows.count()
        == editor_page.locator("#editor-social-security .ss-person").count()
    )
    row = rows.first
    return (
        row,
        row.locator("input[name='claim_age_years']"),
        row.locator("input[name='claim_age_months']"),
    )


def _field_row_metrics(row: Locator) -> dict[str, float]:
    return row.evaluate(
        """el => {
          const root = parseFloat(
            getComputedStyle(document.documentElement).fontSize
          );
          const childStyle = getComputedStyle(el.firstElementChild);
          const rowStyle = getComputedStyle(el);
          return {
            rootFontSize: root,
            flexBasis: parseFloat(childStyle.flexBasis),
            gap: parseFloat(rowStyle.columnGap),
          };
        }"""
    )


def _label_line_count(label: Locator) -> int:
    return label.evaluate(
        """el => {
          const textNode = Array.from(el.childNodes).find(
            node => node.nodeType === Node.TEXT_NODE && node.textContent.trim()
          );
          if (!textNode) return 0;
          const range = document.createRange();
          range.selectNodeContents(textNode);
          const tops = new Set();
          for (const rect of range.getClientRects()) {
            if (rect.width && rect.height) tops.add(Math.round(rect.top * 10) / 10);
          }
          return tops.size;
        }"""
    )


def _set_viewport_for_row_width(
    *, editor_page: Page, row: Locator, target_width: float
) -> None:
    viewport = editor_page.viewport_size
    assert viewport is not None
    width_a = viewport["width"]
    height = viewport["height"]
    assert width_a > 320
    row_width_a = _measured_box(row)["width"]
    width_b = max(320, width_a - 200)
    assert width_a > width_b
    editor_page.set_viewport_size({"width": width_b, "height": height})
    row_width_b = _measured_box(row)["width"]
    slope = (row_width_a - row_width_b) / (width_a - width_b)
    assert slope > 0
    target_viewport = round(width_a + (target_width - row_width_a) / slope)
    assert target_viewport >= 320, target_viewport
    editor_page.set_viewport_size({"width": target_viewport, "height": height})
    row_width = _measured_box(row)["width"]
    assert abs(row_width - target_width) <= 2, (row_width, target_width)


def test_social_security_claim_age_fields_share_one_row_above_minimum_width(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-social-security")
    row, years, months = _claim_age_fields(editor_page)
    metrics = _field_row_metrics(row)
    min_field_width = metrics["flexBasis"]
    assert min_field_width > 0

    row_box = _measured_box(row)
    years_box = _measured_box(years)
    months_box = _measured_box(months)
    assert months_box["x"] >= years_box["x"] + years_box["width"] - 1
    assert abs(years_box["y"] - months_box["y"]) <= 1
    assert abs(years_box["width"] - months_box["width"]) <= 1
    assert years_box["width"] >= min_field_width
    assert months_box["width"] >= min_field_width
    assert years_box["x"] >= row_box["x"] - 1
    assert months_box["x"] + months_box["width"] <= row_box["x"] + row_box["width"] + 1
    assert years.evaluate(
        "el => el.labels.length === 1 && "
        "el.labels[0].textContent.trim() === 'Claim age (years)'"
    )
    assert months.evaluate(
        "el => el.labels.length === 1 && el.labels[0].textContent.trim() === '+ months'"
    )

    threshold = 2 * min_field_width + metrics["gap"]
    _set_viewport_for_row_width(
        editor_page=editor_page, row=row, target_width=threshold + 8
    )
    row, years, months = _claim_age_fields(editor_page)
    assert _measured_box(row)["width"] >= threshold
    years_box = _measured_box(years)
    months_box = _measured_box(months)
    years_label = row.locator(":scope > .field-with-help > label")
    months_label = row.locator(":scope > label")
    years_lines = _label_line_count(years_label)
    months_lines = _label_line_count(months_label)
    assert abs(years_box["y"] - months_box["y"]) <= 1
    assert abs(years_box["width"] - months_box["width"]) <= 1
    assert years_box["width"] >= min_field_width
    assert _measured_box(years_label)["height"] > _measured_box(months_label)["height"]
    assert years_lines > months_lines


def test_social_security_claim_age_fields_reflow_below_minimum_width(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-social-security")
    row, years, months = _claim_age_fields(editor_page)
    metrics = _field_row_metrics(row)
    min_field_width = metrics["flexBasis"]
    gap = metrics["gap"]

    narrower_min_width = min_field_width - metrics["rootFontSize"]
    assert narrower_min_width > 0
    upper_threshold = 2 * min_field_width + gap
    lower_threshold = 2 * narrower_min_width + gap
    _set_viewport_for_row_width(
        editor_page=editor_page,
        row=row,
        target_width=(lower_threshold + upper_threshold) / 2,
    )
    row, years, months = _claim_age_fields(editor_page)
    row_box = _measured_box(row)
    # Place the fixture between a one-rem-narrower field threshold and the
    # current computed flex-basis threshold so this viewport exercises the
    # stacked side of the configured breakpoint.
    assert lower_threshold <= row_box["width"] < upper_threshold
    years_box = _measured_box(years)
    months_box = _measured_box(months)
    assert years_box["width"] >= min_field_width
    assert months_box["width"] >= min_field_width
    assert months_box["y"] >= years_box["y"] + years_box["height"] - 1

    editor_page.set_viewport_size({"width": 380, "height": 700})
    row.scroll_into_view_if_needed()
    row, years, months = _claim_age_fields(editor_page)
    row_box = _measured_box(row)
    years_box = _measured_box(years)
    months_box = _measured_box(months)
    assert abs(years_box["width"] - row_box["width"]) <= 1
    assert abs(months_box["width"] - row_box["width"]) <= 1
    assert months_box["y"] >= years_box["y"] + years_box["height"] - 1
    years_label = row.locator(":scope > .field-with-help > label")
    months_label = row.locator(":scope > label")
    for label in (years_label, months_label):
        assert label.evaluate(
            "el => el.scrollWidth <= el.clientWidth && "
            "el.scrollHeight <= el.clientHeight"
        )
    assert editor_page.locator("#editor-social-security").evaluate(
        "el => el.scrollWidth <= el.clientWidth"
    )
