from playwright.sync_api import Page, expect

from browser_tests.support import add_row, help_tip, open_section, section_rows


def _assert_inside_viewport(page: Page, box) -> None:
    viewport = page.viewport_size
    margin = 8
    assert viewport is not None and box is not None
    assert box["x"] >= margin, (box, viewport)
    assert box["y"] >= margin, (box, viewport)
    assert box["x"] + box["width"] <= viewport["width"] - margin, (box, viewport)
    assert box["y"] + box["height"] <= viewport["height"] - margin, (box, viewport)


def _assert_help_text_clear(tip) -> None:
    summary = tip.locator("> summary")
    icon_box = summary.bounding_box()
    assert icon_box is not None
    rects = tip.evaluate(
        """el => {
          const wrapper = el.parentElement;
          const rects = [];
          wrapper
            .querySelectorAll("input, select, textarea, button")
            .forEach(function (node) {
              if (el.contains(node)) return;
              const rect = node.getBoundingClientRect();
              if (rect.width && rect.height) rects.push(rect.toJSON());
            });
          const walker = document.createTreeWalker(wrapper, NodeFilter.SHOW_TEXT);
          while (walker.nextNode()) {
            const node = walker.currentNode;
            if (!node.textContent.trim()) continue;
            if (el.contains(node)) continue;
            const parent = node.parentElement;
            if (parent &&
                parent.closest("select, option, input, textarea, button, script, style")) {
              continue;
            }
            const range = document.createRange();
            range.selectNodeContents(node);
            for (const rect of range.getClientRects()) {
              rects.push(rect.toJSON());
            }
          }
          return rects;
        }"""
    )
    for rect in rects:
        overlaps = not (
            rect["x"] + rect["width"] <= icon_box["x"]
            or icon_box["x"] + icon_box["width"] <= rect["x"]
            or rect["y"] + rect["height"] <= icon_box["y"]
            or icon_box["y"] + icon_box["height"] <= rect["y"]
        )
        assert not overlaps, (rect, icon_box)


def test_residence_state_help_keyboard_focus_and_escape(editor_page: Page) -> None:
    open_section(page=editor_page, section="#editor-household")
    tip = help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    )
    summary = tip.locator("> summary")
    bubble = tip.locator(".help-tip-bubble")
    link = bubble.locator("a")

    expect(tip).not_to_have_js_property("open", True)
    expect(bubble).to_be_hidden()

    summary.focus()
    editor_page.keyboard.press("Enter")

    expect(tip).to_have_js_property("open", True)
    expect(bubble).to_be_visible()
    expect(link).to_be_visible()
    expect(link).to_have_attribute(
        "href", "https://github.com/chriskelly/LifeFinances/issues/200"
    )
    expect(link).to_have_attribute("target", "_blank")
    expect(link).to_have_attribute("rel", "noopener")
    expect(link).to_have_text("Request your state (#200)")

    editor_page.keyboard.press("Tab")
    assert link.evaluate("element => document.activeElement === element")
    expect(tip).to_have_js_property("open", True)

    editor_page.keyboard.press("Escape")
    expect(tip).not_to_have_js_property("open", True)
    assert summary.evaluate("element => document.activeElement === element")

    # Keyboard focus alone opens unpinned and closes when focus leaves.
    select = editor_page.locator("#editor-household select[name='residence_state']")
    select.focus()
    editor_page.keyboard.press("Tab")
    expect(tip).to_have_js_property("open", True)
    outline = summary.evaluate(
        """el => {
          const style = getComputedStyle(el);
          return {width: style.outlineWidth, style: style.outlineStyle};
        }"""
    )
    assert outline == {"width": "2px", "style": "solid"}
    editor_page.keyboard.press("Shift+Tab")
    expect(tip).not_to_have_js_property("open", True)

    summary.focus()
    editor_page.keyboard.press("Space")
    expect(tip).to_have_js_property("open", True)
    editor_page.keyboard.press("Space")
    expect(tip).not_to_have_js_property("open", True)


def test_residence_state_help_click_pins_and_outside_click_closes(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-household")
    tip = help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    )
    summary = tip.locator("> summary")
    bubble = tip.locator(".help-tip-bubble")

    assert (
        editor_page.locator(
            'a[href="https://github.com/chriskelly/LifeFinances/issues/200"]'
        ).count()
        == 1
    )

    summary.click()
    expect(bubble).to_be_visible()
    summary.click()
    expect(bubble).to_be_hidden()

    summary.click()
    expect(bubble).to_be_visible()
    editor_page.locator("#editor-household .tax-fields legend").click()
    expect(bubble).to_be_hidden()

    summary.click()
    expect(bubble).to_be_visible()
    spending_help = help_tip(
        scope=editor_page, section="#spending-summary", label="Initial spending"
    )
    spending_help.locator("> summary").click()
    expect(bubble).to_be_hidden()
    expect(spending_help.locator(".help-tip-bubble")).to_be_visible()
    editor_page.keyboard.press("Escape")
    expect(spending_help.locator(".help-tip-bubble")).to_be_hidden()

    summary.click()
    expect(bubble).to_be_visible()
    editor_page.mouse.move(4, 4)
    editor_page.wait_for_timeout(250)
    expect(bubble).to_be_visible()
    editor_page.locator("#editor-household select[name='residence_state']").focus()
    expect(bubble).to_be_visible()
    editor_page.keyboard.press("Escape")
    expect(bubble).to_be_hidden()


def test_help_hover_stays_open_and_link_opens_in_new_page(editor_page: Page) -> None:
    editor_page.context.route(
        "https://github.com/**",
        lambda route: route.fulfill(
            status=200, content_type="text/html", body="<html>ok</html>"
        ),
    )
    open_section(page=editor_page, section="#editor-household")
    tip = help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    )
    summary = tip.locator("> summary")
    bubble = tip.locator(".help-tip-bubble")
    link = bubble.locator("a")

    summary.hover()
    expect(bubble).to_be_visible()
    link.hover()
    expect(bubble).to_be_visible()

    with editor_page.expect_popup() as popup_info:
        link.click()
    popup = popup_info.value
    popup.wait_for_load_state("domcontentloaded")
    assert "/chriskelly/LifeFinances/issues/200" in popup.url
    popup.close()
    expect(bubble).to_be_visible()


def test_help_tooltips_open_on_hover_and_close_on_leave(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-household")
    tip = help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    )
    summary = tip.locator("> summary")
    bubble = tip.locator(".help-tip-bubble")

    summary.hover()
    expect(bubble).to_be_visible()
    editor_page.mouse.move(4, 4)
    editor_page.wait_for_timeout(250)
    expect(bubble).to_be_hidden()

    metric = editor_page.locator("#spending-summary .metric-label").first
    metric_bubble = metric.locator(".help-tip-bubble")
    metric.hover()
    expect(metric_bubble).to_be_visible()
    editor_page.mouse.move(4, 4)
    editor_page.wait_for_timeout(250)
    expect(metric_bubble).to_be_hidden()


def test_spending_summary_tooltip_uses_same_pattern(editor_page: Page) -> None:
    tip = help_tip(
        scope=editor_page, section="#spending-summary", label="Initial spending"
    )
    summary = tip.locator("> summary")
    bubble = tip.locator(".help-tip-bubble")

    expect(bubble).to_be_hidden()
    summary.click()
    expect(bubble).to_be_visible()
    editor_page.keyboard.press("Escape")
    expect(tip).not_to_have_js_property("open", True)


def test_help_icons_are_centered_and_pico_summary_styles_are_reset(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-household")
    summaries = [
        help_tip(
            scope=editor_page, section="#editor-household", label="Residence state"
        )
        .locator("> summary")
        .first,
        help_tip(
            scope=editor_page, section="#spending-summary", label="Initial spending"
        )
        .locator("> summary")
        .first,
    ]
    for summary in summaries:
        metrics = summary.evaluate(
            """el => {
              const box = el.getBoundingClientRect();
              const range = document.createRange();
              range.selectNodeContents(el);
              const text = range.getBoundingClientRect();
              const after = getComputedStyle(el, '::after');
              return {
                dx: text.left + text.width / 2 - (box.left + box.width / 2),
                dy: text.top + text.height / 2 - (box.top + box.height / 2),
                afterContent: after.content,
                afterDisplay: after.display,
                marginBottom: getComputedStyle(el).marginBottom,
                color: getComputedStyle(el).color,
              };
            }"""
        )
        assert abs(metrics["dx"]) < 0.5, metrics
        assert abs(metrics["dy"]) < 0.5, metrics
        assert metrics["afterContent"] == "none", metrics
        assert metrics["afterDisplay"] == "none", metrics
        assert metrics["marginBottom"] == "0px", metrics
        assert metrics["color"] == "rgb(100, 107, 121)", metrics

        summary.click()
        metrics_open = summary.evaluate(
            """el => ({
              marginBottom: getComputedStyle(el).marginBottom,
              color: getComputedStyle(el).color,
            })"""
        )
        assert metrics_open["marginBottom"] == "0px", metrics_open
        assert metrics_open["color"] == "rgb(1, 114, 173)", metrics_open
        editor_page.keyboard.press("Escape")


def test_opening_help_does_not_shift_editor_or_results_layout(
    editor_page: Page,
) -> None:
    open_section(page=editor_page, section="#editor-household")
    labels = editor_page.locator("#editor-household label")
    before_boxes = [labels.nth(i).bounding_box() for i in range(labels.count())]
    pane = editor_page.locator("#editor-pane")
    before_pane = pane.evaluate(
        "el => ({sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight})"
    )

    help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    ).locator("> summary").click()
    expect(
        help_tip(
            scope=editor_page, section="#editor-household", label="Residence state"
        )
    ).to_have_js_property("open", True)
    after_boxes = [labels.nth(i).bounding_box() for i in range(labels.count())]
    after_pane = pane.evaluate(
        "el => ({sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight})"
    )
    assert after_boxes == before_boxes
    assert after_pane == before_pane
    editor_page.keyboard.press("Escape")

    metric_labels = editor_page.locator("#spending-summary .metric-label")
    before_metric_boxes = [
        metric_labels.nth(i).bounding_box() for i in range(metric_labels.count())
    ]
    results = editor_page.locator("#results-panel")
    before_results = results.evaluate(
        "el => ({sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight})"
    )
    help_tip(
        scope=editor_page, section="#spending-summary", label="Initial spending"
    ).locator("> summary").click()
    expect(
        help_tip(
            scope=editor_page, section="#spending-summary", label="Initial spending"
        ).locator(".help-tip-bubble")
    ).to_be_visible()
    after_metric_boxes = [
        metric_labels.nth(i).bounding_box() for i in range(metric_labels.count())
    ]
    after_results = results.evaluate(
        "el => ({sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight})"
    )
    assert after_metric_boxes == before_metric_boxes
    assert after_results == before_results


def test_cloned_job_row_tooltips_and_geometry(editor_page: Page) -> None:
    open_section(page=editor_page, section="#editor-jobs")
    jobs = editor_page.locator("#editor-jobs .rows[data-prefix='jobs']").first
    row = add_row(container=jobs, add_label="Add job")

    annual_help = help_tip(scope=row, label="Annual income")
    annual_bubble = annual_help.locator(".help-tip-bubble")
    annual_help.locator("> summary").click()
    expect(annual_bubble).to_be_visible()
    _assert_inside_viewport(editor_page, annual_bubble.bounding_box())

    pension_help = help_tip(scope=row, label="Pension")
    pension_bubble = pension_help.locator(".help-tip-bubble")
    pension_help.locator("> summary").click()
    expect(annual_bubble).to_be_hidden()
    expect(pension_bubble).to_be_visible()
    _assert_inside_viewport(editor_page, pension_bubble.bounding_box())
    pension_link = pension_bubble.locator("a")
    expect(pension_link).to_have_attribute(
        "href", "https://github.com/chriskelly/LifeFinances/issues/197"
    )
    expect(pension_link).to_have_text("More pension options (#197)")
    pension_help.locator("> summary").click()
    expect(pension_bubble).to_be_hidden()

    labels = row.locator("label")
    before_boxes = [labels.nth(i).bounding_box() for i in range(labels.count())]
    eligible_help = help_tip(scope=row, label="Social Security eligible")
    eligible_button = eligible_help.locator("> summary")
    eligible_button.click()
    expect(eligible_help.locator(".help-tip-bubble")).to_be_visible()
    _assert_help_text_clear(eligible_help)
    after_boxes = [labels.nth(i).bounding_box() for i in range(labels.count())]
    assert after_boxes == before_boxes
    eligible_button.click()

    row.locator("select[name$='.pension']").select_option("calstrs_2_at_62")
    service_help = help_tip(scope=row, label="Service start")
    service_button = service_help.locator("> summary")
    service_button.scroll_into_view_if_needed()
    service_before = [labels.nth(i).bounding_box() for i in range(labels.count())]
    service_button.click()
    service_bubble = service_help.locator(".help-tip-bubble")
    expect(service_bubble).to_be_visible()
    _assert_inside_viewport(editor_page, service_bubble.bounding_box())
    _assert_help_text_clear(service_help)
    service_box = service_button.bounding_box()
    boundary_box = (
        service_help.locator("xpath=..").locator(".boundary-control").bounding_box()
    )
    assert service_box is not None and boundary_box is not None
    overlaps = not (
        service_box["x"] + service_box["width"] <= boundary_box["x"]
        or boundary_box["x"] + boundary_box["width"] <= service_box["x"]
        or service_box["y"] + service_box["height"] <= boundary_box["y"]
        or boundary_box["y"] + boundary_box["height"] <= service_box["y"]
    )
    assert not overlaps
    service_after = [labels.nth(i).bounding_box() for i in range(labels.count())]
    assert service_after == service_before

    claim_help = help_tip(scope=row, label="Claim")
    claim_help.locator("> summary").click()
    expect(service_bubble).to_be_hidden()
    expect(claim_help.locator(".help-tip-bubble")).to_be_visible()

    editor_page.locator("#editor-jobs h2").click()
    expect(claim_help.locator(".help-tip-bubble")).to_be_hidden()


def test_cloned_stream_row_tooltips(editor_page: Page) -> None:
    open_section(page=editor_page, section="#editor-manual-income")
    income_rows = section_rows(
        page=editor_page,
        section="#editor-manual-income",
        prefix="streams",
    )
    income_row = add_row(container=income_rows, add_label="Add income stream")
    income_help = help_tip(scope=income_row, label="Monthly amount")
    income_bubble = income_help.locator(".help-tip-bubble")
    income_help.locator("> summary").click()
    expect(income_bubble).to_be_visible()
    _assert_inside_viewport(editor_page, income_bubble.bounding_box())
    income_help.locator("> summary").click()
    expect(income_bubble).to_be_hidden()

    open_section(page=editor_page, section="#editor-spending")
    spending_rows = section_rows(
        page=editor_page,
        section="#editor-spending",
        prefix="essential",
    )
    spending_row = add_row(container=spending_rows, add_label="Add essential spending")
    amount_help = help_tip(scope=spending_row, label="Monthly amount")
    amount_bubble = amount_help.locator(".help-tip-bubble")
    amount_help.locator("> summary").click()
    expect(amount_bubble).to_be_visible()
    _assert_inside_viewport(editor_page, amount_bubble.bounding_box())
    nominal_help = help_tip(
        scope=spending_row, label="Nominal (not inflation-adjusted)"
    )
    nominal_help.locator("> summary").click()
    expect(amount_bubble).to_be_hidden()
    expect(nominal_help.locator(".help-tip-bubble")).to_be_visible()
    _assert_inside_viewport(
        editor_page, nominal_help.locator(".help-tip-bubble").bounding_box()
    )
    editor_page.locator("#editor-spending h2").click()
    expect(nominal_help.locator(".help-tip-bubble")).to_be_hidden()


def test_checkbox_help_icons_clear_label_text_at_narrow_viewport(
    editor_page: Page,
) -> None:
    editor_page.set_viewport_size({"width": 380, "height": 700})
    open_section(page=editor_page, section="#editor-household")
    _assert_help_text_clear(
        help_tip(
            scope=editor_page, section="#editor-household", label="Include a partner"
        )
    )

    open_section(page=editor_page, section="#editor-simulation-details")
    _assert_help_text_clear(
        help_tip(
            scope=editor_page,
            section="#editor-simulation-details",
            label="Stagger run starts",
        )
    )

    open_section(page=editor_page, section="#editor-jobs")
    jobs = editor_page.locator("#editor-jobs .rows[data-prefix='jobs']").first
    row = add_row(container=jobs, add_label="Add job")
    _assert_help_text_clear(help_tip(scope=row, label="Social Security eligible"))

    open_section(page=editor_page, section="#editor-manual-income")
    income_rows = section_rows(
        page=editor_page,
        section="#editor-manual-income",
        prefix="streams",
    )
    income_row = add_row(container=income_rows, add_label="Add income stream")
    _assert_help_text_clear(
        help_tip(scope=income_row, label="Nominal (not inflation-adjusted)")
    )


def test_social_security_claim_age_help_clears_label_text_at_narrow_viewport(
    editor_page: Page,
) -> None:
    editor_page.set_viewport_size({"width": 380, "height": 700})
    open_section(page=editor_page, section="#editor-social-security")

    _assert_help_text_clear(
        help_tip(
            scope=editor_page,
            section="#editor-social-security",
            label="Claim age (years)",
        ).first
    )


def test_help_bubble_stays_inside_narrow_viewport_and_repositions(
    editor_page: Page,
) -> None:
    editor_page.set_viewport_size({"width": 700, "height": 600})
    open_section(page=editor_page, section="#editor-household")
    summary = help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    ).locator("> summary")
    bubble = help_tip(
        scope=editor_page, section="#editor-household", label="Residence state"
    ).locator(".help-tip-bubble")
    summary.click()
    expect(bubble).to_be_visible()
    box = bubble.bounding_box()
    assert box is not None
    assert box["x"] >= 0 and box["x"] + box["width"] <= 700
    assert box["y"] >= 0 and box["y"] + box["height"] <= 600

    before = bubble.bounding_box()
    scroll_top = editor_page.locator("#editor-pane").evaluate(
        "el => { const before = el.scrollTop; el.scrollTop = before + 60; return {before, after: el.scrollTop}; }"
    )
    assert scroll_top["after"] > scroll_top["before"]
    editor_page.wait_for_timeout(50)
    after = bubble.bounding_box()
    assert before is not None and after is not None
    assert after["y"] < before["y"] - 20

    editor_page.set_viewport_size({"width": 640, "height": 580})
    editor_page.wait_for_timeout(50)
    resized = bubble.bounding_box()
    _assert_inside_viewport(editor_page, resized)

    editor_page.locator("#editor-pane").evaluate(
        "el => { el.scrollTop = el.scrollHeight; }"
    )
    editor_page.wait_for_timeout(50)
    _assert_inside_viewport(editor_page, bubble.bounding_box())
