"""Works out what each import refers to.

The interpreter knows ``sys.path``; static analysis has to infer it. The rules, in order:

1. Relative imports are resolved by file location. This is exact.
2. Absolute imports are looked up in *source roots*: directories that plausibly are on
   ``sys.path``. Roots that contain the importing file are tried first.
3. Everything that rests on a guess is marked ``heuristic``.
4. When several answers fit, the import is reported as unresolved. It is never guessed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from prostodevatlas_core.analyzers.project_config import ProjectConfig, normalize_distribution
from prostodevatlas_core.analyzers.stdlib_names import STDLIB_NAMES
from prostodevatlas_core.parsers.base import ParsedFile, RawImport

Parts = tuple[str, ...]

_ROOT_MARKERS = frozenset(
    {"pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile", "manage.py"}
)
_LAUNCH_NAMES = frozenset({"main.py", "app.py", "manage.py", "bot.py", "__main__.py"})


@dataclass(frozen=True)
class Resolved:
    category: Literal["internal", "external", "stdlib", "unknown"]
    target: str = ""
    """File path for internal modules, top-level name for external and stdlib ones."""
    names: tuple[str, ...] = ()
    exact: bool = True
    reason: str = ""
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Match:
    """Result of looking up one import in one place."""

    targets: dict[str, tuple[str, ...]]
    """File path -> names taken from it."""
    missing: tuple[str, ...] = ()


class ModuleIndex:
    """Python files of the project, addressable by package path."""

    def __init__(self, python_files: Iterable[str]) -> None:
        self.modules: dict[Parts, str] = {}
        self.packages: dict[Parts, str] = {}
        self.directories: set[Parts] = {()}
        self._by_last_name: dict[str, list[Parts]] = defaultdict(list)
        for path in python_files:
            *directory, filename = path.split("/")
            parent = tuple(directory)
            if filename == "__init__.py":
                self.packages[parent] = path
                if parent:
                    self._by_last_name[parent[-1]].append(parent)
            else:
                name = filename.removesuffix(".py")
                self.modules[(*parent, name)] = path
                self._by_last_name[name].append((*parent, name))
            for depth in range(len(parent) + 1):
                self.directories.add(parent[:depth])

    def file_at(self, parts: Parts) -> str | None:
        """A package wins over a module with the same name, as in Python."""
        return self.packages.get(parts) or self.modules.get(parts)

    def package_root(self, directory: Parts) -> Parts:
        """First directory above the regular package that contains ``directory``."""
        while directory in self.packages and directory:
            directory = directory[:-1]
        return directory

    def ending_with(self, tail: Parts) -> list[Parts]:
        return [
            parts
            for parts in self._by_last_name.get(tail[-1], ())
            if len(parts) > len(tail) and parts[-len(tail) :] == tail
        ]


class ImportResolver:
    def __init__(
        self,
        all_files: Iterable[str],
        parsed_files: Iterable[ParsedFile],
        config: ProjectConfig,
    ) -> None:
        parsed_files = list(parsed_files)
        self.index = ModuleIndex(item.path for item in parsed_files)
        self._declared = config.dependencies
        self._strong_roots = self._find_strong_roots(all_files, parsed_files, config)
        derived = {self.index.package_root(package) for package in self.index.packages}
        self._roots = self._strong_roots | derived
        self._launch_dirs = {
            tuple(item.path.split("/")[:-1])
            for item in parsed_files
            if item.main_guard_line is not None or item.path.split("/")[-1] in _LAUNCH_NAMES
        }

    def _find_strong_roots(
        self, all_files: Iterable[str], parsed_files: list[ParsedFile], config: ProjectConfig
    ) -> set[Parts]:
        roots: set[Parts] = {()}
        for path in all_files:
            *directory, filename = path.split("/")
            if filename in _ROOT_MARKERS and tuple(directory) not in self.index.packages:
                roots.add(tuple(directory))
        roots.update(tuple(root.split("/")) if root else () for root in config.source_roots)
        # "from src.x import y" means that src is a package there, not a source root.
        src_is_package = any(
            item.level == 0 and item.module.partition(".")[0] == "src"
            for parsed in parsed_files
            for item in parsed.imports
        )
        if not src_is_package:
            roots.update(
                parts
                for parts in self.index.directories
                if parts and parts[-1] == "src" and parts not in self.index.packages
            )
        return roots

    def module_name(self, path: str) -> str:
        """Dotted name the file is most likely imported by."""
        parts = self._parts(path)
        directory = tuple(path.split("/")[:-1])
        root = self.index.package_root(directory)
        while root not in self._roots:
            root = root[:-1]
        return ".".join(parts[len(root) :]) or parts[-1] if parts else "__init__"

    @staticmethod
    def _parts(path: str) -> Parts:
        *directory, filename = path.split("/")
        if filename == "__init__.py":
            return tuple(directory)
        return (*directory, filename.removesuffix(".py"))

    # --- Resolution ---------------------------------------------------------------

    def resolve(self, importer: str, item: RawImport) -> list[Resolved]:
        directory = tuple(importer.split("/")[:-1])
        if item.level:
            return self._resolve_relative(directory, item)
        return self._resolve_absolute(importer, directory, item)

    def _resolve_relative(self, directory: Parts, item: RawImport) -> list[Resolved]:
        ups = item.level - 1
        if ups > len(directory):
            return [Resolved("unknown", item.text, item.names, reason="relative_beyond_root")]
        base = directory[: len(directory) - ups]
        match = self._look_up(base, item)
        if match is None:
            return [Resolved("unknown", item.text, item.names, reason="module_not_found")]
        return self._to_resolved(match, item, exact=True)

    def _resolve_absolute(self, importer: str, directory: Parts, item: RawImport) -> list[Resolved]:
        top = item.module.partition(".")[0]
        inside_package = directory in self.index.packages
        above = [directory[:depth] for depth in range(len(directory), -1, -1)]
        near = [root for root in above if root in self._roots]
        if not inside_package and directory not in near:
            # Python puts the directory of a launched script on sys.path.
            near.insert(0, directory)

        for root in near:
            match = self._look_up(root, item)
            if match is None:
                continue
            if top in STDLIB_NAMES:
                candidates = tuple(sorted(match.targets))
                return [Resolved("unknown", top, reason="shadows_stdlib", candidates=candidates)]
            exact = root in self._strong_roots or (
                inside_package and root == self.index.package_root(directory)
            )
            return self._to_resolved(match, item, exact=exact)

        if top in STDLIB_NAMES:
            return [Resolved("stdlib", top)]

        claimed = any(self.index.file_at((*root, top)) for root in near)
        if claimed:
            return [Resolved("unknown", item.text, item.names, reason="module_not_found")]

        far = [root for root in self._roots if root not in near]
        matches = {root: match for root in far if (match := self._look_up(root, item))}
        if not matches:
            matches = self._match_by_tail(item)
        if len({tuple(sorted(match.targets)) for match in matches.values()}) > 1:
            candidates = tuple(sorted({path for m in matches.values() for path in m.targets}))
            return [Resolved("unknown", item.text, reason="ambiguous", candidates=candidates)]
        if matches:
            root, match = min(matches.items())
            return self._to_resolved(match, item, exact=root in self._strong_roots)

        if inside_package:
            sibling = self._sibling(importer, directory, item)
            if sibling:
                return sibling
        if top == "test":  # CPython's own test suite; not in the list of stdlib names
            return [Resolved("stdlib", top)]
        return [Resolved("external", top)]

    def _look_up(self, root: Parts, item: RawImport) -> _Match | None:
        """Find the import under ``root``; None when nothing concrete is there."""
        base = root + tuple(part for part in item.module.split(".") if part)
        file = self.index.file_at(base)
        if not item.is_from:
            return _Match({file: ()}) if file else None

        targets: dict[str, tuple[str, ...]] = {}
        missing: list[str] = []
        for name in item.names:
            # "from package import module" depends on the module, not on the package.
            submodule = None
            if name != "*" and (file is None or base in self.index.packages):
                submodule = self.index.file_at((*base, name))
            target = submodule or file
            if target is None:
                missing.append(name)
            else:
                targets[target] = (*targets.get(target, ()), name)
        # A directory without __init__.py proves nothing by itself: an installed package
        # with the same name would win ("alembic/env.py" next to "from alembic import op").
        return _Match(targets, tuple(missing)) if targets else None

    def _match_by_tail(self, item: RawImport) -> dict[Parts, _Match]:
        """Look for the module anywhere in the tree, as if some directory were a root."""
        module = tuple(item.module.split("."))
        tails = [module, *((*module, name) for name in item.names if name != "*")]
        matches = {}
        for tail in tails:
            if len(tail) < 2:
                continue  # a single common word would match by accident
            for parts in self.index.ending_with(tail):
                root = parts[: len(parts) - len(tail)]
                match = self._look_up(root, item)
                if match and root not in self.index.packages:
                    matches[root] = match
        return matches

    def _sibling(self, importer: str, directory: Parts, item: RawImport) -> list[Resolved] | None:
        """``import utils`` next to utils.py inside a package.

        Works only when a file of the package is launched directly. Otherwise the name
        belongs to an installed distribution.
        """
        top = item.module.partition(".")[0]
        match = self._look_up(directory, item)
        if match is None or importer in match.targets:
            return None
        if normalize_distribution(top) in self._declared:
            return None
        if directory in self._launch_dirs:
            return self._to_resolved(match, item, exact=False)
        candidates = tuple(sorted(match.targets))
        return [Resolved("unknown", item.text, reason="ambiguous_sibling", candidates=candidates)]

    @staticmethod
    def _to_resolved(match: _Match, item: RawImport, *, exact: bool) -> list[Resolved]:
        exact = exact and not item.dynamic
        resolved = [
            Resolved("internal", target, names, exact=exact)
            for target, names in match.targets.items()
        ]
        if match.missing:
            separator = "" if not item.module else "."
            resolved.extend(
                Resolved("unknown", f"{item.text}{separator}{name}", reason="module_not_found")
                for name in match.missing
            )
        return resolved
