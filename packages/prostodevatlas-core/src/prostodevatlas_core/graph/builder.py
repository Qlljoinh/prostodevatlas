"""Builds the module graph from parsed files and resolved imports."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from prostodevatlas_core.analyzers.imports import ImportResolver
from prostodevatlas_core.graph.models import (
    Edge,
    ExternalDependency,
    ImportLocation,
    Node,
    Strength,
    UnresolvedImport,
)
from prostodevatlas_core.parsers.base import ParsedFile, RawImport

STRENGTH_ORDER: dict[Strength, int] = {"import_time": 0, "deferred": 1, "type_only": 2}

_TEST_PATH = re.compile(r"(^|/)(tests?|testing)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$")


@dataclass
class Graph:
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    external: list[ExternalDependency] = field(default_factory=list)
    unresolved: list[UnresolvedImport] = field(default_factory=list)
    import_counts: dict[str, int] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)
    """File path -> node id."""


def build_graph(parsed_files: list[ParsedFile], resolver: ImportResolver) -> Graph:
    graph = Graph(import_counts=dict.fromkeys(("internal", "external", "stdlib", "unknown"), 0))
    graph.ids = _assign_ids([item.path for item in parsed_files])
    for item in parsed_files:
        graph.nodes.append(_make_node(item, graph.ids[item.path], resolver))

    locations: dict[tuple[str, str], list[ImportLocation]] = defaultdict(list)
    guesses: dict[tuple[str, str], bool] = {}
    outside: dict[tuple[str, str], set[str]] = defaultdict(set)

    for parsed in parsed_files:
        source = graph.ids[parsed.path]
        for item in parsed.imports:
            for resolved in resolver.resolve(parsed.path, item):
                graph.import_counts[resolved.category] += 1
                if resolved.category == "internal":
                    target = graph.ids[resolved.target]
                    if target == source:
                        continue  # "from . import name" inside __init__.py; not a dependency
                    key = (source, target)
                    locations[key].append(_make_location(parsed.path, item, resolved.names))
                    guesses[key] = guesses.get(key, True) and not resolved.exact
                elif resolved.category == "unknown":
                    graph.unresolved.append(
                        UnresolvedImport(
                            source=source,
                            target=resolved.target,
                            reason=resolved.reason,
                            candidates=[graph.ids[path] for path in resolved.candidates],
                            path=parsed.path,
                            line=item.line,
                        )
                    )
                else:
                    outside[(resolved.category, resolved.target)].add(source)
        for line in parsed.unresolvable_dynamic_lines:
            graph.import_counts["unknown"] += 1
            graph.unresolved.append(
                UnresolvedImport(
                    source=source,
                    target="<dynamic>",
                    reason="dynamic",
                    candidates=[],
                    path=parsed.path,
                    line=line,
                )
            )

    for (source, target), places in sorted(locations.items()):
        places.sort(key=lambda place: (place.line, place.names))
        strength = min((place.strength for place in places), key=STRENGTH_ORDER.__getitem__)
        graph.edges.append(
            Edge(
                source=source,
                target=target,
                strength=strength,
                resolution="heuristic" if guesses[(source, target)] else "exact",
                locations=places,
            )
        )
    graph.external = [
        ExternalDependency(name=name, kind=kind, imported_by=sorted(modules))
        for (kind, name), modules in sorted(outside.items())
    ]
    graph.unresolved.sort(key=lambda item: (item.path, item.line, item.target))
    return graph


def _assign_ids(paths: list[str]) -> dict[str, str]:
    ids: dict[str, str] = {}
    taken: set[str] = set()
    # Packages first: "a/b/__init__.py" and "a/b.py" both want "a.b", Python picks the package.
    for path in sorted(paths, key=lambda item: (not item.endswith("__init__.py"), item)):
        stem = path.removesuffix(".py")
        if stem.endswith("/__init__"):
            stem = stem.removesuffix("/__init__")
        candidate = stem.replace("/", ".")
        ids[path] = candidate if candidate not in taken else path
        taken.add(ids[path])
    return ids


def _make_node(parsed: ParsedFile, node_id: str, resolver: ImportResolver) -> Node:
    directory, _, filename = parsed.path.rpartition("/")
    return Node(
        id=node_id,
        label=filename.removesuffix(".py"),
        module=resolver.module_name(parsed.path),
        path=parsed.path,
        package=directory,
        kind="python_package" if filename == "__init__.py" else "python_module",
        lines=parsed.lines,
        is_test=bool(_TEST_PATH.search(parsed.path)),
        parsed=parsed.failure is None,
    )


def _make_location(path: str, item: RawImport, names: tuple[str, ...]) -> ImportLocation:
    return ImportLocation(
        path=path,
        line=item.line,
        names=list(names),
        strength=item.strength,
        relative=item.level > 0,
        dynamic=item.dynamic,
    )
