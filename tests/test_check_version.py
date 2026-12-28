"""The image build's release-version check (HTTP-61): which commit is a release, and when the
version it installed is that release's."""

import pathlib
import subprocess
import sys
from importlib import metadata

import pygit2
import pytest

from tests.conftest import commit_all

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check_version.py"
sys.path.insert(0, str(REPO / "scripts"))
from check_version import check, tag_version, verify  # noqa: E402 - needs the path above


def tagged(root: pathlib.Path, tag: str) -> pathlib.Path:
    """A one-commit repository at ``root`` whose commit ``tag`` points at."""
    (root / "README.md").write_text("seed\n")
    oid = commit_all(root)
    pygit2.Repository(str(root)).references.create(
        f"refs/tags/{tag}", pygit2.Oid(hex=oid)
    )
    return root


def untagged(root: pathlib.Path) -> pathlib.Path:
    """A repository whose head is one commit past a ``v0.4.0`` tag."""
    tagged(root, "v0.4.0")
    (root / "README.md").write_text("moved on\n")
    commit_all(root, "after the release")
    return root


@pytest.mark.unit
def test_a_tag_reads_as_setuptools_scm_reads_it():
    assert tag_version("v0.4.0") == "0.4.0"
    assert tag_version("v1.0.0-rc.1") == "1.0.0rc1"
    assert tag_version("v-next") is None


@pytest.mark.unit
def test_a_version_equal_to_the_tag_passes():
    assert check("0.4.0", "v0.4.0") is None
    assert check("1.0.0rc1", "v1.0.0-rc.1") is None


@pytest.mark.unit
def test_a_tag_that_is_no_version_checks_nothing():
    assert check("0.4.1.dev0", "v-next") is None


@pytest.mark.unit
def test_a_tagged_tree_that_installed_its_version_passes(tmp_path):
    assert verify(tagged(tmp_path, "v0.4.0"), "0.4.0") is None


@pytest.mark.unit
def test_a_tagged_tree_that_installed_another_version_fails_naming_both(tmp_path):
    failure = verify(tagged(tmp_path, "v0.4.0"), "0.4.1.dev0+g1766e9450.d20261228")
    assert failure is not None
    assert "v0.4.0" in failure
    assert "version 0.4.0" in failure
    assert "0.4.1.dev0+g1766e9450.d20261228" in failure


@pytest.mark.unit
def test_an_untagged_tree_checks_nothing(tmp_path):
    assert verify(untagged(tmp_path), "0.4.1.dev0") is None


def run_script(cwd: pathlib.Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.integration
def test_the_script_passes_an_untagged_checkout(tmp_path):
    result = run_script(untagged(tmp_path))
    assert result.returncode == 0, result.stderr


@pytest.mark.integration
def test_the_script_fails_a_tagged_checkout_whose_version_differs(tmp_path):
    result = run_script(tagged(tmp_path, "v0.0.1"))
    assert result.returncode == 1
    assert "0.0.1" in result.stderr
    assert metadata.version("kubed-mcp-kb") in result.stderr
