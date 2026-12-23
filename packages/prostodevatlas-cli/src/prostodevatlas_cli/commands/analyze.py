"""The ``analyze`` command: runs the core, writes files, prints a summary."""

from __future__ import annotations

import re
import sys
import time
import webbrowser
from enum import StrEnum
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from prostodevatlas_core import AnalysisError, AnalysisOptions, AnalysisResult, analyze_project
from prostodevatlas_core.exporters.html import to_html
from prostodevatlas_core.exporters.json import to_json
from prostodevatlas_core.graph.models import AnalysisWarning
from prostodevatlas_core.scanner.filters import REPORT_DIR
from rich.console import Console
from rich.progress import Progress
from rich.text import Text

from prostodevatlas_cli.messages import text

JSON_NAME = "analysis.json"
HTML_NAME = "report.html"
_LIST_LIMIT = 5


class Format(StrEnum):
    all = "all"
    html = "html"
    json = "json"


def analyze(
    path: Annotated[Path, typer.Argument(help=text("path_help"))] = Path("."),
    output_format: Annotated[
        Format, typer.Option("--format", "-f", help=text("format_help"))
    ] = Format.all,
    output: Annotated[Path, typer.Option("--output", "-o", help=text("output_help"))] = Path(
        REPORT_DIR
    ),
    exclude: Annotated[
        list[str] | None,
        typer.Option("--exclude", "-e", metavar="<patterns>", help=text("exclude_help")),
    ] = None,
    include: Annotated[
        list[str] | None,
        typer.Option("--include", "-i", metavar="<patterns>", help=text("include_help")),
    ] = None,
    no_gitignore: Annotated[
        bool, typer.Option("--no-gitignore", help=text("no_gitignore_help"))
    ] = False,
    open_report: Annotated[bool, typer.Option("--open", help=text("open_help"))] = False,
) -> None:
    to_stdout = str(output) == "-"
    # The summary moves to stderr when stdout carries JSON for another program.
    console = Console(stderr=to_stdout, highlight=False)
    if to_stdout and output_format is not Format.json:
        _fail(text("stdout_needs_json"), code=2)
    if not to_stdout and output.exists() and not output.is_dir():
        _fail(text("output_is_file", path=output))

    options = AnalysisOptions(
        exclude=(*_split(exclude), *([] if to_stdout else _own_files(path, output))),
        include=tuple(_split(include)),
        use_gitignore=not no_gitignore,
    )
    started = time.perf_counter()
    try:
        with Progress(console=Console(stderr=True), transient=True) as progress:
            task = progress.add_task(text("parsing"), total=None)
            result = analyze_project(
                path,
                options,
                on_progress=lambda done, total: progress.update(task, completed=done, total=total),
            )
    except AnalysisError as error:
        _fail(text(error.code, path=path))
    seconds = time.perf_counter() - started

    written = []
    if to_stdout:
        # Bytes, so that Windows neither changes the encoding nor the line endings.
        sys.stdout.buffer.write(to_json(result).encode("utf-8"))
        sys.stdout.buffer.flush()
    else:
        try:
            written = _write(result, output, output_format)
        except OSError as error:
            _fail(text("write_failed", reason=error))

    _print_summary(console, result, seconds)
    if written:
        console.print(f"\n{text('written')}:")
        for file in written:
            console.print(Text(f"  {file}"), soft_wrap=True)
    if open_report and any(file.name == HTML_NAME for file in written):
        webbrowser.open((output / HTML_NAME).resolve().as_uri())


def _split(values: list[str] | None) -> list[str]:
    return [item.strip() for value in values or [] for item in value.split(",") if item.strip()]


def _own_files(project: Path, output: Path) -> list[str]:
    """Patterns for earlier results, so that they are not counted as project files."""
    try:
        relative = output.resolve().relative_to(project.resolve())
    except ValueError:
        return []
    directory = "".join(f"/{part}" for part in relative.parts)
    directory = re.sub(r"([\\*?\[\]!# ])", r"\\\1", directory)
    return [f"{directory}/{JSON_NAME}", f"{directory}/{HTML_NAME}"]


def _write(result: AnalysisResult, output: Path, output_format: Format) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    written = []
    if output_format in (Format.all, Format.html):
        written.append(output / HTML_NAME)
        written[-1].write_text(to_html(result), encoding="utf-8", newline="\n")
    if output_format in (Format.all, Format.json):
        written.append(output / JSON_NAME)
        written[-1].write_text(to_json(result), encoding="utf-8", newline="\n")
    return written


def _fail(message: str, code: int = 1) -> NoReturn:
    Console(stderr=True, highlight=False).print(
        Text.assemble((f"{text('error')}: ", "bold red"), message), soft_wrap=True
    )
    raise typer.Exit(code)


def _print_summary(console: Console, result: AnalysisResult, seconds: float) -> None:
    summary = result.summary
    # Text objects are printed as is: names from the project are never read as markup.
    headline = text(
        "headline",
        name=result.project.name,
        files=summary.files,
        modules=summary.modules,
        seconds=f"{seconds:.1f}",
    )
    console.print(Text(headline, style="bold"))
    risky = [cycle for cycle in result.cycles if cycle.strength == "import_time"]
    note = f" ({text('cycles_import_time', count=len(risky))})" if result.cycles else ""
    counters = [
        (text("links"), str(summary.dependencies)),
        (text("entry_points"), str(summary.entry_points)),
        (text("cycles"), f"{summary.cycles}{note}"),
        (text("unknown"), str(summary.unknown_imports)),
    ]
    width = max(len(label) for label, _ in counters)
    for label, value in counters:
        console.print(Text(f"  {label:<{width}}  {value}"))

    starts = [entry for entry in result.entry_points if not entry.is_test]
    _print_list(
        console,
        text("likely_starts"),
        [f"{entry.path}  ({text(entry.confidence)})" for entry in starts],
    )
    modules = {node.id: node.path for node in result.nodes}
    _print_list(
        console,
        text("risky_cycles"),
        [" > ".join(modules[item] for item in [*c.example, c.example[0]]) for c in risky],
    )
    if result.warnings:
        _print_list(
            console,
            text("warnings", count=len(result.warnings)),
            [_warning_line(item) for item in result.warnings],
            style="yellow",
        )
        if any(item.code == "syntax_error" for item in result.warnings):
            hint = text("grammar_hint", version=result.tool.python_grammar)
            console.print(Text(f"  {hint}"))


def _warning_line(warning: AnalysisWarning) -> str:
    place = f", {text('line')} {warning.line}" if warning.line else ""
    return f"{warning.path}{place}: {warning.message}"


def _print_list(console: Console, title: str, items: list[str], style: str = "") -> None:
    if not items:
        return
    console.print(Text(f"\n{title}", style=style))
    for item in items[:_LIST_LIMIT]:
        console.print(Text(f"  {item}"), soft_wrap=True)
    if len(items) > _LIST_LIMIT:
        console.print(Text(f"  {text('and_more', count=len(items) - _LIST_LIMIT)}"))
