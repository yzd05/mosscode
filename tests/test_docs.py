"""README stays a four-part entry point; its links and the reference docs' links resolve."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HAS_REPO_DOCS = (ROOT / "docs" / "reference").is_dir()
REQUIRED_REPO_DOCS = (
    "README.md",
    "README.en.md",
    "ROADMAP.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "AGENTS.md",
    "SECURITY.md",
    "docs/pypi.md",
    "docs/claude-code-patterns.md",
    "docs/evaluations.en.md",
    "docs/usage.md",
    "docs/usage.en.md",
)
DOCS = [
    *(ROOT / name for name in REQUIRED_REPO_DOCS if (ROOT / name).is_file()),
    *(sorted((ROOT / "docs/reference").glob("*.md")) if HAS_REPO_DOCS else ()),
]


def anchors(path: Path) -> set[str]:
    return {
        re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-")
        for h in re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
    }


def test_readme_has_install_configure_use_architecture():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"^## (.+)$", text, re.M) == ["主要功能", "功能演示", "安装", "配置", "使用", "架构"]


@pytest.mark.skipif(not HAS_REPO_DOCS, reason="source repository check")
def test_required_repo_docs_exist():
    for name in REQUIRED_REPO_DOCS:
        assert (ROOT / name).is_file(), name


@pytest.mark.skipif(not HAS_REPO_DOCS, reason="source repository check")
@pytest.mark.parametrize("name", ["README.md", "README.en.md"])
def test_readme_media_assets_exist(name):
    path = ROOT / name
    text = path.read_text(encoding="utf-8")
    for target in re.findall(r'(?:src|srcset)="([^"]+)"', text):
        if target.startswith(("http://", "https://")):
            continue
        assert (path.parent / target).resolve().exists(), target


@pytest.mark.skipif(not HAS_REPO_DOCS, reason="source repository check")
@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_relative_links_resolve(path):
    for target in re.findall(r"\]\(([^)\s]+)\)", path.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://")):
            continue
        file_part, _, anchor = target.partition("#")
        resolved = (path.parent / file_part).resolve() if file_part else path
        assert resolved.exists(), target
        if anchor and resolved.suffix == ".md":
            assert anchor in anchors(resolved), target
