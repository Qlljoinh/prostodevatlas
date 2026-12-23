from __future__ import annotations

import os
import sys

import pytest
from prostodevatlas_core.scanner.filesystem import scan
from prostodevatlas_core.scanner.filters import PathFilter


def paths(root, *, exclude=(), include=(), **options):
    return [file.path for file in scan(root, PathFilter(exclude, include), **options).files]


def test_default_exclusions_at_any_depth(make_project):
    root = make_project(
        {
            "app.py": "",
            ".venv/lib/x.py": "",
            "sub/node_modules/y.py": "",
            "sub/__pycache__/z.py": "",
            "build/lib/app.py": "",
            ".git/hook.py": "",
            "sub/ok.py": "",
        }
    )
    assert paths(root) == ["app.py", "sub/ok.py"]


def test_virtualenv_with_any_name(make_project):
    root = make_project({"app.py": "", "my_env/pyvenv.cfg": "", "my_env/lib/x.py": ""})
    result = scan(root, PathFilter())
    assert [file.path for file in result.files] == ["app.py"]
    assert [(item.path, item.reason) for item in result.excluded] == [("my_env/", "virtualenv")]


def test_package_named_build_is_source_code(make_project):
    root = make_project(
        {"pkg/__init__.py": "", "pkg/build/__init__.py": "", "build/__init__.py": ""}
    )
    assert paths(root) == ["pkg/__init__.py", "pkg/build/__init__.py"]


def test_gitignore_nested_and_negated(make_project):
    root = make_project(
        {
            ".gitignore": "*.gen.py\n/generated/\n",
            "a.gen.py": "",
            "generated/x.py": "",
            "sub/generated/x.py": "",
            "sub/.gitignore": "!keep.gen.py\nlocal.py\n",
            "sub/keep.gen.py": "",
            "sub/local.py": "",
            "local.py": "",
        }
    )
    python = [path for path in paths(root) if path.endswith(".py")]
    assert python == ["local.py", "sub/generated/x.py", "sub/keep.gen.py"]
    assert "generated/x.py" in paths(root, use_gitignore=False)


def test_user_patterns(make_project):
    root = make_project({"app.py": "", "tests/t.py": "", "a/tests/t.py": "", "env/x.py": ""})
    assert paths(root, exclude=["tests"], include=["env"]) == ["app.py", "env/x.py"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_symlinks_are_not_followed(make_project):
    root = make_project({"pkg/a.py": ""})
    os.symlink(root, root / "pkg" / "loop")
    result = scan(root, PathFilter())
    assert [file.path for file in result.files] == ["pkg/a.py"]
    assert [item.reason for item in result.excluded] == ["symlink"]


@pytest.mark.skipif(sys.platform != "linux", reason="other systems reject such names")
def test_file_name_that_is_not_utf8(make_project):
    root = make_project({"a.py": ""})
    with open(os.fsencode(root) + b"/\xff.py", "w"):
        pass
    [_, name] = paths(root)
    name.encode("utf-8")
