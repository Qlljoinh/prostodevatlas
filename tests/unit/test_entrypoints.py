from __future__ import annotations


def entries(result):
    return {
        entry.path: (entry.confidence, [item.code for item in entry.evidence])
        for entry in result.entry_points
    }


def test_reasons_and_confidence(analyze):
    result = analyze(
        {
            "pyproject.toml": '[project]\nname="x"\n[project.scripts]\nrun = "pkg.cli:main"\n'
            'gone = "nowhere:main"\n',
            "pkg/__init__.py": "",
            "pkg/__main__.py": "",
            "pkg/cli.py": "",
            "pkg/app.py": "",
            "bot.py": "from aiogram import Dispatcher\ndp = Dispatcher()",
            "tool.py": "if __name__ == '__main__':\n    pass",
            "tests/test_x.py": "if __name__ == '__main__':\n    pass",
        }
    )
    assert entries(result) == {
        "pkg/__main__.py": ("high", ["dunder_main"]),
        "pkg/cli.py": ("high", ["declared_script"]),
        "tool.py": ("high", ["main_guard"]),
        "bot.py": ("medium", ["framework_app", "filename"]),
        "pkg/app.py": ("low", ["filename"]),
        "tests/test_x.py": ("high", ["main_guard"]),
    }
    assert result.entry_points[-1].is_test
    assert all(item.message for entry in result.entry_points for item in entry.evidence)
    [warning] = result.warnings
    assert warning.code == "script_target_not_found"


def test_setup_cfg_and_poetry(analyze):
    result = analyze(
        {
            "setup.cfg": "[options.entry_points]\nconsole_scripts =\n    one = pkg.one:main\n",
            "pyproject.toml": '[tool.poetry]\nname="p"\n[tool.poetry.scripts]\ntwo="pkg.two:main"',
            "pkg/one.py": "",
            "pkg/two.py": "",
        }
    )
    assert set(entries(result)) == {"pkg/one.py", "pkg/two.py"}
    assert result.project.name == "p"


def test_broken_config_is_a_warning(analyze):
    result = analyze({"pyproject.toml": "token = 'secret' oops", "a.py": ""})
    [warning] = result.warnings
    assert warning.code == "bad_config"
    assert "secret" not in warning.message
