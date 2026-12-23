"""Fixtures for the report in a real browser."""

from __future__ import annotations

import pytest
from prostodevatlas_core import analyze_project
from prostodevatlas_core.exporters.html import to_html


@pytest.fixture(scope="session")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        try:
            browser = driver.chromium.launch()
        except playwright.Error:
            pytest.skip("Chromium is not installed")
        yield browser
        browser.close()


@pytest.fixture
def open_report(browser, tmp_path):
    problems = []
    contexts = []

    def open_(root, **context_options):
        file = tmp_path / "report.html"
        file.write_text(to_html(analyze_project(root)), encoding="utf-8")
        contexts.append(browser.new_context(**{"locale": "en-US", **context_options}))
        page = contexts[-1].new_page()
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", lambda message: problems.append(message.text))
        page.on(
            "request",
            lambda request: (
                None
                if request.url.startswith(("file:", "data:", "blob:"))
                else problems.append(request.url)
            ),
        )
        page.goto(file.as_uri())
        page.wait_for_function("cy.nodes().length > 0")
        return page

    yield open_
    for context in contexts:
        context.close()
    assert problems == []
