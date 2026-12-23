"""JSON export. Same input, same bytes: no timestamps, no absolute paths."""

from __future__ import annotations

import json

from prostodevatlas_core.graph.models import AnalysisResult


def to_json(result: AnalysisResult) -> str:
    return json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
