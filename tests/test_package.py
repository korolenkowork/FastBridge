"""The shape of the package itself: version, typing marker and framework isolation."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

import fastbridge

ROOT = Path(__file__).resolve().parent.parent
FRAMEWORKS = ("starlette", "fastapi", "django", "litestar", "flask")


def _run(code: str) -> subprocess.CompletedProcess[str]:
    # A subprocess, so each check sees a clean sys.modules.
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), os.environ.get("PYTHONPATH", "")])}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, env=env)


def test_everything_in_dunder_all_is_importable():
    assert [n for n in fastbridge.__all__ if not hasattr(fastbridge, n)] == []


def test_version_matches_pyproject():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert fastbridge.__version__ == pyproject["project"]["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+([a-z]+\d*)?", fastbridge.__version__)


def test_the_package_ships_a_typing_marker():
    assert (ROOT / "src" / "fastbridge" / "py.typed").is_file()


def test_core_imports_no_web_framework():
    """The claim behind 'every framework is an optional extra'."""
    result = _run(
        "import sys, fastbridge, fastbridge.ir, fastbridge.executor, fastbridge.protocols, "
        "fastbridge.openapi, fastbridge.naming, fastbridge.decorators\n"
        f"loaded = [m for m in {FRAMEWORKS!r} if m in sys.modules]\n"
        "assert not loaded, loaded"
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("adapter", "needs", "must_not_load"),
    [
        ("fastbridge.starlette", "starlette", ("django", "litestar", "fastapi", "flask")),
        ("fastbridge.fastapi", "fastapi", ("django", "litestar", "flask")),
        ("fastbridge.litestar", "litestar", ("django", "starlette", "fastapi", "flask")),
        ("fastbridge.flask", "flask", ("django", "litestar", "starlette", "fastapi")),
    ],
)
def test_an_adapter_does_not_import_unrelated_frameworks(adapter, needs, must_not_load):
    if importlib.util.find_spec(needs) is None:
        pytest.skip(f"{needs} is not installed")
    result = _run(
        f"import sys, {adapter}\nloaded = [m for m in {must_not_load!r} if m in sys.modules]\nassert not loaded, loaded"
    )
    assert result.returncode == 0, result.stderr


def test_the_django_adapter_does_not_import_other_frameworks():
    if importlib.util.find_spec("django") is None:
        pytest.skip("django is not installed")
    result = _run(
        "import sys, django\n"
        "from django.conf import settings\n"
        "settings.configure()\n"
        "import fastbridge.django.discovery\n"
        "loaded = [m for m in ('starlette', 'fastapi', 'litestar', 'flask') if m in sys.modules]\n"
        "assert not loaded, loaded"
    )
    assert result.returncode == 0, result.stderr
