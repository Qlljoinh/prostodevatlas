"""The whole pipeline on one realistic project."""

from __future__ import annotations

import json
import runpy
import socket
import time
from pathlib import Path

import jsonschema
import pytest
from helpers import pairs
from prostodevatlas_core import AnalysisError, AnalysisOptions, analyze_project
from prostodevatlas_core.exporters.html import to_html
from prostodevatlas_core.exporters.json import to_json

ROOT = Path(__file__).parents[2]


def test_graph(shop):
    assert pairs(analyze_project(shop)) == {
        ("shop.main", "shop.catalog.service"),
        ("shop.main", "shop.orders.api"),
        ("shop.cli", "shop.settings"),
        ("shop.cli", "shop.catalog.service"),
        ("shop.orders.api", "shop.orders.models"),
        ("shop.orders.api", "shop.orders.service"),
        ("shop.orders.models", "shop.orders.service"),
        ("shop.orders.service", "shop.orders.models"),
        ("shop.orders.service", "shop.payments.gateway"),
        ("shop.payments.gateway", "shop.settings"),
        ("shop.payments.gateway", "shop.payments.receipts"),
        ("shop.payments.receipts", "shop.payments.gateway"),
        ("shop.catalog.service", "shop.catalog.repository"),
        ("shop.catalog.repository", "shop.catalog.service"),
        ("plugins.reports.sales", "plugins.reports.layout"),
        ("scripts.export", "scripts.helpers"),
        ("scripts.export", "plugins.reports.sales"),
        ("tests.test_orders", "shop.orders.service"),
    }


def test_findings(shop):
    result = analyze_project(shop)
    assert [(cycle.strength, len(cycle.modules)) for cycle in result.cycles] == [
        ("import_time", 2),
        ("deferred", 2),
        ("type_only", 2),
    ]
    assert {entry.path: entry.confidence for entry in result.entry_points} == {
        "shop/cli.py": "high",
        "shop/main.py": "medium",
    }
    external = {i.name for i in result.external_dependencies if i.kind == "external"}
    assert external == {"fastapi", "sqlalchemy"}
    assert [item.reason for item in result.unresolved_imports] == ["dynamic"]


def test_broken_file_does_not_stop_the_analysis(shop):
    result = analyze_project(shop)
    [warning] = result.warnings
    assert (warning.code, warning.path, warning.line) == ("syntax_error", "shop/broken.py", 1)
    [node] = [node for node in result.nodes if node.path == "shop/broken.py"]
    assert not node.parsed


def test_json_matches_the_published_schema(shop):
    schema = json.loads((ROOT / "schemas/analysis-v1.schema.json").read_text("utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads(to_json(analyze_project(shop))), schema)


def test_published_schema_matches_the_models():
    script = runpy.run_path(str(ROOT / "scripts/update_schema.py"))
    assert script["SCHEMA_PATH"].read_text("utf-8") == script["render_schema"]()


def test_output_is_reproducible(shop):
    first, second = analyze_project(shop), analyze_project(shop)
    assert to_json(first) == to_json(second)
    assert to_html(first) == to_html(second)


def test_nothing_private_in_the_output(shop):
    result = analyze_project(shop)
    for output in (to_json(result), to_html(result)):
        assert str(shop.parent) not in output
        assert "do not copy me" not in output


def test_no_network(shop, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the analysis tried to open a socket")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    to_html(analyze_project(shop))


def test_code_is_not_executed(make_project, tmp_path):
    trap = tmp_path / "executed"
    code = f"open({str(trap)!r}, 'w').close()\n"
    root = make_project(
        {"setup.py": code, "pkg/__init__.py": code, "pkg/a.py": code, "conftest.py": code}
    )
    analyze_project(root)
    assert not trap.exists()


def test_hostile_file_name_stays_data(make_project):
    name = "</script><img src=x onerror=alert(1)>.py"
    try:
        root = make_project({"a.py": "", name.replace("/", "_"): ""})
    except OSError:
        pytest.skip("the file system does not allow this name")
    page = to_html(analyze_project(root))
    assert "<img src=x" not in page


def test_large_project(make_project):
    size = 1500
    files = {
        f"pkg/part{n % 30}/m{n}.py": "".join(
            f"from pkg.part{k % 30} import m{k}\n" for k in range(n + 1, min(n + 6, size))
        )
        for n in range(size)
    }
    root = make_project(files)
    started = time.perf_counter()
    result = analyze_project(root)
    assert result.summary.modules == size
    assert result.summary.dependencies == sum(min(5, size - 1 - n) for n in range(size))
    assert time.perf_counter() - started < 30


def test_fatal_errors(tmp_path, make_project):
    with pytest.raises(AnalysisError) as error:
        analyze_project(tmp_path / "missing")
    assert error.value.code == "not_found"
    root = make_project({"readme.txt": ""})
    with pytest.raises(AnalysisError) as error:
        analyze_project(root / "readme.txt")
    assert error.value.code == "not_a_directory"
    with pytest.raises(AnalysisError) as error:
        analyze_project(root)
    assert error.value.code == "no_python_files"


def test_too_large_file_is_reported(make_project):
    root = make_project({"a.py": "", "big.py": "x = 1\n" * 100})
    result = analyze_project(root, AnalysisOptions(max_file_bytes=100))
    assert [(item.code, item.path) for item in result.warnings] == [("too_large", "big.py")]
