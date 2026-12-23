"""The normalized analysis result: the only contract between the core and its consumers.

JSON, HTML and (later) the cloud API are all produced from these models. The models hold
metadata only: no source code, no absolute paths, no environment data.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0"

Strength = Literal["import_time", "deferred", "type_only"]
Confidence = Literal["high", "medium", "low"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolInfo(_Model):
    name: Literal["ProstoDevAtlas"] = "ProstoDevAtlas"
    version: str
    python_grammar: str = Field(
        description="Python version whose grammar was used to parse the files, e.g. '3.13'."
    )


class ProjectInfo(_Model):
    name: str
    root_label: Literal["."] = "."
    language: Literal["python"] = "python"


class Summary(_Model):
    files: int = Field(description="All files seen after exclusions, Python or not.")
    modules: int
    lines: int = Field(description="Total number of lines in Python files.")
    dependencies: int = Field(description="Number of edges between project modules.")
    internal_imports: int
    external_imports: int
    stdlib_imports: int
    unknown_imports: int
    entry_points: int
    cycles: int
    warnings: int


class Node(_Model):
    id: str = Field(description="Dotted path from the project root. Unique and stable.")
    label: str
    module: str = Field(description="Name the module is most likely imported by.")
    path: str = Field(description="POSIX path relative to the project root.")
    package: str = Field(description="Directory of the file; empty for the project root.")
    kind: Literal["python_module", "python_package"]
    lines: int
    is_test: bool = Field(description="Heuristic, based on the file location and name.")
    parsed: bool = Field(description="False when the file could not be parsed.")


class ImportLocation(_Model):
    path: str
    line: int
    names: list[str] = Field(description="Names taken from the module by 'from x import ...'.")
    strength: Strength
    relative: bool = Field(description="Written with leading dots, so it breaks if the file moves.")
    dynamic: bool = Field(description="Import made through importlib or __import__.")


class Edge(_Model):
    source: str
    target: str
    kind: Literal["imports"] = "imports"
    strength: Strength = Field(
        description=(
            "Strongest of all locations. import_time: runs when the module is imported; "
            "deferred: inside a function; type_only: under TYPE_CHECKING."
        )
    )
    resolution: Literal["exact", "heuristic"]
    locations: list[ImportLocation]


class ExternalDependency(_Model):
    name: str
    kind: Literal["external", "stdlib"]
    imported_by: list[str]


class UnresolvedImport(_Model):
    source: str
    target: str = Field(description="Import as written; '<dynamic>' when computed at runtime.")
    reason: Literal[
        "module_not_found",
        "relative_beyond_root",
        "ambiguous",
        "ambiguous_sibling",
        "shadows_stdlib",
        "dynamic",
    ]
    candidates: list[str] = Field(description="Node ids that could match, if any.")
    path: str
    line: int


class Evidence(_Model):
    code: Literal["main_guard", "dunder_main", "declared_script", "framework_app", "filename"]
    confidence: Confidence
    message: str
    detail: str = ""
    path: str
    line: int | None = None


class EntryPoint(_Model):
    module: str
    path: str
    confidence: Confidence
    is_test: bool
    evidence: list[Evidence]


class Cycle(_Model):
    id: str
    strength: Strength = Field(
        description="Weakest import that is still needed to close the cycle."
    )
    modules: list[str] = Field(description="All modules that can reach each other.")
    example: list[str] = Field(description="One shortest cycle; the last item imports the first.")


class AnalysisWarning(_Model):
    code: Literal[
        "syntax_error",
        "unreadable",
        "too_large",
        "too_complex",
        "bad_config",
        "script_target_not_found",
    ]
    path: str
    line: int | None = None
    column: int | None = None
    message: str


class ExcludedPath(_Model):
    path: str
    reason: Literal["default", "virtualenv", "gitignore", "user", "symlink"]


class AnalysisResult(_Model):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    tool: ToolInfo
    project: ProjectInfo
    summary: Summary
    nodes: list[Node]
    edges: list[Edge]
    entry_points: list[EntryPoint]
    cycles: list[Cycle]
    external_dependencies: list[ExternalDependency]
    unresolved_imports: list[UnresolvedImport]
    excluded: list[ExcludedPath]
    warnings: list[AnalysisWarning]

    def dependencies_of(self, node_id: str) -> list[Edge]:
        """Outgoing edges: what the module imports."""
        return [edge for edge in self.edges if edge.source == node_id]

    def dependents_of(self, node_id: str) -> list[Edge]:
        """Incoming edges: who imports the module."""
        return [edge for edge in self.edges if edge.target == node_id]
