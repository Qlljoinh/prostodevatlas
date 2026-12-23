"""ProstoDevAtlas core: static analysis of a repository, without running its code."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("prostodevatlas-core")
except PackageNotFoundError:  # running from a source checkout without installation
    __version__ = "0.0.0+unknown"

from prostodevatlas_core.application import (
    AnalysisError,
    AnalysisOptions,
    analyze_project,
)
from prostodevatlas_core.graph.models import AnalysisResult

__all__ = [
    "AnalysisError",
    "AnalysisOptions",
    "AnalysisResult",
    "__version__",
    "analyze_project",
]
