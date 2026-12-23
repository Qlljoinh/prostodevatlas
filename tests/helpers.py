from __future__ import annotations

from prostodevatlas_core import AnalysisResult


def pairs(result: AnalysisResult) -> set[tuple[str, str]]:
    return {(edge.source, edge.target) for edge in result.edges}
