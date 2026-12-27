from core.repository import PlanRepository
from playwright.sync_api import Page

from browser_tests.support import open_section


def test_editor_page_loads_pico_stylesheet(editor_page: Page) -> None:
    open_section(page=editor_page, section="#editor-risk")
    summary = editor_page.locator("details.editor-subsection > summary").first
    styles = summary.evaluate(
        """el => {
          const s = getComputedStyle(el);
          const a = getComputedStyle(el, '::after');
          return {cursor: s.cursor, afterDisplay: a.display,
                  afterContent: a.content, afterImage: a.backgroundImage};
        }"""
    )

    assert styles["cursor"] == "pointer"
    assert styles["afterDisplay"] == "block"
    assert styles["afterContent"] == '""'
    assert "svg" in styles["afterImage"]


def test_app_loads_editor_against_temporary_database(
    editor_page: Page, repo: PlanRepository
) -> None:
    assert editor_page.title() == "LifeFinances"
    assert editor_page.locator("#editor-jobs").count() == 1
    assert editor_page.locator("#results-chart").count() == 1

    # The saved-row test proves a browser write lands in this DB; here we only
    # verify the fixture seeded the plan the app is expected to serve.
    assert repo.loadable_ids() == {1}
