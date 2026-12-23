"""Texts of the CLI in Russian and English.

The language follows the system; PROSTO_DEV_ATLAS_LANG=ru or =en overrides it.
"""

from __future__ import annotations

import locale
import os

_RU = {
    "app_help": "Карта архитектуры Python-проекта. Работает локально, код не запускает.",
    "version_help": "Показать версию.",
    "analyze_help": "Проанализировать проект и создать карту и JSON.",
    "path_help": "Каталог проекта.",
    "format_help": "Что создать: карту, JSON или всё сразу.",
    "output_help": "Каталог для результатов. С --format json знак «-» выводит JSON в stdout.",
    "exclude_help": "Что пропустить: шаблоны как в .gitignore, через запятую.",
    "include_help": "Что анализировать, даже если каталог обычно пропускается.",
    "no_gitignore_help": "Не учитывать файлы .gitignore.",
    "open_help": "Открыть карту в браузере.",
    "parsing": "Разбор файлов",
    "error": "Ошибка",
    "not_found": "Каталог не найден: {path}",
    "not_a_directory": "Это не каталог: {path}",
    "unreadable": "Каталог не читается: {path}",
    "no_python_files": "В каталоге нет файлов Python: {path}. "
    "Если код лежит в пропускаемом каталоге, добавьте его через --include.",
    "stdout_needs_json": "Вывод в stdout работает только с --format json.",
    "output_is_file": "Путь для результатов занят файлом: {path}",
    "write_failed": "Не удалось записать результат: {reason}",
    "headline": "{name}. Файлов: {files}, из них Python: {modules}. Время: {seconds} с",
    "links": "Связей между модулями",
    "entry_points": "Точек входа",
    "cycles": "Циклов импортов",
    "cycles_import_time": "из них при загрузке модулей: {count}",
    "unknown": "Нераспознанных импортов",
    "likely_starts": "Вероятные точки входа",
    "risky_cycles": "Циклы при загрузке модулей (потенциальная проблема)",
    "and_more": "и ещё {count}",
    "warnings": "Часть файлов не разобрана или прочитана с ошибками: {count}",
    "grammar_hint": "Разбор шёл по правилам Python {version}. Если проект написан для более "
    "новой версии, запустите анализ под ней.",
    "line": "строка",
    "written": "Готово",
    "high": "уверенность высокая",
    "medium": "уверенность средняя",
    "low": "догадка по имени файла",
}

_EN = {
    "app_help": "A map of your Python project's architecture. Runs locally, never runs your code.",
    "version_help": "Show the version.",
    "analyze_help": "Analyze a project and create the map and JSON.",
    "path_help": "Project directory.",
    "format_help": "What to create: the map, JSON, or both.",
    "output_help": "Directory for the results. Use '-' with --format json to print to stdout.",
    "exclude_help": "What to skip: .gitignore-style patterns, comma-separated.",
    "include_help": "What to analyze even if it is normally skipped.",
    "no_gitignore_help": "Ignore .gitignore files.",
    "open_help": "Open the map in a browser.",
    "parsing": "Parsing files",
    "error": "Error",
    "not_found": "Directory not found: {path}",
    "not_a_directory": "Not a directory: {path}",
    "unreadable": "Directory cannot be read: {path}",
    "no_python_files": "No Python files in {path}. "
    "If the code is in a directory that is skipped by default, add it with --include.",
    "stdout_needs_json": "Printing to stdout works only with --format json.",
    "output_is_file": "The output path is an existing file: {path}",
    "write_failed": "Could not write the result: {reason}",
    "headline": "{name}. Files: {files}, Python files: {modules}. Time: {seconds} s",
    "links": "Links between modules",
    "entry_points": "Entry points",
    "cycles": "Import cycles",
    "cycles_import_time": "while modules load: {count}",
    "unknown": "Unrecognized imports",
    "likely_starts": "Likely entry points",
    "risky_cycles": "Cycles while modules load (potential problem)",
    "and_more": "and {count} more",
    "warnings": "Some files were not parsed or were read with errors: {count}",
    "grammar_hint": "Files were parsed with the Python {version} grammar. If the project targets "
    "a newer version, run the analysis with it.",
    "line": "line",
    "written": "Done",
    "high": "high confidence",
    "medium": "medium confidence",
    "low": "a guess by file name",
}


def detect_language() -> str:
    # setlocale() is not called, so the process-wide locale stays untouched.
    for name in ("PROSTO_DEV_ATLAS_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:
            return "ru" if value.lower().startswith("ru") else "en"
    system = locale.getlocale()[0] or ""
    return "ru" if system.lower().startswith("ru") else "en"  # "ru_RU" or "Russian_Russia"


def text(key: str, **values: object) -> str:
    catalog = _RU if detect_language() == "ru" else _EN
    return catalog[key].format(**values)
