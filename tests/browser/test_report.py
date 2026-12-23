"""The HTML report in a real browser.

Needs Playwright: uv sync --group browser && uv run playwright install chromium
"""

from __future__ import annotations

import pytest
from prostodevatlas_core import analyze_project
from prostodevatlas_core.exporters.html import to_html

playwright = pytest.importorskip("playwright.sync_api")


def test_select_a_module_on_the_map(open_report, shop):
    page = open_report(shop)
    spot = page.evaluate(
        """() => {
            const box = document.getElementById("map").getBoundingClientRect();
            const point = cy.getElementById("m:shop.orders.service").renderedPosition();
            return { x: box.x + point.x, y: box.y + point.y };
        }"""
    )
    page.mouse.click(spot["x"], spot["y"])
    playwright.expect(page.locator("#content h2")).to_have_text("shop.orders.service")
    content = page.locator("#content").inner_text()
    assert "Imported by: 3" in content
    assert "Imports: 2" in content
    assert page.evaluate("cy.edges('.incoming').length") == 3


@pytest.mark.parametrize(
    "element", ["g:shop", "t:shop", "m:shop.orders.service", "g:tests", "empty land"]
)
def test_drag_moves_the_map_from_any_place(open_report, shop, element):
    page = open_report(shop)
    start = page.evaluate(
        """(id) => {
            const map = document.getElementById("map").getBoundingClientRect();
            if (id === "empty land") return { x: map.x + 4, y: map.y + map.height - 4 };
            const node = cy.getElementById(id);
            const box = node.renderedBoundingBox({ includeLabels: false });
            // A region is grabbed by its corner, where nothing else lies on top of it.
            const point = node.hasClass("region")
                ? { x: box.x1 + 7, y: box.y2 - 7 }
                : node.renderedPosition();
            return { x: map.x + point.x, y: map.y + point.y };
        }""",
        element,
    )
    before = page.evaluate("cy.pan()")
    page.mouse.move(start["x"], start["y"])
    page.mouse.down()
    page.mouse.move(start["x"] + 40, start["y"] - 30, steps=5)
    page.mouse.move(start["x"] + 90, start["y"] - 60, steps=5)
    page.mouse.up()
    after = page.evaluate("cy.pan()")
    assert (after["x"] - before["x"], after["y"] - before["y"]) == pytest.approx((90, -60), abs=8)
    # Dragging is not a click: nothing gets selected.
    playwright.expect(page.locator("#content h3").first).to_have_text("Where to start reading")


def test_finger_drag_over_a_region(open_report, shop):
    page = open_report(shop, has_touch=True, viewport={"width": 390, "height": 844})
    start = page.evaluate(
        """() => {
            const map = document.getElementById("map").getBoundingClientRect();
            const box = cy.getElementById("g:shop").renderedBoundingBox({ includeLabels: false });
            return { x: map.x + box.x1 + 6, y: map.y + box.y2 - 6 };
        }"""
    )
    before = page.evaluate("cy.pan()")
    touch = page.context.new_cdp_session(page)

    def send(kind, *points):
        touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": list(points)})

    send("touchStart", start)
    for step in range(1, 9):
        send("touchMove", {"x": start["x"] + step * 10, "y": start["y"] - step * 5})
    send("touchEnd")
    after = page.evaluate("cy.pan()")
    assert (after["x"] - before["x"], after["y"] - before["y"]) == pytest.approx((80, -40), abs=15)


def test_search_and_keyboard(open_report, shop):
    page = open_report(shop)
    page.keyboard.press("/")
    page.keyboard.type("receipts")
    page.locator("#content .row", has_text="shop.payments.receipts").click()
    playwright.expect(page.locator("#content h2")).to_have_text("shop.payments.receipts")
    assert page.evaluate("cy.nodes('.selected').id()") == "m:shop.payments.receipts"
    page.keyboard.press("Escape")
    playwright.expect(page.locator("#content h3").first).to_have_text("Where to start reading")


def test_filters(open_report, shop):
    page = open_report(shop)
    links = "cy.edges().length"
    before = page.evaluate(links)
    page.get_by_label("Imports inside functions").uncheck()
    assert page.evaluate(links) == before - 1
    page.get_by_label("Tests").uncheck()
    assert page.evaluate("cy.nodes().filter(n => n.id().includes('tests')).length") == 0


def test_cycle_view(open_report, shop):
    page = open_report(shop)
    page.locator("#content .row", has_text="shop.payments.gateway, shop.payments.receipts").click()
    playwright.expect(page.locator("#content h2")).to_have_text("Import cycle: 2 modules")
    assert page.evaluate("cy.nodes('.module').length") == 2
    page.locator("#banner button").click()
    assert page.evaluate("cy.nodes('.module').length") > 2


def test_collapse_and_expand_a_package(open_report, shop):
    page = open_report(shop)
    page.get_by_role("button", name="Collapse", exact=True).click()
    assert page.evaluate("cy.nodes('.module').length") == 0
    # "void": Playwright would try to copy the whole graph out of the returned collection.
    page.evaluate("void cy.getElementById('g:shop').emit('dbltap')")
    assert page.evaluate("cy.getElementById('m:shop.main').length") == 1


def test_language_switch(open_report, shop):
    page = open_report(shop, locale="ru-RU")
    assert "С чего начать чтение" in page.locator("#content").inner_text()
    page.get_by_role("button", name="English").click()
    assert "Where to start reading" in page.locator("#content").inner_text()


def test_save_png(open_report, shop):
    page = open_report(shop)
    with page.expect_download() as download:
        page.get_by_role("button", name="Save PNG").click()
    assert download.value.suggested_filename == "shop-atlas.png"
    assert download.value.path().read_bytes().startswith(b"\x89PNG")


def test_items_do_not_overlap(open_report, shop):
    page = open_report(shop)
    overlaps = page.evaluate(
        """() => {
            const boxes = cy.nodes(".module, .package").map((n) => [n.id(), n.boundingBox({ includeLabels: false })]);
            return boxes.flatMap(([a, p], i) => boxes.slice(i + 1)
                .filter(([, q]) => p.x1 < q.x2 && q.x1 < p.x2 && p.y1 < q.y2 && q.y1 < p.y2)
                .map(([b]) => [a, b]));
        }"""  # noqa: E501
    )
    assert overlaps == []


def test_narrow_screen_has_no_sideways_scroll(open_report, shop):
    page = open_report(shop, viewport={"width": 375, "height": 760})
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width == 375


def test_hostile_names_are_shown_as_text(open_report, make_project):
    name = "<img src=x onerror=alert(1)>.py"
    try:
        root = make_project({"a.py": "", f"pkg/{name}": "", "pkg/b.py": ""})
    except OSError:
        pytest.skip("the file system does not allow this name")
    page = open_report(root)
    page.get_by_role("button", name="All modules").click()
    assert page.locator("#content img").count() == 0
    assert "<img src=x" in page.locator("#content").inner_text()


def test_opens_in_a_sandboxed_frame(browser, shop, tmp_path):
    """Editors and code hosts preview HTML in such frames."""
    page = browser.new_page()
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.set_content('<iframe sandbox="allow-scripts" width="1200" height="800"></iframe>')
    page.eval_on_selector(
        "iframe", "(frame, html) => { frame.srcdoc = html }", to_html(analyze_project(shop))
    )
    frame = page.frame_locator("iframe")
    frame.locator("#content .row").first.click()
    playwright.expect(frame.locator("#content h2")).to_have_text("shop.cli")
    assert problems == []
