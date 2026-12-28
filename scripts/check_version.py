#!/usr/bin/env python3
"""Fail the image build when a release tag's build did not install its version.

HTTP-61: on a commit a `v<version>` tag points at, the installed version must be
the tag's. setuptools_scm reads a tree whose tracked files git sees as changed or
missing as `X.Y.(Z+1).devN+g<sha>.d<date>`, and a release image then reports that
at `/health` and to every MCP client. Any other commit checks nothing.

The Dockerfile's builder runs it from `/app`, after `pip install .` and before
`pip uninstall pip`. It lives here rather than inline in a `RUN` so the suite can
run it against temporary git repositories.

    python scripts/check_version.py
"""

from __future__ import annotations

import subprocess
import sys
from importlib import metadata
from pathlib import Path

try:
    from packaging.version import InvalidVersion, Version
except ImportError:  # pragma: no cover - the image's builder
    # No runtime dependency need bring `packaging`. pip's copy is there only
    # because the Dockerfile runs this before `pip uninstall pip`.
    from pip._vendor.packaging.version import InvalidVersion, Version

DIST = "kubed-mcp-kb"


def tag_version(tag: str) -> str | None:
    """The version a `v*` tag names, read as PEP 440 as setuptools_scm reads it;
    None for a tag that names none."""
    try:
        return str(Version(tag.removeprefix("v")))
    except InvalidVersion:
        return None


def release_tag(repo: Path) -> str | None:
    """The `v*` tag pointing at `repo`'s commit, or None when there is none."""
    found = subprocess.run(
        ["git", "describe", "--exact-match", "--tags", "--match", "v*"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout.strip() if found.returncode == 0 else None


def check(installed: str, tag: str) -> str | None:
    """Why `installed` is not `tag`'s version; None when it is, or `tag` names none."""
    expected = tag_version(tag)
    if expected is None or Version(installed) == Version(expected):
        return None
    return (
        f"{tag} is version {expected}, but this build installed {installed}. "
        "setuptools_scm adds .devN and a date when git sees a tracked file changed "
        "or missing: check .dockerignore and any uncommitted edit."
    )


def verify(repo: Path, installed: str) -> str | None:
    """`check` against `repo`'s release tag; None when its commit has none."""
    tag = release_tag(repo)
    return None if tag is None else check(installed, tag)


def main() -> int:
    installed = metadata.version(DIST)
    failure = verify(Path.cwd(), installed)
    if failure is not None:
        print(failure, file=sys.stderr)
        return 1
    tag = release_tag(Path.cwd())
    if tag is None:
        print(f"{DIST} {installed}: no release tag on this commit, nothing checked.")
    elif tag_version(tag) is None:
        print(f"{DIST} {installed}: {tag} is no version, so no release tag.")
    else:
        print(f"{DIST} {installed} is {tag}'s version.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
