"""Decides which paths stay out of the analysis, and why."""

from __future__ import annotations

from collections.abc import Iterable

from pathspec import GitIgnoreSpec

# Directory where the CLI puts its own results. Never scanned.
REPORT_DIR = "prosto-dev-atlas-report"

DEFAULT_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "__pypackages__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".eggs",
        "site-packages",
        "node_modules",
        "dist",
        "build",
        ".terraform",
    }
)

# Names from the list above that are also reasonable names for a real package.
AMBIGUOUS_DIRS = frozenset({"build", "dist", "env"})


class PathFilter:
    """Combines built-in rules, user patterns and nested .gitignore files.

    Priority, highest first: ``exclude`` patterns, ``include`` patterns,
    built-in directory names, .gitignore.
    """

    def __init__(self, exclude: Iterable[str] = (), include: Iterable[str] = ()) -> None:
        self._exclude = GitIgnoreSpec.from_lines(exclude)
        self._include = GitIgnoreSpec.from_lines(include)
        self._gitignores: dict[str, GitIgnoreSpec] = {}

    def add_gitignore(self, directory: str, lines: Iterable[str]) -> None:
        """Register the .gitignore found in ``directory`` ('' for the root)."""
        self._gitignores[directory] = GitIgnoreSpec.from_lines(lines)

    def reason_to_skip(self, path: str, *, is_dir: bool) -> str | None:
        """Return the exclusion reason for a relative POSIX path, or None to keep it."""
        probe = path + "/" if is_dir else path
        if self._exclude.match_file(probe):
            return "user"
        if self._include.match_file(probe):
            return None
        if is_dir and path.rpartition("/")[2] in DEFAULT_EXCLUDED_DIRS:
            return "default"
        if self._is_gitignored(probe):
            return "gitignore"
        return None

    def _is_gitignored(self, probe: str) -> bool:
        # The .gitignore closest to the file wins, exactly as in git.
        directory = probe.rstrip("/").rpartition("/")[0]
        while True:
            spec = self._gitignores.get(directory)
            if spec is not None:
                relative = probe[len(directory) + 1 :] if directory else probe
                verdict = spec.check_file(relative).include
                if verdict is not None:
                    return verdict
            if not directory:
                return False
            directory = directory.rpartition("/")[0]
