# prostodevatlas-core

The analysis core of ProstoDevAtlas. It reads a Python project without running it and
returns a normalized result: modules, imports, cycles and likely entry points.

```python
from prostodevatlas_core import analyze_project
from prostodevatlas_core.exporters.html import to_html
from prostodevatlas_core.exporters.json import to_json

result = analyze_project("path/to/project")
print(result.summary.modules, result.dependencies_of("app.main"))
```

For the command line use `prostodevatlas-cli`.
