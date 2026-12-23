from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from prostodevatlas_core import AnalysisOptions, AnalysisResult, analyze_project

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def shop() -> Path:
    return FIXTURES / "shop"


@pytest.fixture
def make_project(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    """Create a project from {path: content}."""

    def make(files: dict[str, str]) -> Path:
        root = tmp_path / "project"
        for name, content in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return root

    return make


@pytest.fixture
def analyze(make_project) -> Callable[..., AnalysisResult]:
    def run(files: dict[str, str], **options) -> AnalysisResult:
        return analyze_project(make_project(files), AnalysisOptions(**options))

    return run
