"""The planning tab of the HTML report, and the parts of its model written in JavaScript."""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest
from prostodevatlas_core import analyze_project
from prostodevatlas_core.analyzers.cycles import find_cycles
from prostodevatlas_core.exporters.html import to_html
from prostodevatlas_core.graph.models import Edge

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

SPOT = """(id) => {
    const map = document.getElementById("map").getBoundingClientRect();
    const point = cy.getElementById(id).renderedPosition();
    return { x: map.x + point.x, y: map.y + point.y };
}"""
IMPACT = """() => Object.fromEntries(
    [...document.querySelectorAll(".impact tbody tr")].map(({ cells: [name, now, planned] }) =>
        [name.textContent, [Number(now.textContent), Number(planned.textContent)]]))"""


@pytest.fixture
def plan_shop(open_report, shop):
    def open_(root=shop, **options):
        page = open_report(root, reduced_motion="reduce", **options)
        page.get_by_role("button", name="Planning").click()
        return page

    return open_


def drag(page, element, target):
    start = page.evaluate(SPOT, element)
    end = page.evaluate(SPOT, target) if isinstance(target, str) else target
    page.mouse.move(start["x"], start["y"])
    page.mouse.down()
    page.mouse.move((start["x"] + end["x"]) / 2, (start["y"] + end["y"]) / 2, steps=3)
    page.mouse.move(end["x"], end["y"], steps=3)


def click_module(page, module):
    spot = page.evaluate(SPOT, f"m:{module}")
    page.mouse.click(spot["x"], spot["y"])
    expect(page.locator("#content h2")).to_have_text(module)


def steps(page):
    return page.locator(".step .text").all_inner_texts()


def test_drag_a_module_into_another_package(plan_shop):
    page = plan_shop()
    drag(page, "m:shop.payments.receipts", "g:shop/catalog")
    expect(page.locator("#banner")).to_contain_text("Release to move shop.payments.receipts")
    page.mouse.up()
    assert steps(page) == ["Move shop/payments/receipts.py to shop/catalog/"]
    assert page.evaluate("nodes.get('shop.payments.receipts').module") == "shop.catalog.receipts"
    page.locator(".step .link").click()
    assert page.locator(".work li").all_inner_texts() == [
        "Import name: shop.payments.receipts → shop.catalog.receipts",
        "shop/payments/gateway.py, line 4",
    ]
    # The real map stays as it was.
    page.get_by_role("button", name="Map", exact=True).click()
    assert page.evaluate("nodes.get('shop.payments.receipts').module") == "shop.payments.receipts"


def test_a_module_dropped_outside_returns(plan_shop):
    page = plan_shop()
    before = page.evaluate("cy.getElementById('m:shop.main').position()")
    drag(page, "m:shop.main", {"x": 8, "y": page.viewport_size["height"] / 2})
    page.mouse.up()
    assert steps(page) == []
    assert page.evaluate("cy.getElementById('m:shop.main').position()") == before


@pytest.mark.parametrize("element", ["g:shop", "t:shop", "g:tests"])
def test_the_map_still_moves_by_its_packages(plan_shop, element):
    page = plan_shop()
    before = page.evaluate("({ ...cy.pan() })")
    start = page.evaluate(SPOT, element)
    if element == "g:shop":  # the lower left corner of the region is free
        box = page.evaluate("({ ...cy.getElementById('g:shop').renderedBoundingBox() })")
        top = page.evaluate("document.getElementById('map').getBoundingClientRect().y")
        start = {"x": box["x1"] + 12, "y": top + box["y2"] - 12}
    page.mouse.move(start["x"], start["y"])
    page.mouse.down()
    page.mouse.move(start["x"] + 90, start["y"] - 40, steps=5)
    page.mouse.up()
    after = page.evaluate("({ ...cy.pan() })")
    assert (after["x"] - before["x"], after["y"] - before["y"]) == pytest.approx((90, -40), abs=2)
    assert steps(page) == []


def test_quick_changes_end_in_the_right_places(open_report, shop):
    """The next change may come while the map is still moving."""
    page = open_report(shop)
    places = "Object.fromEntries(cy.nodes().map((n) => [n.id(), [n.position().x, n.position().y]]))"
    page.get_by_role("button", name="Planning").click()
    page.evaluate("void moveModule('shop.payments.receipts', 'shop/catalog/receipts.py')")
    page.wait_for_timeout(100)
    page.evaluate("void setImport('shop.payments.receipts', 'shop.payments.gateway', null)")
    page.wait_for_timeout(600)
    moved = page.evaluate(places)
    page.evaluate("void drawMap()")
    assert page.evaluate(places) == moved


def test_a_taken_name_opens_the_form(plan_shop):
    page = plan_shop()
    drag(page, "m:shop.orders.service", "g:shop/catalog")
    page.mouse.up()
    expect(page.locator(".form .alert")).to_have_text("There is already a file with this name.")
    page.keyboard.type("order_service")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Back to the plan").click()
    assert steps(page) == ["Move shop/orders/service.py to shop/catalog/order_service.py"]


def test_break_a_cycle(plan_shop):
    page = plan_shop()
    page.locator("#content .row", has_text="shop.payments.gateway, shop.payments.receipts").click()
    choice = page.get_by_label("How shop.payments.receipts imports shop.payments.gateway")
    # Inside a function the cycle is still there, but it is a weaker one.
    choice.select_option("in a function")
    expect(page.locator("#content .path").first).to_contain_text("Through an import inside")
    choice.select_option("remove")
    expect(page.locator("#banner")).to_have_text("With the plan this cycle is gone.")
    assert page.evaluate(IMPACT)["Cycles while loading"] == [1, 0]
    assert steps(page) == ["Remove the import of shop.payments.gateway from shop.payments.receipts"]


def test_start_from_a_cycle_on_the_real_map(open_report, shop):
    page = open_report(shop)
    page.locator("#content .row", has_text="shop.payments.gateway, shop.payments.receipts").click()
    page.get_by_role("button", name="Break in the plan").click()
    expect(page.locator("#content select")).to_have_count(2)


def test_new_module_with_an_import_that_makes_a_cycle(plan_shop):
    page = plan_shop()
    page.get_by_role("button", name="New module").click()
    page.keyboard.type("bus")
    page.keyboard.press("Tab")
    page.keyboard.type("shop/core/events")
    page.keyboard.press("Enter")
    expect(page.locator("#content h2")).to_have_text("shop.core.events.bus")

    page.get_by_role("button", name="Add an import").click()
    spot = page.evaluate(SPOT, "m:shop.main")
    page.mouse.click(spot["x"], spot["y"])
    click_module(page, "shop.settings")
    page.get_by_role("button", name="Add an import").click()
    page.locator("#search").fill("bus")
    page.locator("#content .row", has_text="shop.core.events.bus").click()

    page.get_by_role("button", name="Back to the plan").click()
    expect(page.locator("#content .alert")).to_have_text("The plan creates new cycles:")
    page.locator(".step .link").first.click()
    assert page.locator(".work li").all_inner_texts() == [
        "Create shop/core/__init__.py",
        "Create shop/core/events/__init__.py",
    ]
    # Without the module its imports make no sense.
    page.get_by_role("button", name="Remove from the plan: Create shop/core/events/bus.py").click()
    assert steps(page) == []


def test_undo_returns_every_state(plan_shop):
    page = plan_shop()
    look = """JSON.stringify([
        plan.steps, model.edges, model.cycles, [...nodes.values()].map((node) => node.path)])"""
    states = [page.evaluate(look)]
    for action in (
        "moveModule('shop.main', 'shop/start.py')",
        "setImport('shop.main', 'shop.settings', 'deferred')",
        "deleteModule('shop.main')",
        "createModule('shop/main.py')",
    ):
        page.evaluate(f"void {action}")
        states.append(page.evaluate(look))
    assert len(set(states)) == len(states)
    # Deleting a module drops its other steps, creating one at the old place is allowed.
    assert page.evaluate("plan.steps.map((step) => step.type)") == ["delete", "create"]
    for state in reversed(states[:-1]):
        page.keyboard.press("Control+z")
        assert page.evaluate(look) == state


def test_opposite_actions_cancel_out(plan_shop):
    page = plan_shop()
    for there, back in (
        ("moveModule('shop.main', 'shop/start.py')", "moveModule('shop.main', 'shop/main.py')"),
        (
            "setImport('shop.orders.api', 'shop.orders.models', null)",
            "setImport('shop.orders.api', 'shop.orders.models', 'import_time')",
        ),
        (
            "setImport('shop.main', 'shop.settings', 'type_only')",
            "setImport('shop.main', 'shop.settings', null)",
        ),
    ):
        page.evaluate(f"void {there}")
        assert page.evaluate("plan.steps.length") == 1
        page.evaluate(f"void {back}")
        assert page.evaluate("plan.steps.length") == 0


def test_the_plan_survives_a_new_analysis(plan_shop, shop, tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(shop, root)
    page = plan_shop(root)
    page.evaluate("void moveModule('shop.payments.receipts', 'shop/catalog/receipts.py')")
    page.evaluate("void setImport('shop.payments.receipts', 'shop.payments.gateway', null)")
    page.evaluate("void setImport('shop.settings', 'shop.payments.receipts', 'deferred')")
    page.locator(".form.note input").fill("Tell the team")
    page.keyboard.press("Enter")

    # The move is done for real, the rest is not.
    (root / "shop/payments/receipts.py").rename(root / "shop/catalog/receipts.py")
    gateway = root / "shop/payments/gateway.py"
    gateway.write_text(gateway.read_text().replace("payments.receipts", "catalog.receipts"))
    report = Path(unquote(urlparse(page.url).path))
    report.write_text(to_html(analyze_project(root)), encoding="utf-8")
    page.reload()
    page.wait_for_function("cy.nodes().length > 0")

    page.get_by_role("button", name="Planning (3)").click()
    states = page.evaluate("plan.steps.map((step) => infoOf(step).state)")
    assert states == ["in_code", "planned", "planned", "planned"]
    expect(page.locator(".step").first).to_contain_text("Already in the code.")
    assert "shop.catalog.receipts" in steps(page)[1]


def test_the_plan_predicts_the_real_result(plan_shop, make_project):
    files = {
        "app/__init__.py": "",
        "app/main.py": "from app.core import store\nfrom .core.store import save\n",
        "app/core/__init__.py": "",
        "app/core/store.py": "from . import paths\nfrom ..tools import clock\nimport app.main\n",
        "app/core/paths.py": "def place():\n    from .store import save\n",
        "app/tools/__init__.py": "",
        "app/tools/clock.py": "",
    }
    root = make_project(files)
    page = plan_shop(root)
    page.evaluate("void moveModule('app.core.store', 'app/tools/database.py')")
    page.evaluate("void setImport('app.core.store', 'app.main', null)")
    page.locator(".step .link").first.click()
    assert page.locator(".work li").all_inner_texts() == [
        "Import name: app.core.store → app.tools.database",
        "app/core/paths.py, line 2",
        "app/core/store.py, lines 1, 2",
        "app/main.py, lines 1, 2",
    ]
    planned = page.evaluate(
        """model.edges.filter((edge) => edge.change !== "removed").map((edge) =>
            [nodes.get(edge.source).module, nodes.get(edge.target).module, edge.strength])"""
    )

    (root / "app/core/store.py").unlink()
    make_project(
        {
            "app/main.py": "from app.tools import database\nfrom .tools.database import save\n",
            "app/tools/database.py": "from ..core import paths\nfrom . import clock\n",
            "app/core/paths.py": "def place():\n    from ..tools.database import save\n",
        }
    )
    real = [[edge.source, edge.target, edge.strength] for edge in analyze_project(root).edges]
    assert sorted(planned) == sorted(real)


def test_save_and_open_a_plan(plan_shop, tmp_path):
    page = plan_shop()
    page.evaluate("void moveModule('shop.main', 'shop/start.py')")
    page.locator(".form.note input").fill("<b>Ask</b> [the team](http://example.com)")
    page.keyboard.press("Enter")
    page.get_by_role("checkbox", name="Done: Rename").check()
    with page.expect_download() as download:
        page.get_by_role("button", name="Save the plan").click()
    assert download.value.suggested_filename == "shop-plan.json"
    file = tmp_path / "saved.json"
    download.value.save_as(file)
    assert json.loads(file.read_text("utf-8"))["steps"] == [
        {"type": "move", "done": True, "module": "shop/main.py", "path": "shop/start.py"},
        {"type": "note", "done": False, "text": "<b>Ask</b> [the team](http://example.com)"},
    ]

    before = steps(page)
    page.get_by_role("button", name="Clear").click()
    assert steps(page) == []
    page.locator("input[type=file]").set_input_files(file)
    expect(page.locator(".step")).to_have_count(2)
    assert steps(page) == before
    assert page.locator("#content b, #content a").count() == 0


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '{"format": "prostodevatlas-plan", "version": 2, "steps": []}',
        '{"format": "prostodevatlas-plan", "version": 1, "steps": [{"type": "constructor"}]}',
        '{"format": "prostodevatlas-plan", "version": 1, "steps": [{"type": "note", "text": 5}]}',
    ],
)
def test_a_wrong_file_changes_nothing(plan_shop, content):
    page = plan_shop()
    page.evaluate("void moveModule('shop.main', 'shop/start.py')")
    page.locator("input[type=file]").set_input_files(
        {"name": "x.json", "mimeType": "application/json", "buffer": content.encode()}
    )
    expect(page.locator(".message")).to_have_text("x.json: this is not a plan file.")
    assert len(steps(page)) == 1


def test_copy_as_a_list(plan_shop):
    page = plan_shop()
    page.evaluate("void setImport('shop.payments.receipts', 'shop.payments.gateway', null)")
    text = page.evaluate("planAsList()")
    assert text == (
        "# Restructuring plan for shop\n\n"
        "- [ ] Remove the import of shop.payments.gateway from shop.payments.receipts\n"
        "  - shop/payments/receipts.py, line 2\n"
    )


def test_cycles_match_the_python_search(open_report, shop):
    page = open_report(shop)
    chance = random.Random(7)
    graphs = []
    for _ in range(300):
        names = [f"m{index}" for index in range(chance.randint(2, 14))]
        density = chance.uniform(0.05, 0.35)
        strengths = ["import_time", "deferred", "type_only"]
        graphs.append(
            [
                {"source": a, "target": b, "strength": chance.choice(strengths)}
                for a in names
                for b in names
                if a != b and chance.random() < density
            ]
        )
    common = {"kind": "imports", "resolution": "exact", "locations": []}
    expected = [
        [cycle.model_dump(mode="json") for cycle in find_cycles(Edge(**common, **e) for e in edges)]
        for edges in graphs
    ]
    assert sum(map(len, expected)) > 200
    assert page.evaluate("(graphs) => graphs.map(findCycles)", graphs) == expected


def test_both_languages_have_the_same_texts(open_report, shop):
    page = open_report(shop)
    keys = """(lang) => {
        const plurals = new Set(["one", "few", "many", "other"]);
        const walk = (value, path) => typeof value === "object" && !Array.isArray(value)
            ? Object.entries(value).flatMap(([key, inner]) => plurals.has(key) ? [] : walk(inner, `${path}.${key}`))
            : [path];
        return walk(STRINGS[lang], "");
    }"""  # noqa: E501
    assert page.evaluate(keys, "ru") == page.evaluate(keys, "en")


def test_planning_without_storage(browser, shop):
    """An embedded preview has no storage; the plan still works and the page says so."""
    page = browser.new_page()
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.set_content('<iframe sandbox="allow-scripts" width="1200" height="800"></iframe>')
    page.eval_on_selector(
        "iframe", "(frame, html) => { frame.srcdoc = html }", to_html(analyze_project(shop))
    )
    frame = page.frame_locator("iframe")
    frame.locator(".modes button").last.click()
    frame.locator(".form.note input").fill("Remember this")
    frame.locator(".form.note input").press("Enter")
    expect(frame.locator(".step .text")).to_have_text("Remember this")
    expect(frame.locator("#content .alert")).to_contain_text("Save it as a file")
    page.close()
    assert problems == []


def test_planning_on_a_narrow_screen(plan_shop):
    page = plan_shop(viewport={"width": 375, "height": 760})
    page.evaluate("void moveModule('shop.payments.receipts', 'shop/catalog/receipts.py')")
    for action in ("0", "select({ type: 'module', id: 'shop.orders.service' })"):
        page.evaluate(f"void {action}")
        assert page.evaluate("document.documentElement.scrollWidth") == 375
