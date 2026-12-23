"""Finds groups of modules that import each other in a circle.

Not every circle is a problem. A circle of module-level imports can fail at start-up;
one that goes through a function body or a TYPE_CHECKING block cannot. So the search runs
three times, adding weaker imports each time, and a group is reported at the first level
at which it appears.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

import networkx as nx

from prostodevatlas_core.graph.builder import STRENGTH_ORDER
from prostodevatlas_core.graph.models import Cycle, Edge, Strength


def find_cycles(edges: Iterable[Edge]) -> list[Cycle]:
    edges = list(edges)
    seen: set[frozenset[str]] = set()
    found: list[tuple[Strength, list[str], list[str]]] = []
    for level, limit in STRENGTH_ORDER.items():
        graph = nx.DiGraph()
        graph.add_edges_from(
            (edge.source, edge.target) for edge in edges if STRENGTH_ORDER[edge.strength] <= limit
        )
        for component in nx.strongly_connected_components(graph):
            members = frozenset(component)
            if len(members) > 1 and members not in seen:
                seen.add(members)
                found.append((level, sorted(members), _shortest_cycle(graph, members)))
    found.sort(key=lambda item: (STRENGTH_ORDER[item[0]], len(item[1]), item[1]))
    return [
        Cycle(id=f"cycle-{number}", strength=strength, modules=modules, example=example)
        for number, (strength, modules, example) in enumerate(found, start=1)
    ]


def _shortest_cycle(graph: nx.DiGraph, members: frozenset[str]) -> list[str]:
    neighbours = {
        node: sorted(target for target in graph.successors(node) if target in members)
        for node in sorted(members)
    }
    best: list[str] = []
    for start in neighbours:
        path = _path_back(neighbours, start, len(best) or len(members) + 1)
        if path and (not best or len(path) < len(best)):
            best = path
        if len(best) == 2:
            break
    return best


def _path_back(neighbours: dict[str, list[str]], start: str, limit: int) -> list[str]:
    """Breadth-first search for the shortest way from ``start`` to itself."""
    previous: dict[str, str] = {}
    queue = deque([(start, 1)])
    while queue:
        node, length = queue.popleft()
        if length >= limit + 1:
            return []
        for target in neighbours[node]:
            if target == start:
                path = [node]
                while path[-1] != start:
                    path.append(previous[path[-1]])
                return path[::-1]
            if target not in previous:
                previous[target] = node
                queue.append((target, length + 1))
    return []
