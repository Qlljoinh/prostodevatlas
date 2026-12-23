"""Python parser built on the standard ``ast`` module. The code is never executed."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Iterator

from prostodevatlas_core.graph.models import Strength
from prostodevatlas_core.parsers.base import AppObject, ParsedFile, ParseFailure, RawImport

# class name -> (module it has to come from, name shown to the user)
_FRAMEWORK_APPS = {
    "FastAPI": ("fastapi", "FastAPI"),
    "Flask": ("flask", "Flask"),
    "Quart": ("quart", "Quart"),
    "Starlette": ("starlette", "Starlette"),
    "Litestar": ("litestar", "Litestar"),
    "Sanic": ("sanic", "Sanic"),
    "Celery": ("celery", "Celery"),
    "Typer": ("typer", "Typer"),
    "Dispatcher": ("aiogram", "aiogram"),
}


class PythonAstParser:
    language = "python"
    extensions = (".py",)

    def parse(self, path: str, source: bytes) -> ParsedFile:
        parsed = ParsedFile(path=path, lines=len(source.splitlines()))
        try:
            with warnings.catch_warnings():
                # Invalid escapes and the like are the project's business, not ours.
                warnings.simplefilter("ignore")
                tree = ast.parse(source)
        except SyntaxError as error:
            # error.text holds a source line and is deliberately left out.
            parsed.failure = ParseFailure(
                "syntax_error", error.msg or "invalid syntax", error.lineno, error.offset
            )
            return parsed
        except ValueError as error:  # null bytes on older interpreters
            parsed.failure = ParseFailure("syntax_error", str(error))
            return parsed
        except (RecursionError, MemoryError):
            parsed.failure = ParseFailure("too_complex", "the file is nested too deeply to parse")
            return parsed

        for statement, strength in _statements(tree):
            if isinstance(statement, ast.Import):
                for alias in statement.names:
                    parsed.imports.append(
                        RawImport(alias.name, statement.lineno, strength=strength)
                    )
            elif isinstance(statement, ast.ImportFrom):
                parsed.imports.append(
                    RawImport(
                        statement.module or "",
                        statement.lineno,
                        names=tuple(alias.name for alias in statement.names),
                        level=statement.level,
                        strength=strength,
                        is_from=True,
                    )
                )
            elif isinstance(statement, ast.If) and _is_main_guard(statement.test):
                first = parsed.main_guard_line or statement.lineno
                parsed.main_guard_line = min(first, statement.lineno)

        origins = _import_origins(tree)
        parsed.app_objects = _find_app_objects(tree, origins)
        # Walking every expression is slow, and nearly all files have nothing to find.
        if b"import_module" in source or b"__import__" in source:
            _find_dynamic_imports(tree, origins, parsed)
        parsed.imports.sort(key=lambda item: (item.line, item.level, item.module))
        parsed.unresolvable_dynamic_lines.sort()
        return parsed


def _statements(tree: ast.Module) -> Iterator[tuple[ast.stmt, Strength]]:
    """Yield every statement together with the moment it runs.

    Iterative on purpose: a long ``elif`` chain is nested as deep as it is long.
    """
    stack: list[tuple[ast.stmt, Strength]] = [(node, "import_time") for node in tree.body]
    while stack:
        node, strength = stack.pop()
        yield node, strength
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner: Strength = "type_only" if strength == "type_only" else "deferred"
            stack.extend((child, inner) for child in node.body)
        elif isinstance(node, ast.If) and _is_type_checking(node.test):
            stack.extend((child, "type_only") for child in node.body)
            stack.extend((child, strength) for child in node.orelse)
        elif isinstance(node, ast.If) and _is_not_type_checking(node.test):
            stack.extend((child, strength) for child in node.body)
            stack.extend((child, "type_only") for child in node.orelse)
        else:
            for name in ("body", "orelse", "finalbody"):
                children = getattr(node, name, None)
                if isinstance(children, list):
                    stack.extend((child, strength) for child in children)
            for block in (*getattr(node, "handlers", ()), *getattr(node, "cases", ())):
                stack.extend((child, strength) for child in block.body)


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _is_not_type_checking(test: ast.expr) -> bool:
    return (
        isinstance(test, ast.UnaryOp)
        and isinstance(test.op, ast.Not)
        and _is_type_checking(test.operand)
    )


def _is_main_guard(test: ast.expr) -> bool:
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(_is_main_guard(value) for value in test.values)
    if not (
        isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
    ):
        return False
    sides = (test.left, test.comparators[0])
    has_name = any(isinstance(side, ast.Name) and side.id == "__name__" for side in sides)
    has_main = any(isinstance(side, ast.Constant) and side.value == "__main__" for side in sides)
    return has_name and has_main


def _import_origins(tree: ast.Module) -> dict[str, str]:
    """Map local names to full dotted names, for module-level imports."""
    origins: dict[str, str] = {}
    for statement, strength in _statements(tree):
        if strength != "import_time":
            continue
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                if alias.asname:
                    origins[alias.asname] = alias.name
                else:
                    top = alias.name.partition(".")[0]
                    origins[top] = top
        elif isinstance(statement, ast.ImportFrom) and statement.level == 0:
            for alias in statement.names:
                origins[alias.asname or alias.name] = f"{statement.module}.{alias.name}"
    return origins


def _dotted(node: ast.expr, origins: dict[str, str]) -> str:
    """Full dotted name of an expression like ``x.y``, following imports; '' if unknown."""
    if isinstance(node, ast.Name):
        return origins.get(node.id, "")
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value, origins)
        return f"{base}.{node.attr}" if base else ""
    return ""


def _find_app_objects(tree: ast.Module, origins: dict[str, str]) -> list[AppObject]:
    found = []
    for statement in tree.body:
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
            continue
        if not isinstance(statement.value, ast.Call):
            continue
        full_name = _dotted(statement.value.func, origins)
        module, _, class_name = full_name.rpartition(".")
        expected = _FRAMEWORK_APPS.get(class_name)
        if expected and (module == expected[0] or module.startswith(expected[0] + ".")):
            found.append(AppObject(expected[1], statement.lineno))
    return found


def _find_dynamic_imports(tree: ast.Module, origins: dict[str, str], parsed: ParsedFile) -> None:
    stack: list[tuple[ast.AST, Strength]] = [(tree, "import_time")]
    while stack:
        node, strength = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            strength = "deferred"
        if isinstance(node, ast.Call) and _is_import_call(node.func, origins):
            target = _literal_target(node)
            if target is None:
                parsed.unresolvable_dynamic_lines.append(node.lineno)
            else:
                name = target.lstrip(".")
                parsed.imports.append(
                    RawImport(
                        name,
                        node.lineno,
                        level=len(target) - len(name),
                        strength=strength,
                        dynamic=True,
                    )
                )
        stack.extend((child, strength) for child in ast.iter_child_nodes(node))


def _is_import_call(func: ast.expr, origins: dict[str, str]) -> bool:
    if isinstance(func, ast.Name) and func.id == "__import__":
        return True
    if _dotted(func, origins) == "importlib.import_module":
        return True
    # "import importlib" inside a function is not in the module-level name map.
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "import_module"
        and isinstance(func.value, ast.Name)
        and func.value.id == "importlib"
    )


def _literal_target(call: ast.Call) -> str | None:
    if not call.args or not isinstance(call.args[0], ast.Constant):
        return None
    target = call.args[0].value
    if not isinstance(target, str) or not target.strip("."):
        return None
    if target.startswith("."):
        # Relative to the second argument; only __package__ is certain.
        package = call.args[1] if len(call.args) > 1 else None
        for keyword in call.keywords:
            if keyword.arg == "package":
                package = keyword.value
        if not (isinstance(package, ast.Name) and package.id == "__package__"):
            return None
    return target
