from __future__ import annotations


def cycles(result):
    return [(cycle.strength, cycle.modules, cycle.example) for cycle in result.cycles]


def test_no_cycles(analyze):
    assert analyze({"a.py": "import b", "b.py": "import c", "c.py": ""}).cycles == []


def test_strength(analyze):
    guard = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import a"
    for back, strength in (
        ("import a", "import_time"),
        ("def f():\n    import a", "deferred"),
        (guard, "type_only"),
    ):
        result = analyze({"a.py": "import b", "b.py": back})
        assert cycles(result) == [(strength, ["a", "b"], ["a", "b"])]


def test_shortest_example_in_a_larger_group(analyze):
    result = analyze(
        {"a.py": "import b", "b.py": "import c", "c.py": "import a, d", "d.py": "import c"}
    )
    assert cycles(result) == [("import_time", ["a", "b", "c", "d"], ["c", "d"])]


def test_weaker_import_can_enlarge_a_group(analyze):
    result = analyze({"a.py": "import b", "b.py": "import a, c", "c.py": "def f():\n    import a"})
    assert cycles(result) == [
        ("import_time", ["a", "b"], ["a", "b"]),
        ("deferred", ["a", "b", "c"], ["a", "b"]),
    ]


def test_package_importing_its_own_name_is_not_a_cycle(analyze):
    result = analyze({"pkg/__init__.py": "from . import VERSION\nVERSION = 1"})
    assert result.cycles == []
    assert result.edges == []


def test_example_is_a_real_path(analyze):
    size = 40
    files = {f"m{n}.py": f"import m{(n + 1) % size}" for n in range(size)}
    result = analyze(files)
    [cycle] = result.cycles
    edges = {(edge.source, edge.target) for edge in result.edges}
    steps = zip(cycle.example, [*cycle.example[1:], cycle.example[0]], strict=True)
    assert len(cycle.example) == size
    assert set(steps) <= edges
