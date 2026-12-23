"""Interface every language parser implements."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from prostodevatlas_core.graph.models import Strength


@dataclass(frozen=True)
class RawImport:
    """One imported module exactly as written in the source."""

    module: str
    line: int
    names: tuple[str, ...] = ()
    level: int = 0
    """Number of leading dots for a relative import."""
    strength: Strength = "import_time"
    dynamic: bool = False
    is_from: bool = False

    @property
    def text(self) -> str:
        return "." * self.level + self.module


@dataclass(frozen=True)
class AppObject:
    """A module-level framework application, e.g. ``app = FastAPI()``."""

    framework: str
    line: int


@dataclass(frozen=True)
class ParseFailure:
    code: str
    message: str
    line: int | None = None
    column: int | None = None


@dataclass
class ParsedFile:
    path: str
    lines: int = 0
    imports: list[RawImport] = field(default_factory=list)
    unresolvable_dynamic_lines: list[int] = field(default_factory=list)
    """Lines with dynamic imports whose target is computed at runtime."""
    main_guard_line: int | None = None
    app_objects: list[AppObject] = field(default_factory=list)
    failure: ParseFailure | None = None


class SourceParser(Protocol):
    """Turns the bytes of one file into facts. Must never execute the code."""

    language: str
    extensions: tuple[str, ...]

    def parse(self, path: str, source: bytes) -> ParsedFile: ...
