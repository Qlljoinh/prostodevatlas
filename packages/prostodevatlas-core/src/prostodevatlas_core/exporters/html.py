"""HTML export: one self-contained file that works offline.

Libraries, fonts and data are embedded. The page carries a Content-Security-Policy that
forbids every network request, so "nothing leaves your computer" is enforced by the browser.
"""

from __future__ import annotations

import base64
import html
import json
import re
from importlib.resources import files

from prostodevatlas_core.graph.models import AnalysisResult

_ASSETS = files("prostodevatlas_core.exporters") / "assets"
_SCRIPTS = ("strings.js", "layout.js", "model.js", "plan.js", "report.js", "planner.js")
_CYRILLIC = "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116"
_FONTS = (
    ("PT Sans", 400, "pt-sans-latin-400-normal", None),
    ("PT Sans", 400, "pt-sans-cyrillic-400-normal", _CYRILLIC),
    ("PT Sans", 700, "pt-sans-latin-700-normal", None),
    ("PT Sans", 700, "pt-sans-cyrillic-700-normal", _CYRILLIC),
    ("PT Sans Narrow", 400, "pt-sans-narrow-latin-400-normal", None),
    ("PT Sans Narrow", 400, "pt-sans-narrow-cyrillic-400-normal", _CYRILLIC),
)


def to_html(result: AnalysisResult) -> str:
    values = {
        "TITLE": html.escape(f"{result.project.name} · ProstoDevAtlas"),
        "FONTS": _font_faces(),
        "CSS": _read("report.css"),
        "DATA": _script_safe_json(result),
        "CYTOSCAPE": _read("cytoscape.min.js"),
        "JS": "\n".join(_read(name) for name in _SCRIPTS),
    }
    # A single pass: text inserted for one placeholder is never searched for another.
    return re.sub(r"\[\[([A-Z]+)\]\]", lambda match: values[match[1]], _read("report.html"))


def _script_safe_json(result: AnalysisResult) -> str:
    # File names come from an untrusted repository. Without "<" the text can neither
    # close the script element nor open a comment.
    data = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
    return data.replace("<", "\\u003c")


def _font_faces() -> str:
    rules = []
    for family, weight, name, unicode_range in _FONTS:
        encoded = base64.b64encode((_ASSETS / "fonts" / f"{name}.woff2").read_bytes()).decode()
        limit = f"unicode-range:{unicode_range};" if unicode_range else ""
        rules.append(
            f'@font-face{{font-family:"{family}";font-weight:{weight};{limit}'
            f"src:url(data:font/woff2;base64,{encoded}) format('woff2')}}"
        )
    return "\n".join(rules)


def _read(name: str) -> str:
    return (_ASSETS / name).read_text("utf-8")
