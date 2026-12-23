# Как участвовать в разработке

Нужен [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format .
```

Тесты отчёта в браузере включаются отдельно:

```bash
uv sync --group browser
uv run playwright install chromium
uv run pytest tests/browser
```

Если импорт определился неверно, лучший отчёт об ошибке — маленький пример из двух-трёх файлов.
Такие примеры становятся тестами в `tests/unit/test_imports.py`.
