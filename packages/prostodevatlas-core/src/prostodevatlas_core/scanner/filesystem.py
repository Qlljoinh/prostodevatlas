"""Walks the project directory. Reads names only, never follows symbolic links."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from prostodevatlas_core.graph.models import AnalysisWarning, ExcludedPath
from prostodevatlas_core.scanner.filters import AMBIGUOUS_DIRS, REPORT_DIR, PathFilter


@dataclass(frozen=True)
class ScannedFile:
    path: str
    """POSIX path relative to the project root."""
    absolute: Path


@dataclass
class ScanResult:
    files: list[ScannedFile] = field(default_factory=list)
    excluded: list[ExcludedPath] = field(default_factory=list)
    warnings: list[AnalysisWarning] = field(default_factory=list)


def scan(root: Path, path_filter: PathFilter, *, use_gitignore: bool = True) -> ScanResult:
    """Collect files under ``root`` in a stable order."""
    result = ScanResult()
    pending: list[tuple[Path, str]] = [(root, "")]
    while pending:
        directory, relative_dir = pending.pop()
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError as error:
            result.warnings.append(_unreadable(relative_dir or ".", error))
            continue

        if use_gitignore:
            _load_gitignore(entries, relative_dir, path_filter, result)

        for entry in entries:
            if entry.name == REPORT_DIR:
                continue  # not listed as excluded: the second run must equal the first
            relative = _join(relative_dir, entry.name)
            is_symlink = entry.is_symlink()
            is_dir = entry.is_dir(follow_symlinks=False)
            if is_symlink:
                result.excluded.append(ExcludedPath(path=relative, reason="symlink"))
                continue
            reason = path_filter.reason_to_skip(relative, is_dir=is_dir)
            if reason == "default" and _is_nested_package(entry, entries):
                reason = None
            if reason is None and is_dir and Path(entry.path, "pyvenv.cfg").is_file():
                reason = "virtualenv"
            if reason is not None:
                # Ignored files are routine (logs, caches); ignored directories may
                # hide code, so the user has to be able to see them.
                if is_dir:
                    result.excluded.append(ExcludedPath(path=relative + "/", reason=reason))
                continue
            if is_dir:
                pending.append((Path(entry.path), relative))
            elif entry.is_file(follow_symlinks=False):
                result.files.append(ScannedFile(relative, Path(entry.path)))

    result.files.sort(key=lambda item: item.path)
    result.excluded.sort(key=lambda item: item.path)
    result.warnings.sort(key=lambda item: item.path)
    return result


def _is_nested_package(entry: os.DirEntry[str], siblings: list[os.DirEntry[str]]) -> bool:
    """A package called "build" inside another package is source code, not build output."""
    return (
        entry.name in AMBIGUOUS_DIRS
        and any(sibling.name == "__init__.py" for sibling in siblings)
        and Path(entry.path, "__init__.py").is_file()
    )


def _join(directory: str, name: str) -> str:
    # File names on Linux are bytes and may be invalid UTF-8; reports must stay valid.
    printable = os.fsencode(name).decode("utf-8", "replace")
    return f"{directory}/{printable}" if directory else printable


def _load_gitignore(
    entries: list[os.DirEntry[str]], relative_dir: str, path_filter: PathFilter, result: ScanResult
) -> None:
    for entry in entries:
        if entry.name == ".gitignore" and entry.is_file(follow_symlinks=False):
            try:
                text = Path(entry.path).read_text("utf-8", "replace")
                path_filter.add_gitignore(relative_dir, text.splitlines())
            except (OSError, ValueError) as error:
                result.warnings.append(_unreadable(_join(relative_dir, entry.name), error))


def _unreadable(path: str, error: Exception) -> AnalysisWarning:
    # str(error) would contain the absolute path, so only the reason is kept.
    reason = getattr(error, "strerror", None) or type(error).__name__
    return AnalysisWarning(code="unreadable", path=path, message=reason)
