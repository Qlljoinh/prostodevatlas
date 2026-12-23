"""How imports are classified. Each test is a small project."""

from __future__ import annotations

from helpers import pairs


def unresolved(result):
    return {(item.target, item.reason) for item in result.unresolved_imports}


def external(result):
    return {item.name for item in result.external_dependencies if item.kind == "external"}


def test_from_package_import_module_points_to_the_module(analyze):
    result = analyze(
        {
            "pkg/__init__.py": "VERSION = 1",
            "pkg/a.py": "",
            "main.py": "from pkg import a, VERSION",
        }
    )
    assert pairs(result) == {("main", "pkg.a"), ("main", "pkg")}


def test_relative_imports(analyze):
    result = analyze(
        {
            "pkg/__init__.py": "from .a import x",
            "pkg/a.py": "from .sub import deep\nfrom . import b",
            "pkg/b.py": "from ... import too_far",
            "pkg/sub/__init__.py": "",
            "pkg/sub/deep.py": "from ..b import y\nfrom .missing import z",
        }
    )
    assert pairs(result) == {
        ("pkg", "pkg.a"),
        ("pkg.a", "pkg.sub.deep"),
        ("pkg.a", "pkg.b"),
        ("pkg.sub.deep", "pkg.b"),
    }
    assert unresolved(result) == {
        ("...", "relative_beyond_root"),
        (".missing", "module_not_found"),
    }


def test_src_layout(analyze):
    result = analyze(
        {
            "src/app/__init__.py": "",
            "src/app/core.py": "",
            "src/single.py": "import app.core",
            "tests/test_core.py": "from app import core",
        }
    )
    assert pairs(result) == {("src.single", "src.app.core"), ("tests.test_core", "src.app.core")}
    assert {node.module for node in result.nodes} == {
        "app",
        "app.core",
        "single",
        "tests.test_core",
    }
    assert {edge.resolution for edge in result.edges} == {"exact"}


def test_src_used_as_a_package(analyze):
    result = analyze({"src/main.py": "from src.services.user import x", "src/services/user.py": ""})
    assert pairs(result) == {("src.main", "src.services.user")}
    assert {node.module for node in result.nodes} == {"src.main", "src.services.user"}


def test_namespace_package(analyze):
    result = analyze({"ns/one/a.py": "import ns.two.b", "ns/two/b.py": ""})
    assert pairs(result) == {("ns.one.a", "ns.two.b")}


def test_directory_without_init_does_not_hide_an_installed_package(analyze):
    result = analyze({"alembic/env.py": "from alembic import context", "main.py": "import alembic"})
    assert pairs(result) == set()
    assert external(result) == {"alembic"}


def test_nested_project_in_a_monorepo(analyze):
    files = {
        f"services/{name}/{path}": content
        for name in ("one", "two")
        for path, content in {
            "requirements.txt": "",
            "app/__init__.py": "",
            "app/main.py": "from app import db",
            "app/db.py": "",
        }.items()
    }
    files["tools/check.py"] = "import app.db"
    result = analyze(files)
    assert pairs(result) == {
        ("services.one.app.main", "services.one.app.db"),
        ("services.two.app.main", "services.two.app.db"),
    }
    [item] = result.unresolved_imports
    assert item.reason == "ambiguous"
    assert item.candidates == ["services.one.app.db", "services.two.app.db"]


def test_script_imports_its_neighbour(analyze):
    result = analyze({"scripts/run.py": "import helpers", "scripts/helpers.py": ""})
    [edge] = result.edges
    assert (edge.target, edge.resolution) == ("scripts.helpers", "heuristic")


def test_neighbour_inside_a_package(analyze):
    # A package is imported, not launched: "redis" is more likely the installed one.
    files = {"pkg/__init__.py": "", "pkg/redis.py": "import redis", "pkg/cache.py": "import redis"}
    result = analyze(files)
    assert pairs(result) == set()
    assert unresolved(result) == {("redis", "ambiguous_sibling")}
    assert external(result) == {"redis"}

    result = analyze({**files, "requirements.txt": "redis>=5\n"})
    assert unresolved(result) == set()
    assert external(result) == {"redis"}


def test_neighbour_of_a_launched_file_inside_a_package(analyze):
    result = analyze({"app/__init__.py": "", "app/main.py": "import utils", "app/utils.py": ""})
    [edge] = result.edges
    assert (edge.target, edge.resolution) == ("app.utils", "heuristic")


def test_standard_library(analyze):
    result = analyze(
        {
            "main.py": "import os.path, tomllib, distutils\nimport queue\nimport numpy",
            "pkg/__init__.py": "",
            "pkg/logging.py": "import logging",
            "queue.py": "",
        }
    )
    stdlib = {item.name for item in result.external_dependencies if item.kind == "stdlib"}
    assert stdlib == {"os", "tomllib", "distutils", "logging"}
    assert external(result) == {"numpy"}
    assert unresolved(result) == {("queue", "shadows_stdlib")}


def test_missing_submodule_is_not_called_external(analyze):
    result = analyze({"pkg/__init__.py": "", "main.py": "import pkg.gone\nfrom pkg.gone import x"})
    assert external(result) == set()
    assert unresolved(result) == {("pkg.gone", "module_not_found")}


def test_package_and_module_with_the_same_name(analyze):
    result = analyze({"a/b.py": "", "a/b/__init__.py": "", "main.py": "import a.b"})
    ids = {node.path: node.id for node in result.nodes}
    assert ids["a/b/__init__.py"] == "a.b"
    assert len(set(ids.values())) == 3
    assert pairs(result) == {("main", "a.b")}


def test_dynamic_import_with_a_known_name_is_a_guess(analyze):
    result = analyze({"main.py": "import importlib\nimportlib.import_module('b')", "b.py": ""})
    [edge] = result.edges
    assert edge.resolution == "heuristic"
    assert edge.locations[0].dynamic


def test_one_edge_keeps_every_location(analyze):
    result = analyze({"a.py": "import b\ndef f():\n    from b import x", "b.py": ""})
    [edge] = result.edges
    assert edge.strength == "import_time"
    assert [(p.line, p.strength, p.names) for p in edge.locations] == [
        (1, "import_time", []),
        (3, "deferred", ["x"]),
    ]
    assert result.dependencies_of("a") == result.dependents_of("b") == [edge]
