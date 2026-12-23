from __future__ import annotations

from prostodevatlas_core.parsers.python_ast import PythonAstParser


def parse(source: str):
    return PythonAstParser().parse("module.py", source.encode())


def test_import_forms():
    parsed = parse(
        "import os.path, json as j\nfrom a.b import c, d as e\nfrom . import f\nfrom ..g import *\n"
    )
    assert [(i.line, i.level, i.module, i.names) for i in parsed.imports] == [
        (1, 0, "json", ()),
        (1, 0, "os.path", ()),
        (2, 0, "a.b", ("c", "d")),
        (3, 1, "", ("f",)),
        (4, 2, "g", ("*",)),
    ]


def test_strength_depends_on_when_the_import_runs():
    parsed = parse(
        "import typing\n"
        "try:\n"
        "    import fast\n"
        "except ImportError:\n"
        "    import slow\n"
        "if typing.TYPE_CHECKING:\n"
        "    import types_only\n"
        "else:\n"
        "    import runtime\n"
        "class A:\n"
        "    import in_class\n"
        "    def method(self):\n"
        "        import lazy\n"
        "if not typing.TYPE_CHECKING:\n"
        "    import runtime_two\n"
        "match 1:\n"
        "    case 1:\n"
        "        import in_case\n"
    )
    strengths = {item.module: item.strength for item in parsed.imports}
    assert strengths.pop("types_only") == "type_only"
    assert strengths.pop("lazy") == "deferred"
    assert set(strengths.values()) == {"import_time"}
    assert {"fast", "slow", "runtime", "in_class", "runtime_two", "in_case"} <= set(strengths)


def test_syntax_error_has_a_position_and_no_source_text():
    failure = parse("x = 1\ny = = 'my password'\n").failure
    assert (failure.code, failure.line) == ("syntax_error", 2)
    assert failure.column
    assert "password" not in failure.message


def test_encoding_declaration_and_bom():
    for source in (
        "# -*- coding: cp1251 -*-\nname = 'Привет'\nimport os\n".encode("cp1251"),
        "import os\n".encode("utf-8-sig"),
    ):
        parsed = PythonAstParser().parse("module.py", source)
        assert parsed.failure is None
        assert [item.module for item in parsed.imports] == ["os"]


def test_broken_bytes_are_reported():
    for source in (b"import os\x00", b"name = '\xff\xfe'"):
        assert PythonAstParser().parse("module.py", source).failure is not None


def test_very_long_elif_chain():
    branches = "".join(f"elif x == {n}:\n    import m{n}\n" for n in range(500))
    parsed = parse("if x == -1:\n    pass\n" + branches)
    assert parsed.failure or len(parsed.imports) == 500


def test_dynamic_imports():
    parsed = parse(
        "import importlib\n"
        "from importlib import import_module as load\n"
        "importlib.import_module('a.b')\n"
        "load('.c', __package__)\n"
        "__import__('d')\n"
        "def f(name):\n"
        "    return load(name)\n"
        "load('.x', name)\n"
    )
    dynamic = [(i.line, i.level, i.module) for i in parsed.imports if i.dynamic]
    assert dynamic == [(3, 0, "a.b"), (4, 1, "c"), (5, 0, "d")]
    assert parsed.unresolvable_dynamic_lines == [7, 8]


def test_main_guard_variants():
    assert parse("if __name__ == '__main__':\n    pass").main_guard_line == 1
    assert parse("x = 1\nif '__main__' == __name__ and x:\n    pass").main_guard_line == 2
    assert parse("if __name__ != '__main__':\n    pass").main_guard_line is None
    assert parse("if name == '__main__':\n    pass").main_guard_line is None


def test_framework_app_needs_the_right_import():
    found = parse("from fastapi import FastAPI as F\napp = F()").app_objects
    assert [(item.framework, item.line) for item in found] == [("FastAPI", 2)]
    assert parse("import flask\napp: object = flask.Flask(__name__)").app_objects
    assert not parse("class FastAPI: ...\napp = FastAPI()").app_objects
    assert not parse("from mine import Flask\napp = Flask()").app_objects
