"""Facts declared in packaging files. The files are read as data, setup.py is never run."""

from __future__ import annotations

import configparser
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from prostodevatlas_core.graph.models import AnalysisWarning
from prostodevatlas_core.scanner.filesystem import ScannedFile

_REQUIREMENT_NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_MAX_CONFIG_BYTES = 1_000_000


@dataclass(frozen=True)
class DeclaredScript:
    name: str
    module: str
    config_path: str


@dataclass
class ProjectConfig:
    name: str | None = None
    source_roots: set[str] = field(default_factory=set)
    scripts: list[DeclaredScript] = field(default_factory=list)
    dependencies: set[str] = field(default_factory=set)
    """Normalized names of declared third-party distributions."""
    warnings: list[AnalysisWarning] = field(default_factory=list)


def normalize_distribution(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def read_project_config(files: list[ScannedFile]) -> ProjectConfig:
    config = ProjectConfig()
    for file in files:
        name = PurePosixPath(file.path).name
        is_requirements = name.startswith("requirements") and name.endswith(".txt")
        if name not in ("pyproject.toml", "setup.cfg") and not is_requirements:
            continue
        try:
            if file.absolute.stat().st_size > _MAX_CONFIG_BYTES:
                continue
            text = file.absolute.read_text("utf-8")
            if name == "pyproject.toml":
                _read_pyproject(file.path, tomllib.loads(text), config)
            elif name == "setup.cfg":
                _read_setup_cfg(file.path, text, config)
            else:
                config.dependencies.update(_requirement_names(text.splitlines()))
        except (OSError, ValueError, configparser.Error) as error:
            # tomllib and configparser messages may quote the file, so keep the type only.
            config.warnings.append(
                AnalysisWarning(
                    code="bad_config",
                    path=file.path,
                    message=f"could not be read ({type(error).__name__})",
                )
            )
    return config


def _read_pyproject(path: str, data: dict[str, Any], config: ProjectConfig) -> None:
    base = _parent(path)
    project = _table(data, "project")
    tool = _table(data, "tool")
    poetry = _table(tool, "poetry")
    setuptools = _table(tool, "setuptools")

    if not base:
        name = project.get("name") or poetry.get("name")
        if isinstance(name, str) and name.strip():
            config.name = name.strip()

    for table in (
        _table(project, "scripts"),
        _table(project, "gui-scripts"),
        _table(poetry, "scripts"),
    ):
        for script, target in table.items():
            if isinstance(target, str):
                module = target.partition(":")[0].strip()
                config.scripts.append(DeclaredScript(script, module, path))

    config.dependencies.update(_requirement_names(project.get("dependencies")))
    for group in _table(project, "optional-dependencies").values():
        config.dependencies.update(_requirement_names(group))
    config.dependencies.update(
        normalize_distribution(name) for name in _table(poetry, "dependencies") if name != "python"
    )

    roots: list[Any] = []
    packages = setuptools.get("packages")
    if isinstance(packages, dict):
        roots += _strings(_table(packages, "find").get("where"))
    roots += _strings(_table(setuptools, "package-dir").get(""))
    if isinstance(poetry.get("packages"), list):
        roots += [item.get("from") for item in poetry["packages"] if isinstance(item, dict)]
    pytest_options = _table(_table(tool, "pytest"), "ini_options")
    roots += _strings(pytest_options.get("pythonpath"))
    wheel = _table(_table(_table(_table(tool, "hatch"), "build"), "targets"), "wheel")
    roots += [_parent(item) for item in _strings(wheel.get("packages"))]
    for root in roots:
        if isinstance(root, str):
            _add_root(base, root, config)


def _read_setup_cfg(path: str, text: str, config: ProjectConfig) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    for line in parser.get("options.entry_points", "console_scripts", fallback="").splitlines():
        name, separator, target = line.partition("=")
        if separator:
            module = target.partition(":")[0].strip()
            config.scripts.append(DeclaredScript(name.strip(), module, path))
    requires = parser.get("options", "install_requires", fallback="")
    config.dependencies.update(_requirement_names(requires.splitlines()))
    where = parser.get("options.packages.find", "where", fallback="").strip()
    if where:
        _add_root(_parent(path), where, config)


def _add_root(base: str, root: str, config: ProjectConfig) -> None:
    parts = [part for part in (*base.split("/"), *root.split("/")) if part not in ("", ".")]
    if ".." not in parts:
        config.source_roots.add("/".join(parts))


def _requirement_names(lines: Any) -> set[str]:
    names = set()
    for line in _strings(lines):
        match = _REQUIREMENT_NAME.match(line)
        if match:
            names.add(normalize_distribution(match.group(1)))
    return names


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _table(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _parent(path: str) -> str:
    return path.rpartition("/")[0]
