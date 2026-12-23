"""Guesses where the program starts, and always says why it thinks so."""

from __future__ import annotations

from prostodevatlas_core.analyzers.imports import ImportResolver
from prostodevatlas_core.analyzers.project_config import ProjectConfig
from prostodevatlas_core.graph.builder import Graph
from prostodevatlas_core.graph.models import (
    AnalysisWarning,
    Confidence,
    EntryPoint,
    Evidence,
)
from prostodevatlas_core.parsers.base import ParsedFile, RawImport

_CONFIDENCE_ORDER: dict[Confidence, int] = {"high": 0, "medium": 1, "low": 2}
_LAUNCH_FILES = frozenset({"main.py", "app.py", "manage.py", "bot.py"})


def find_entry_points(
    parsed_files: list[ParsedFile],
    graph: Graph,
    resolver: ImportResolver,
    config: ProjectConfig,
) -> tuple[list[EntryPoint], list[AnalysisWarning]]:
    evidence = {parsed.path: _evidence_in_file(parsed) for parsed in parsed_files}
    warnings = _add_declared_scripts(evidence, resolver, config)

    tests = {node.path for node in graph.nodes if node.is_test}
    entry_points = []
    for path, items in evidence.items():
        if not items:
            continue
        items.sort(key=lambda item: (_CONFIDENCE_ORDER[item.confidence], item.code, item.detail))
        entry_points.append(
            EntryPoint(
                module=graph.ids[path],
                path=path,
                confidence=items[0].confidence,
                is_test=path in tests,
                evidence=items,
            )
        )
    entry_points.sort(
        key=lambda item: (item.is_test, _CONFIDENCE_ORDER[item.confidence], item.path)
    )
    return entry_points, warnings


def _evidence_in_file(parsed: ParsedFile) -> list[Evidence]:
    path = parsed.path
    filename = path.rpartition("/")[2]
    found = []
    if parsed.main_guard_line is not None:
        found.append(
            Evidence(
                code="main_guard",
                confidence="high",
                message="has an 'if __name__ == \"__main__\"' block",
                path=path,
                line=parsed.main_guard_line,
            )
        )
    if filename == "__main__.py":
        found.append(
            Evidence(
                code="dunder_main",
                confidence="high",
                message="__main__.py runs with 'python -m'",
                path=path,
            )
        )
    for app in parsed.app_objects:
        found.append(
            Evidence(
                code="framework_app",
                confidence="medium",
                message=f"creates a {app.framework} application",
                detail=app.framework,
                path=path,
                line=app.line,
            )
        )
    if filename in _LAUNCH_FILES:
        found.append(
            Evidence(
                code="filename",
                confidence="low",
                message=f"files named {filename} are often launched directly",
                detail=filename,
                path=path,
            )
        )
    return found


def _add_declared_scripts(
    evidence: dict[str, list[Evidence]], resolver: ImportResolver, config: ProjectConfig
) -> list[AnalysisWarning]:
    warnings = []
    for script in config.scripts:
        # Resolve as if the packaging file itself imported the module.
        directory = script.config_path.rpartition("/")[0]
        importer = f"{directory}/setup.py" if directory else "setup.py"
        target = resolver.resolve(importer, RawImport(script.module, line=0))[0]
        if target.category != "internal":
            warnings.append(
                AnalysisWarning(
                    code="script_target_not_found",
                    path=script.config_path,
                    message=f"script '{script.name}' points to '{script.module}', "
                    "which was not found in the project",
                )
            )
            continue
        evidence[target.target].append(
            Evidence(
                code="declared_script",
                confidence="high",
                message=f"declared as the '{script.name}' command in {script.config_path}",
                detail=script.name,
                path=script.config_path,
            )
        )
    return warnings
