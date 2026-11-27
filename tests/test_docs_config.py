"""Guards the documentation site, the packaging metadata and the workflows."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "mkdocs.yml").is_file():
    # An unpacked sdist carries the tests but not the docs or the workflows.
    pytest.skip("repository files are not part of the sdist", allow_module_level=True)

MKDOCS = (ROOT / "mkdocs.yml").read_text()
README = (ROOT / "README.md").read_text()
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
WORKFLOWS = ROOT / ".github" / "workflows"


def _nav_files() -> list[str]:
    return re.findall(r":\s+([\w./-]+\.md)\s*$", MKDOCS, flags=re.MULTILINE)


def test_every_nav_entry_exists():
    files = _nav_files()
    assert files, "no nav entries parsed"
    missing = [f for f in files if not (ROOT / "docs" / f).is_file()]
    assert missing == []


def test_every_docs_page_is_in_the_nav():
    pages = {p.name for p in (ROOT / "docs").glob("*.md")}
    assert pages - set(_nav_files()) == set(), "a page exists but is not reachable from the nav"


def test_images_used_in_the_docs_exist():
    for page in (ROOT / "docs").glob("*.md"):
        for target in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", page.read_text()):
            if not target.startswith("http"):
                assert (ROOT / "docs" / target).is_file(), f"{page.name} references missing {target}"


def test_readme_images_use_absolute_urls():
    """PyPI renders the README on its own site, where relative image paths break."""
    for target in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", README):
        assert target.startswith("https://"), f"README image {target!r} will not render on PyPI"


def test_pyproject_is_ready_for_pypi():
    project = PYPROJECT["project"]
    assert project["name"] == "fastbridge"
    assert project["readme"] == "README.md"
    assert (ROOT / "LICENSE").is_file()
    assert {"fastapi", "starlette", "django", "litestar"} <= set(project["optional-dependencies"])
    assert project["dependencies"] == ["httpx>=0.27"], "the core must stay framework-free"
    assert {"Documentation", "Repository", "Changelog", "Issues"} <= set(project["urls"])


def test_documented_site_url_matches_pyproject():
    assert PYPROJECT["project"]["urls"]["Documentation"] in MKDOCS


@pytest.mark.parametrize("name", ["ci.yml", "docs.yml", "publish.yml"])
def test_workflows_exist_and_parse(name):
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load((WORKFLOWS / name).read_text())
    assert data["jobs"], f"{name} has no jobs"


def test_publish_only_runs_from_version_tags():
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load((WORKFLOWS / "publish.yml").read_text())
    triggers = data.get("on", data.get(True))  # YAML 1.1 reads the bare key `on` as True
    assert triggers["push"] == {"tags": ["v[0-9]+.[0-9]+.[0-9]+*"]}, (
        "a push must publish only from release tags, never from a branch"
    )
    for job in ("testpypi", "pypi"):
        assert data["jobs"][job]["permissions"] == {"id-token": "write"}, "use Trusted Publishing, not a stored token"
    assert data["jobs"]["pypi"]["environment"]["name"] == "pypi"


def test_the_changelog_has_an_entry_for_the_current_version():
    version = PYPROJECT["project"]["version"]
    assert f"[{version}]" in (ROOT / "CHANGELOG.md").read_text()
