"""The command as a user runs it: a separate process."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest


@pytest.fixture
def project(shop, tmp_path):
    return shutil.copytree(shop, tmp_path / "shop")


def run(*args, cwd, lang="en"):
    return subprocess.run(
        [sys.executable, "-m", "prostodevatlas_cli", *map(str, args)],
        cwd=cwd,
        env={**os.environ, "PROSTO_DEV_ATLAS_LANG": lang, "PYTHONUTF8": "1"},
        capture_output=True,
        encoding="utf-8",
    )


def test_help_and_version(tmp_path):
    assert "analyze" in run("--help", cwd=tmp_path).stdout
    assert run("--version", cwd=tmp_path).stdout == "ProstoDevAtlas 0.1.0\n"


def test_default_run(project):
    done = run("analyze", ".", cwd=project)
    assert done.returncode == 0, done.stderr
    assert "Likely entry points" in done.stdout
    assert "shop/broken.py, line 1" in done.stdout
    report = project / "prosto-dev-atlas-report"
    assert sorted(file.name for file in report.iterdir()) == ["analysis.json", "report.html"]


def test_russian_output(project):
    assert "Вероятные точки входа" in run("analyze", cwd=project, lang="ru_RU.UTF-8").stdout


@pytest.mark.parametrize("output", ["prosto-dev-atlas-report", "docs/map", "."])
def test_second_run_ignores_its_own_files(project, output):
    contents = []
    for _ in range(2):
        assert run("analyze", ".", "--output", output, cwd=project).returncode == 0
        folder = project / output
        contents.append([(folder / f).read_bytes() for f in ("analysis.json", "report.html")])
    assert contents[0] == contents[1]


def test_format_output_and_exclude(project, tmp_path):
    done = run(
        "analyze", project, "--format", "json", "--output", "out", "--exclude", "tests,scripts",
        cwd=tmp_path,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert [file.name for file in (tmp_path / "out").iterdir()] == ["analysis.json"]
    data = json.loads((tmp_path / "out/analysis.json").read_text("utf-8"))
    assert not [n for n in data["nodes"] if n["path"].startswith(("tests/", "scripts/"))]
    assert {(item["path"], item["reason"]) for item in data["excluded"]} == {
        ("tests/", "user"),
        ("scripts/", "user"),
    }


def test_json_to_stdout_is_clean(project):
    done = run("analyze", ".", "--format", "json", "--output", "-", cwd=project)
    assert json.loads(done.stdout)["schema_version"] == "1.0"
    assert "Entry points" in done.stderr
    assert not (project / "prosto-dev-atlas-report").exists()


@pytest.mark.parametrize(
    ("args", "code", "message"),
    [
        (["missing"], 1, "Directory not found: missing"),
        ([".", "--output", "pyproject.toml"], 1, "existing file"),
        ([".", "--output", "-"], 2, "only with --format json"),
        ([".", "--exclude", "*.py"], 1, "No Python files"),
        ([".", "--format", "pdf"], 2, "pdf"),
    ],
)
def test_errors(project, args, code, message):
    done = run("analyze", *args, cwd=project)
    assert done.returncode == code
    assert message in done.stderr
    assert "Traceback" not in done.stderr
