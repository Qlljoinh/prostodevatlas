"""Regenerate schemas/analysis-v1.schema.json from the models."""

from __future__ import annotations

import json
from pathlib import Path

from prostodevatlas_core import AnalysisResult

SCHEMA_PATH = Path(__file__).parents[1] / "schemas" / "analysis-v1.schema.json"


def render_schema() -> str:
    schema = AnalysisResult.model_json_schema(mode="serialization")
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **schema,
        "title": "ProstoDevAtlas analysis result, version 1",
    }
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    SCHEMA_PATH.write_text(render_schema(), encoding="utf-8", newline="\n")
