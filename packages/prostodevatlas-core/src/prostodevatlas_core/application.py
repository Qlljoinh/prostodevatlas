"""Public API of the core: a project directory in, a normalized result out."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import prostodevatlas_core
from prostodevatlas_core.analyzers.cycles import find_cycles
from prostodevatlas_core.analyzers.entrypoints import find_entry_points
from prostodevatlas_core.analyzers.imports import ImportResolver
from prostodevatlas_core.analyzers.project_config import read_project_config
from prostodevatlas_core.graph.builder import build_graph
from prostodevatlas_core.graph.models import (
    AnalysisResult,
    AnalysisWarning,
    ProjectInfo,
    Summary,
    ToolInfo,
)
from prostodevatlas_core.parsers.base import ParsedFile, ParseFailure, SourceParser
from prostodevatlas_core.parsers.python_ast import PythonAstParser
from prostodevatlas_core.scanner.filesystem import ScannedFile, scan
from prostodevatlas_core.scanner.filters import PathFilter

Progress = Callable[[int, int], None]
"""Called with (parsed files, all files to parse)."""


class AnalysisError(Exception):
    """The analysis cannot be done at all. ``code`` lets a UI translate the message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AnalysisOptions:
    exclude: tuple[str, ...] = ()
    """Extra .gitignore-style patterns to leave out."""
    include: tuple[str, ...] = ()
    """Patterns to analyze even though built-in rules or .gitignore would skip them."""
    use_gitignore: bool = True
    max_file_bytes: int = 5_000_000


def analyze_project(
    root: str | Path,
    options: AnalysisOptions | None = None,
    on_progress: Progress | None = None,
) -> AnalysisResult:
    """Analyze the project. Files are read and parsed, never imported or executed."""
    options = options or AnalysisOptions()
    root = Path(root).expanduser()
    if not root.exists():
        raise AnalysisError("not_found", f"path does not exist: {root}")
    if not root.is_dir():
        raise AnalysisError("not_a_directory", f"not a directory: {root}")
    root = root.resolve()

    path_filter = PathFilter(options.exclude, options.include)
    scanned = scan(root, path_filter, use_gitignore=options.use_gitignore)
    if not scanned.files and scanned.warnings and scanned.warnings[0].path == ".":
        raise AnalysisError("unreadable", f"cannot read {root}: {scanned.warnings[0].message}")

    parser: SourceParser = PythonAstParser()
    sources = [file for file in scanned.files if file.path.endswith(parser.extensions)]
    if not sources:
        raise AnalysisError("no_python_files", f"no Python files found in {root}")

    warnings = list(scanned.warnings)
    parsed_files: list[ParsedFile] = []
    for number, file in enumerate(sources, start=1):
        parsed_files.append(_parse(file, parser, options.max_file_bytes, warnings))
        if on_progress:
            on_progress(number, len(sources))

    config = read_project_config(scanned.files)
    warnings.extend(config.warnings)
    resolver = ImportResolver((file.path for file in scanned.files), parsed_files, config)
    graph = build_graph(parsed_files, resolver)
    cycles = find_cycles(graph.edges)
    entry_points, script_warnings = find_entry_points(parsed_files, graph, resolver, config)
    warnings.extend(script_warnings)
    warnings.sort(key=lambda item: (item.path, item.line or 0, item.message))

    return AnalysisResult(
        tool=ToolInfo(
            version=prostodevatlas_core.__version__,
            python_grammar=f"{sys.version_info.major}.{sys.version_info.minor}",
        ),
        project=ProjectInfo(name=config.name or root.name or "project"),
        summary=Summary(
            files=len(scanned.files),
            modules=len(graph.nodes),
            lines=sum(node.lines for node in graph.nodes),
            dependencies=len(graph.edges),
            internal_imports=graph.import_counts["internal"],
            external_imports=graph.import_counts["external"],
            stdlib_imports=graph.import_counts["stdlib"],
            unknown_imports=graph.import_counts["unknown"],
            entry_points=len(entry_points),
            cycles=len(cycles),
            warnings=len(warnings),
        ),
        nodes=graph.nodes,
        edges=graph.edges,
        entry_points=entry_points,
        cycles=cycles,
        external_dependencies=graph.external,
        unresolved_imports=graph.unresolved,
        excluded=scanned.excluded,
        warnings=warnings,
    )


def _parse(
    file: ScannedFile, parser: SourceParser, max_bytes: int, warnings: list[AnalysisWarning]
) -> ParsedFile:
    """Parse one file. A problem becomes a warning and never stops the analysis."""
    try:
        if file.absolute.stat().st_size > max_bytes:
            message = f"larger than {max_bytes // 1_000_000} MB, not parsed"
            warnings.append(AnalysisWarning(code="too_large", path=file.path, message=message))
            return _unparsed(file.path, "too_large", message)
        source = file.absolute.read_bytes()
    except OSError as error:
        message = error.strerror or type(error).__name__
        warnings.append(AnalysisWarning(code="unreadable", path=file.path, message=message))
        return _unparsed(file.path, "unreadable", message)

    parsed = parser.parse(file.path, source)
    if parsed.failure:
        warnings.append(
            AnalysisWarning(
                code=parsed.failure.code,
                path=file.path,
                line=parsed.failure.line,
                column=parsed.failure.column,
                message=parsed.failure.message,
            )
        )
    return parsed


def _unparsed(path: str, code: str, message: str) -> ParsedFile:
    return ParsedFile(path=path, failure=ParseFailure(code, message))
