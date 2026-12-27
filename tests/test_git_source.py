"""``git+…`` sources: clone, resolve a ref, export the tree, fingerprint it.

Every unit test here runs against a repository built in ``tmp_path`` and
addressed as ``git+file:///…``. No test in the suite may need github.com to be
reachable, so the one test that does is marked ``integration`` and skipped
unless ``MCP_KB_NETWORK`` is set.

libgit2's local transport refuses a shallow fetch outright, so a ``git+file://``
clone is a whole one and cannot show either the depth or a credential -- a local
remote never asks for one. The ``private`` fixture below closes both gaps with a
real smart-HTTP remote behind Basic auth, served out of ``git-http-backend`` on
a loopback port. Still no network.
"""

import base64
import json
import logging
import os
import subprocess
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pygit2
import pytest
from kubed.mcp import QuickMCP
from kubed.mcp.plugins import PluginError, PluginLoader
from pydantic import SecretStr

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config, ConfigError
from kubed.mcp_kb.plugins import Fetch, fetch_for
from kubed.mcp_kb.sources import (
    AccessRefused,
    ServedTrees,
    SourceError,
    loaders,
    not_in,
)
from kubed.mcp_kb.sources import export as exports
from kubed.mcp_kb.sources.git import (
    COMMIT_FILE,
    fingerprint_git,
    materialise_git,
    resolve,
)
from tests.conftest import load_lists, served
from tests.test_skipped import _health

SIGNATURE = pygit2.Signature("Test", "test@example.com", 1700000000, 0)


def _commit(repo, root, body, parents, message):
    (root / "skills" / "x").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "x" / "SKILL.md").write_text(
        f"---\nname: x\ndescription: A skill.\n---\n\n{body}\n"
    )
    repo.index.add_all()
    repo.index.write()
    return repo.create_commit(
        "refs/heads/main",
        SIGNATURE,
        SIGNATURE,
        message,
        repo.index.write_tree(),
        parents,
    )


@pytest.fixture
def origin(tmp_path_factory):
    """A two-commit repository with a tag on the first, as ``git+file:///…``.

    ``skills/x/SKILL.md`` says ``first`` at ``v1`` and ``second`` at the tip,
    which is how a test tells which commit was actually exported.
    """
    root = tmp_path_factory.mktemp("origin")
    repo = pygit2.init_repository(str(root), bare=False, initial_head="main")
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("library-level guidance\n")
    first = _commit(repo, root, "first", [], "one")
    repo.create_reference("refs/tags/v1", first)
    second = _commit(repo, root, "second", [first], "two")
    return SimpleNamespace(
        path=root,
        repo=repo,
        url=f"git+file://{root}",
        first=str(first),
        second=str(second),
    )


def _config(origin, ref=None, subdir="", auth=None, environ=None, **plugin):
    """A one-plugin config over ``origin``.

    The source is the repository's parent directory, the way a git host is a
    source and a repository is a path under it; the plugin names the repository
    and carries the subdir and the ref. ``plugin`` is anything else the plugin
    should say. With ``environ`` the config is loaded as the server loads one,
    so a reference in ``auth`` is followed in that mapping.
    """
    address = f"lab://{origin.path.name}"
    address += f"//{subdir}" if subdir else ""
    address += f"?ref={ref}" if ref else ""
    source = {"name": "lab", "url": f"git+file://{origin.path.parent}"}
    if auth is not None:
        source["auth"] = auth
    lists = {
        "sources": [source],
        "plugins": [{"name": "library", "source": address, **plugin}],
        "libraries": [{"name": "library", "plugins": ["library"]}],
    }
    if environ is None:
        return Config.model_validate(lists)
    return load_lists(environ, **lists)


def _fetch(origin, **kwargs) -> Fetch:
    """The fetch ``_config``'s plugin resolves to, through the real resolution."""
    config = _config(origin, **kwargs)
    return fetch_for(config, config.plugins[0].address)


def _key(origin, **kwargs) -> str:
    return _fetch(origin, **kwargs).key


def _body(root):
    return (root / "skills" / "x" / "SKILL.md").read_text()


def _advance(origin, body="third"):
    """Another commit on ``main``, so the remote tip moves under the export."""
    head = origin.repo.head.target
    return str(_commit(origin.repo, origin.path, body, [head], "three"))


# -- materialise ---------------------------------------------------------------


@pytest.mark.unit
def test_a_git_fetch_exports_the_tree_at_the_default_branch(origin, tmp_path):
    fetch = _fetch(origin)
    root = materialise_git(fetch, tmp_path)

    assert root == tmp_path / "src" / fetch.slug / origin.second
    assert "second" in _body(root)
    assert (root / "docs" / "guide.md").is_file()
    assert (tmp_path / "git" / fetch.slug).is_dir()
    assert (root / COMMIT_FILE).read_text().split()[0] == origin.second


@pytest.mark.unit
def test_a_pinned_commit_is_exported_even_when_it_is_not_the_tip(origin, tmp_path):
    root = materialise_git(_fetch(origin, ref=origin.first), tmp_path)

    assert "first" in _body(root)
    assert root.name == origin.first
    assert (root / COMMIT_FILE).read_text().split()[0] == origin.first


@pytest.mark.unit
def test_a_tag_and_a_branch_resolve(origin, tmp_path):
    tagged = _fetch(origin, ref="v1")
    assert "first" in _body(materialise_git(tagged, tmp_path))
    assert resolve(tagged, tmp_path) == origin.first

    branch = _fetch(origin, ref="main")
    assert "second" in _body(materialise_git(branch, tmp_path))
    assert resolve(branch, tmp_path) == origin.second


@pytest.mark.unit
def test_an_unknown_ref_is_a_source_error(origin, tmp_path):
    with pytest.raises(SourceError, match="'nope' not found"):
        materialise_git(_fetch(origin, ref="nope"), tmp_path)


@pytest.mark.unit
def test_an_unknown_commit_is_a_source_error(origin, tmp_path):
    with pytest.raises(SourceError, match="is not in"):
        materialise_git(_fetch(origin, ref="0" * 40), tmp_path)


@pytest.mark.unit
def test_a_subdirectory_is_the_plugins_root_and_not_the_fetchs(origin, tmp_path):
    """``lab://repo//skills`` exports the whole repository once and roots the
    plugin at ``skills`` inside it, so the skill sits at the library's top."""
    config = _config(origin, subdir="skills", skills=["."])
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")

    fetch = knowledge_base.status["plugins"]["library"]["fetch"]
    assert fetch == _key(origin)
    assert knowledge_base.status["plugins"]["library"]["root"] == "skills"
    assert "second" in served(knowledge_base.catalogue, "skill://library/x/SKILL.md")
    assert (tmp_path / "cache" / "src" / _fetch(origin).slug / origin.second).is_dir()


@pytest.mark.unit
def test_a_subdirectory_that_is_not_in_the_tree_fails_the_plugin(origin, tmp_path):
    knowledge_base = KnowledgeBase(
        _config(origin, subdir="nowhere"), tmp_path / "cache"
    )

    plugin = knowledge_base.status["plugins"]["library"]
    assert plugin["status"] == "failed"
    assert plugin["error"] == f"nowhere is not a directory in {_key(origin)}"
    assert knowledge_base.status["fetches"][_key(origin)]["status"] == "ok"


# -- what a tree holds besides folders and files (SRC-14) -------------------------

# A commit none of these repositories has: a submodule's content lives elsewhere.
ABSENT = "1234567890abcdef1234567890abcdef12345678"

GITMODULES = b"""\
[submodule "vendored"]
\tpath = vendored
\turl = https://example.com/vendored.git
[submodule "linked"]
\tpath = skills/linked
\turl = https://example.com/linked.git
"""


def _tree(repo, *entries):
    """A tree object of ``(name, oid, mode)`` entries, written to ``repo``."""
    builder = repo.TreeBuilder()
    for name, oid, mode in entries:
        builder.insert(name, oid, mode)
    return builder.write()


@pytest.fixture
def submodules(tmp_path_factory):
    """One commit whose tree holds what a plain file tree does not, as
    ``git+file:///…``: two submodules (``vendored`` at the top, ``skills/linked``
    beside the skill), a symlink, and an executable.
    """
    root = tmp_path_factory.mktemp("submodules")
    repo = pygit2.init_repository(str(root), bare=False, initial_head="main")
    blob, gitlink = repo.create_blob, pygit2.Oid(hex=ABSENT)
    tree = partial(_tree, repo)

    TREE = pygit2.GIT_FILEMODE_TREE
    skill = blob(b"---\nname: x\ndescription: A.\n---\n\nbody\n")
    skills = tree(
        ("x", tree(("SKILL.md", skill, pygit2.GIT_FILEMODE_BLOB)), TREE),
        ("linked", gitlink, pygit2.GIT_FILEMODE_COMMIT),
    )
    top = tree(
        ("skills", skills, TREE),
        ("vendored", gitlink, pygit2.GIT_FILEMODE_COMMIT),
        (".gitmodules", blob(GITMODULES), pygit2.GIT_FILEMODE_BLOB),
        ("guide", blob(b"skills/x/SKILL.md"), pygit2.GIT_FILEMODE_LINK),
        ("run.sh", blob(b"#!/bin/sh\necho hi\n"), pygit2.GIT_FILEMODE_BLOB_EXECUTABLE),
    )
    repo.create_commit("refs/heads/main", SIGNATURE, SIGNATURE, "one", top, [])
    return SimpleNamespace(path=root, repo=repo)


@pytest.mark.unit
def test_a_submodule_is_left_out_of_the_export_and_the_rest_is_written(
    submodules, tmp_path
):
    root = materialise_git(_fetch(submodules), tmp_path)

    assert (root / "skills" / "x" / "SKILL.md").read_text().endswith("body\n")
    assert not (root / "vendored").exists()
    assert not (root / "skills" / "linked").exists()
    # .gitmodules, SKILL.md, guide and run.sh: the two submodules wrote nothing.
    assert (root / COMMIT_FILE).read_text().split()[1] == "4"


@pytest.mark.unit
def test_a_symlink_and_an_executable_are_exported_as_regular_files(
    submodules, tmp_path
):
    root = materialise_git(_fetch(submodules), tmp_path)

    guide, script = root / "guide", root / "run.sh"
    assert not guide.is_symlink()
    assert guide.read_text() == "skills/x/SKILL.md"
    assert script.read_bytes() == b"#!/bin/sh\necho hi\n"
    assert script.stat().st_mode & 0o111 == 0


@pytest.mark.unit
@pytest.mark.parametrize("name", ["..", "..\\x", "C:x", "..."])
def test_a_tree_entry_that_would_climb_out_of_the_export_is_refused(name, tmp_path):
    """``TreeBuilder`` will not write these, but a crafted tree object can hold
    one, and a clone carries it as it is. ``..\\x`` and ``C:x`` are plain names
    on POSIX and climb out of the export on Windows."""
    root = tmp_path / "crafted"
    repo = pygit2.init_repository(str(root), bare=False, initial_head="main")
    raw = f"100644 {name}\0".encode() + repo.create_blob(b"out\n").raw
    tree = repo.odb.write(pygit2.GIT_OBJECT_TREE, raw)
    repo.create_commit("refs/heads/main", SIGNATURE, SIGNATURE, "one", tree, [])

    with pytest.raises(SourceError, match="the tree holds an entry named "):
        materialise_git(_fetch(SimpleNamespace(path=root)), tmp_path / "cache")


@pytest.mark.unit
def test_a_plugin_holding_a_submodule_serves_the_rest(submodules, tmp_path):
    knowledge_base = KnowledgeBase(
        _config(submodules, subdir="skills", skills=["."]), tmp_path / "cache"
    )

    assert knowledge_base.status["plugins"]["library"]["status"] == "ok"
    assert "body" in served(knowledge_base.catalogue, "skill://library/x/SKILL.md")


@pytest.mark.unit
def test_an_entry_named_like_a_kb_stamp_is_left_out_of_the_export(tmp_path):
    root = tmp_path / "origin"
    repo = pygit2.init_repository(str(root), bare=False, initial_head="main")
    TREE, BLOB = pygit2.GIT_FILEMODE_TREE, pygit2.GIT_FILEMODE_BLOB
    tree = partial(_tree, repo)

    skill = repo.create_blob(b"---\nname: x\ndescription: A.\n---\n\nbody\n")
    stray = repo.create_blob(b"stray\n")
    top = tree(
        (
            "skills",
            tree(
                ("x", tree(("SKILL.md", skill, BLOB)), TREE),
                (".mcp-kb-x", stray, BLOB),
            ),
            TREE,
        ),
        (COMMIT_FILE, tree(("inside", stray, BLOB)), TREE),
    )
    repo.create_commit("refs/heads/main", SIGNATURE, SIGNATURE, "one", top, [])
    origin = SimpleNamespace(path=root, repo=repo)

    export = materialise_git(_fetch(origin), tmp_path / "fetch")

    assert (export / COMMIT_FILE).is_file()
    assert not (export / "skills" / ".mcp-kb-x").exists()
    # The stamp is the commit, then the count of files written: SKILL.md is the
    # only file. Upstream's .mcp-kb-commit/inside and skills/.mcp-kb-x wrote none.
    assert (export / COMMIT_FILE).read_text().split()[1] == "1"


def _in_a_submodule(subdir, key):
    return (
        f"{subdir} belongs to a git submodule in {key},"
        " and kb serves only what is in the repository"
    )


@pytest.mark.unit
@pytest.mark.parametrize("subdir", ["vendored", "vendored/x", "skills/linked"])
def test_a_plugin_rooted_in_a_submodule_fails_alone_and_says_so(
    submodules, subdir, tmp_path
):
    knowledge_base = KnowledgeBase(
        _config(submodules, subdir=subdir), tmp_path / "cache"
    )

    key = _key(submodules)
    plugin = knowledge_base.status["plugins"]["library"]
    assert plugin["status"] == "failed"
    assert plugin["error"] == _in_a_submodule(subdir, key)
    assert knowledge_base.status["fetches"][key]["status"] == "ok"


@pytest.mark.unit
def test_a_marketplace_in_a_submodule_says_so(submodules, tmp_path):
    name = submodules.path.name
    config = Config.model_validate(
        {
            "sources": [{"name": "lab", "url": f"git+file://{submodules.path.parent}"}],
            "marketplaces": [{"name": "market", "source": f"lab://{name}//vendored"}],
            "libraries": [{"name": "market", "marketplace": "market"}],
        }
    )
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")

    status = knowledge_base.status
    assert (
        status["libraries"]["market"]["error"] == "marketplace market could not be read"
    )
    assert status["marketplaces"]["market"]["error"] == _in_a_submodule(
        "vendored", f"lab://{name}"
    )


@pytest.mark.unit
def test_both_loaders_name_a_submodule(submodules, tmp_path):
    knowledge_base = KnowledgeBase(_config(submodules), tmp_path / "cache")
    served_trees = ServedTrees(
        ("lab",), knowledge_base.served_tree, knowledge_base.served_moves
    )
    key = _key(submodules)
    for loader in (knowledge_base.loaders["lab"], served_trees):
        with pytest.raises(SourceError) as raised:
            loader.materialise(f"{key}//vendored/x")
        assert str(raised.value) == _in_a_submodule("vendored/x", key)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("gitmodules", "subdir"),
    [
        (None, "vendored"),
        (GITMODULES, "vendored2"),
        (GITMODULES, "linked"),
        (b"\tpath = .\n", "nowhere"),
        (b"\tpath =\n\tnowhere\n", "nowhere"),
        (b"\tpath = nowhere\n\xff\n", "nowhere"),
    ],
    ids=[
        "no file",
        "a longer name",
        "a last segment",
        "the root",
        "no value",
        "not UTF-8",
    ],
)
def test_a_path_gitmodules_does_not_list_is_not_a_directory(
    gitmodules, subdir, tmp_path
):
    """A submodule the file has no entry for cannot be told from a missing folder."""
    if gitmodules is not None:
        (tmp_path / ".gitmodules").write_bytes(gitmodules)
    assert (
        not_in(subdir, "lab://r", tmp_path) == f"{subdir} is not a directory in lab://r"
    )


@pytest.mark.unit
def test_an_unreachable_remote_is_a_source_error(tmp_path):
    fetch = Fetch(
        key="lab://nothing-here",
        backend="git",
        url=f"file://{tmp_path / 'nothing-here'}",
    )

    with pytest.raises(SourceError, match="lab://nothing-here: clone failed"):
        materialise_git(fetch, tmp_path / "cache")


# -- an export is never written where one is being served ----------------------


@pytest.mark.unit
def test_a_new_export_leaves_the_old_one_whole(origin, tmp_path):
    """The record a live snapshot holds names a tree; a refresh must not touch it.

    Each commit gets its own directory, so the export a reader is part way
    through is never the export the refresh is writing.
    """
    source = _fetch(origin, ref="main")
    old = materialise_git(source, tmp_path)
    _advance(origin)

    new = materialise_git(source, tmp_path)

    assert new != old
    assert "second" in _body(old)
    assert "third" in _body(new)


@pytest.mark.unit
def test_a_read_in_flight_survives_a_refresh_that_moved_the_ref(origin, tmp_path):
    """server.py's contract, for a git source: a request already in flight
    finishes against the catalogue it started with."""
    knowledge_base = KnowledgeBase(_config(origin, ref="main"), tmp_path / "cache")
    serving = knowledge_base.snapshot
    _advance(origin)

    assert knowledge_base.refresh() == [_key(origin, ref="main")]
    assert "second" in served(serving.catalogue, "skill://library/x/SKILL.md")
    assert "third" in served(knowledge_base.catalogue, "skill://library/x/SKILL.md")


@pytest.mark.unit
def test_an_export_is_complete_before_it_is_visible(origin, tmp_path, monkeypatch):
    """The rename is the last thing that happens.

    Nothing writes into a commit directory after it exists, so the instant one
    appears it already holds the whole tree and the stamp that says so -- one
    fact rather than two, which is what makes a crash recoverable.
    """
    real = Path.rename
    whole = {}

    def spy(self, target):
        stamp = self / COMMIT_FILE
        skill = self / "skills" / "x" / "SKILL.md"
        whole[str(target)] = stamp.is_file() and skill.is_file()
        return real(self, target)

    monkeypatch.setattr(Path, "rename", spy)
    root = materialise_git(_fetch(origin), tmp_path)

    assert whole[str(root)] is True


@pytest.mark.unit
def test_a_stamped_export_missing_its_files_is_rebuilt(origin, tmp_path):
    """An interrupted delete leaves the stamp behind -- it is not proof enough.

    This is the tree that used to be reused forever: the stamp named the right
    commit, the directory existed, and the skills were gone.
    """
    source = _fetch(origin)
    root = materialise_git(source, tmp_path)
    (root / "skills" / "x" / "SKILL.md").unlink()

    again = materialise_git(source, tmp_path)

    assert "second" in _body(again)


@pytest.mark.unit
def test_a_truncated_export_is_rebuilt_across_a_restart(origin, tmp_path):
    """The crash half of it, end to end: a restart must not report `ok` over a
    tree whose bodies are gone."""
    cache = tmp_path / "cache"
    config = _config(origin, ref="main")
    KnowledgeBase(config, cache)
    export = next((cache / "src" / _fetch(origin, ref="main").slug).iterdir())
    (export / "skills" / "x" / "SKILL.md").unlink()

    restarted = KnowledgeBase(config, cache)
    restarted.refresh()

    assert restarted.status["fetches"][_key(origin, ref="main")]["status"] == "ok"
    assert "second" in served(restarted.catalogue, "skill://library/x/SKILL.md")


@pytest.mark.unit
def test_a_rebuild_never_interrupts_a_reader_of_the_served_tree(origin, tmp_path):
    """Measured on this branch as 524 failed reads in 14 634; now none.

    A commit that has not moved exports to the same directory, so repairing an
    export that lost files means rebuilding at the path the live snapshot is
    serving out of. The repair is right; doing it there is not.
    """
    source = _fetch(origin, ref="main")
    root = materialise_git(source, tmp_path)
    served = root / "skills" / "x" / "SKILL.md"
    errors: list[str] = []
    stop = threading.Event()

    def read():
        while not stop.is_set():
            try:
                if "second" not in served.read_text():
                    errors.append("torn")
            except OSError as exc:
                errors.append(type(exc).__name__)

    readers = [threading.Thread(target=read, daemon=True) for _ in range(6)]
    for reader in readers:
        reader.start()
    try:
        current = root
        for round_ in range(4):
            # A file the stamp does not account for: the export no longer holds
            # the commit it claims, which is what makes the next pass rebuild.
            (current / f"unaccounted{round_}.md").write_text("not in the stamp\n")
            current = materialise_git(source, tmp_path)
            time.sleep(0.05)
    finally:
        stop.set()
        for reader in readers:
            reader.join(timeout=5)

    assert errors == []
    assert "second" in _body(root), "the tree the readers held is still whole"


@pytest.mark.unit
def test_a_crashed_export_leaves_nothing_at_a_commit_path(origin, tmp_path):
    """What a crash may leave behind is an unreferenced work directory, and
    never a half tree at the name of the commit a later export would trust."""
    source = _fetch(origin)
    home = tmp_path / "src" / source.slug
    half = home / (exports.WORK_PREFIX + origin.second)
    (half / "skills").mkdir(parents=True)
    (half / "skills" / "leftover.md").write_text("never finished\n")

    root = materialise_git(source, tmp_path)

    assert not half.exists()
    assert not (root / "skills" / "leftover.md").exists()
    assert "second" in _body(root)


@pytest.mark.unit
def test_superseded_exports_are_collected_once_nothing_can_be_reading_them(
    origin, tmp_path
):
    """The cache holds the commits a source moved through recently, not every
    commit it ever saw -- but the one the previous snapshot was built against
    stays, however old it is."""
    source = _fetch(origin, ref="main")
    oldest = materialise_git(source, tmp_path)
    _advance(origin, "third")
    previous = materialise_git(source, tmp_path)
    _advance(origin, "fourth")
    for export in (oldest, previous):
        aged = export.stat().st_mtime - exports.GRACE_SECONDS - 60
        os.utime(export, (aged, aged))

    newest = materialise_git(source, tmp_path)

    assert sorted(p.name for p in (tmp_path / "src" / source.slug).iterdir()) == (
        sorted([previous.name, newest.name])
    )


@pytest.mark.unit
def test_a_second_materialise_reuses_the_clone(origin, tmp_path, monkeypatch):
    source = _fetch(origin)
    materialise_git(source, tmp_path)

    def must_not_clone(*args, **kwargs):
        raise AssertionError("the clone must not be repeated")

    monkeypatch.setattr(pygit2, "clone_repository", must_not_clone)

    assert "second" in _body(materialise_git(source, tmp_path))


@pytest.mark.unit
def test_an_export_is_not_repeated_for_a_commit_already_exported(origin, tmp_path):
    """/reindex must not delete and rewrite a tree the snapshot is serving."""
    source = _fetch(origin)
    root = materialise_git(source, tmp_path)
    (root / "skills" / "x" / "SKILL.md").write_text("proof this file was not rewritten")

    materialise_git(source, tmp_path)

    assert _body(root) == "proof this file was not rewritten"


# -- as kubed-mcp's loader ------------------------------------------------------


def _loader(origin, cache):
    """The loader kb makes for ``_config``'s source, the scheme ``lab``."""
    return loaders(_config(origin), cache)["lab"]


@pytest.mark.unit
def test_an_address_is_its_fetchs_tree_with_the_subdir_inside_it(origin, tmp_path):
    """Two plugins in one repository at one commit are one export (SRC-53)."""
    loader = _loader(origin, tmp_path)
    name = origin.path.name
    root = loader.materialise(f"lab://{name}?ref=main")

    assert loader.materialise(f"lab://{name}//docs?ref=main") == root / "docs"
    with pytest.raises(SourceError, match=f"nope is not a directory in lab://{name}"):
        loader.materialise(f"lab://{name}//nope?ref=main")


@pytest.mark.unit
def test_kubed_mcp_serves_a_plugin_through_the_loader(origin, tmp_path):
    loader = _loader(origin, tmp_path)
    assert isinstance(loader, PluginLoader)
    mcp = QuickMCP("kb")
    mcp.add_loader(loader)

    plugin = mcp.add_plugin(f"lab://{origin.path.name}", namespace="library")

    assert plugin.skills == ("skill://library/x/SKILL.md",)
    with pytest.raises(PluginError, match="lab://missing: clone failed"):
        mcp.add_plugin("lab://missing", namespace="other")


def _repository_holding(root, name):
    """A one-commit repository at ``root`` whose only skill is ``name``."""
    skill = root / "skills" / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: The {name} repository.\n---\n\n{name}\n"
    )
    repo = pygit2.init_repository(str(root), bare=False, initial_head="main")
    repo.index.add_all()
    repo.index.write()
    repo.create_commit(
        "refs/heads/main", SIGNATURE, SIGNATURE, "one", repo.index.write_tree(), []
    )
    return root


def _pointing_at(base):
    """A config whose `lab` source is ``base``: same plugin, same fetch key."""
    return Config.model_validate(
        {
            "sources": [{"name": "lab", "url": f"git+file://{base}"}],
            "plugins": [
                {
                    "name": "library",
                    "source": "lab://repo",
                }
            ],
            "libraries": [{"name": "library", "plugins": ["library"]}],
        }
    )


@pytest.mark.unit
def test_a_source_remapped_to_another_repository_serves_the_new_one(tmp_path):
    """The slug is a digest of the fetch key, and the key -- `lab://repo` --
    says nothing about where `lab` points. Change the source's url and the
    same key resolves to a different repository at the same slug, so opening
    whatever clone is there went on serving the old one for as long as the
    cache volume lived. Both repositories are named `repo` under a different
    parent, which is exactly what remapping a host looks like."""
    _repository_holding(tmp_path / "a" / "repo", "alpha")
    _repository_holding(tmp_path / "b" / "repo", "beta")
    cache = tmp_path / "cache"

    first = KnowledgeBase(_pointing_at(tmp_path / "a"), cache)
    assert [s.name for s in first.index.visible()] == ["alpha"]

    second = KnowledgeBase(_pointing_at(tmp_path / "b"), cache)

    assert [s.name for s in second.index.visible()] == ["beta"]
    assert "beta" in served(second.catalogue, "skill://library/beta/SKILL.md")
    assert second.status["plugins"]["library"]["status"] == "ok"


# -- fingerprint ---------------------------------------------------------------


@pytest.mark.unit
def test_the_fingerprint_is_the_exported_commit_and_moves_with_the_tip(
    origin, tmp_path
):
    source = _fetch(origin, ref="main")
    root = materialise_git(source, tmp_path)
    before = fingerprint_git(source, tmp_path, root)

    assert before == {
        "commit": origin.second,
        "files": 2,
        "ref": "main",
        "remote": origin.second,
    }

    third = _advance(origin)
    after = fingerprint_git(source, tmp_path, root)

    assert after != before
    assert after["remote"] == third
    assert "third" in _body(materialise_git(source, tmp_path))


@pytest.mark.unit
def test_the_fingerprint_of_the_default_branch_follows_head(origin, tmp_path):
    source = _fetch(origin)
    root = materialise_git(source, tmp_path)

    assert fingerprint_git(source, tmp_path, root)["remote"] == origin.second
    third = _advance(origin)
    assert fingerprint_git(source, tmp_path, root)["remote"] == third


@pytest.mark.unit
def test_a_pinned_sha_fingerprints_without_touching_the_remote(
    origin, tmp_path, monkeypatch
):
    """A pinned commit cannot move, so asking the remote about it is pure cost."""
    source = _fetch(origin, ref=origin.first)
    root = materialise_git(source, tmp_path)

    def must_not_connect(*args, **kwargs):
        raise AssertionError("a pinned sha must not reach the remote")

    monkeypatch.setattr(pygit2.Remote, "connect", must_not_connect)
    monkeypatch.setattr(pygit2.Remote, "list_heads", must_not_connect)

    assert fingerprint_git(source, tmp_path, root) == {
        "commit": origin.first,
        "files": 2,
        "ref": origin.first,
        "remote": origin.first,
    }


@pytest.mark.unit
def test_a_ref_that_vanished_from_the_remote_is_a_source_error(origin, tmp_path):
    source = _fetch(origin, ref="v1")
    root = materialise_git(source, tmp_path)
    origin.repo.references["refs/tags/v1"].delete()

    with pytest.raises(SourceError, match="'v1' not found"):
        fingerprint_git(source, tmp_path, root)


# -- credentials ---------------------------------------------------------------


@pytest.mark.unit
def test_a_token_is_never_written_down(origin, tmp_path):
    """The remote saved in the clone is the URL from the config, credentials apart."""
    source = _fetch(
        origin,
        auth={"username": "x-access-token", "password": SecretStr("ghp-not-a-real")},
    )

    materialise_git(source, tmp_path)

    written = [
        p.read_bytes()
        for p in (tmp_path / "git" / source.slug).rglob("*")
        if p.is_file()
    ]
    assert not any(b"ghp-not-a-real" in blob for blob in written)


@pytest.mark.unit
def test_an_unset_credential_is_a_source_error(origin, tmp_path):
    source = _fetch(
        origin,
        auth={"username": "x-access-token", "password": "env://GIT_TOKEN"},
        environ={},
    )

    with pytest.raises(SourceError, match="GIT_TOKEN"):
        materialise_git(source, tmp_path)


# -- through the catalogue -----------------------------------------------------


@pytest.mark.unit
def test_a_git_source_is_served_without_naming_git_anywhere(origin, tmp_path):
    """A backend is config-only: nothing it leaves in the cache may be served."""
    config = _config(origin, files=["**/*"])
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")

    assert [s.name for s in knowledge_base.index.visible()] == ["x"]
    assert knowledge_base.status["plugins"]["library"]["status"] == "ok"
    rows = "\n".join(str(entry) for entry in knowledge_base.catalogue.entries())
    assert COMMIT_FILE not in rows
    assert "cache" not in rows
    assert origin.second not in rows
    assert "lab" not in rows
    assert knowledge_base.resources.files("library") == ["docs/guide.md"]


# -- a remote that actually authenticates --------------------------------------

USERNAME = "x-access-token"
PASSWORD = "s3cret-not-a-real-token"
CREDENTIAL = {"username": USERNAME, "password": SecretStr(PASSWORD)}
WRONG = {"username": USERNAME, "password": SecretStr("wrong-" + PASSWORD)}


def _backend():
    """``git-http-backend``, or None where git is not installed."""
    try:
        done = subprocess.run(
            ["git", "--exec-path"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):  # pragma: no cover - no git
        return None
    backend = Path(done.stdout.strip()) / "git-http-backend"
    return backend if backend.is_file() else None  # pragma: no cover - no git


def _cgi_handler(root, backend):
    """A smart-HTTP git server that answers 401 until it is given the password."""
    expected = "Basic " + base64.b64encode(f"{USERNAME}:{PASSWORD}".encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            """Quiet: the default writes every request to stderr."""

        def _serve(self):
            if self.headers.get("Authorization") != expected:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="git"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            path, _, query = self.path.partition("?")
            length = int(self.headers.get("Content-Length") or 0)
            done = subprocess.run(
                [str(backend)],
                input=self.rfile.read(length),
                capture_output=True,
                env={
                    "PATH": os.environ.get("PATH", ""),
                    "GIT_PROJECT_ROOT": str(root),
                    "GIT_HTTP_EXPORT_ALL": "1",
                    "REQUEST_METHOD": self.command,
                    "PATH_INFO": path,
                    "QUERY_STRING": query,
                    "REMOTE_USER": USERNAME,
                    "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                    "CONTENT_LENGTH": str(length),
                },
            )
            head, _, body = done.stdout.partition(b"\r\n\r\n")
            self.send_response(500 if done.returncode else 200)
            for line in head.splitlines():
                key, _, value = line.partition(b":")
                if key.lower() != b"status":
                    self.send_header(key.decode(), value.strip().decode())
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = _serve
        do_POST = _serve

    return Handler


@pytest.fixture
def private(tmp_path_factory):
    """The two-commit repository again, behind HTTP Basic auth on a loopback port.

    The only remote in the suite that asks for a credential, which is what makes
    it the only one that can prove the credential is actually supplied -- and
    the only one libgit2 will clone shallow.
    """
    backend = _backend()
    if backend is None:  # pragma: no cover - git is installed everywhere this runs
        pytest.skip("git-http-backend is not installed")
    home = tmp_path_factory.mktemp("private")
    work = home / "work"
    repo = pygit2.init_repository(str(work), bare=False, initial_head="main")
    first = _commit(repo, work, "first", [], "one")
    second = _commit(repo, work, "second", [first], "two")
    bare = pygit2.clone_repository(str(work), str(home / "priv.git"), bare=True)
    # A stock server answers a fetch only for a ref it advertises; GitHub answers
    # for any commit it holds, which is what an older pin needs from a depth-1
    # clone. This is the same permission, turned on.
    bare.config["uploadpack.allowAnySHA1InWant"] = True
    bare.free()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _cgi_handler(home, backend))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield SimpleNamespace(
            url=f"git+http://127.0.0.1:{server.server_address[1]}/priv.git",
            first=str(first),
            second=str(second),
        )
    finally:
        server.shutdown()
        server.server_close()


def _private(private, ref=None, auth=CREDENTIAL) -> Fetch:
    """The fetch for the private remote, through a `private` source that
    carries the credential."""
    host, _, repo = private.url.rpartition("/")
    address = f"private://{repo}" + (f"?ref={ref}" if ref else "")
    config = Config.model_validate(
        {
            "sources": [{"name": "private", "url": host, "auth": auth}],
            "plugins": [{"name": "library", "source": address}],
            "libraries": [{"name": "library", "plugins": ["library"]}],
        }
    )
    return fetch_for(config, config.plugins[0].address)


def _anonymous(private, ref=None) -> Fetch:
    """``_private``'s fetch through a source without ``auth``: the same key and
    clone, and no credential to send."""
    host, _, repo = private.url.rpartition("/")
    address = f"private://{repo}" + (f"?ref={ref}" if ref else "")
    config = Config.model_validate(
        {
            "sources": [{"name": "private", "url": host}],
            "plugins": [{"name": "library", "source": address}],
            "libraries": [{"name": "library", "plugins": ["library"]}],
        }
    )
    return fetch_for(config, config.plugins[0].address)


@pytest.mark.unit
def test_a_private_remote_resolves_a_branch_it_has_to_authenticate_for(
    private, tmp_path
):
    """The credential has to reach the ref advertisement, not only the clone.

    A branch, a tag and an unset ref all ask the remote what it points at on
    every check. Drop the credentials there and a private repo builds only when
    it is pinned to a sha, which is the one case that never asks.
    """
    source = _private(private, ref="main")

    root = materialise_git(source, tmp_path)

    assert "second" in _body(root)
    assert fingerprint_git(source, tmp_path, root)["remote"] == private.second
    assert resolve(source, tmp_path) == private.second


@pytest.mark.unit
def test_a_private_remote_with_no_ref_resolves_head(private, tmp_path):
    source = _private(private)

    root = materialise_git(source, tmp_path)

    assert fingerprint_git(source, tmp_path, root)["remote"] == private.second


@pytest.mark.unit
def test_a_wrong_credential_fails_without_naming_the_secret(private, tmp_path):
    with pytest.raises(AccessRefused) as raised:
        materialise_git(_private(private, auth=WRONG), tmp_path)

    assert "the credentials were refused" in str(raised.value)
    assert "wrong-" not in str(raised.value)


@pytest.mark.unit
def test_the_loader_carries_its_sources_credential(private, tmp_path):
    """The source handed to the loader is what authenticates, and a refusal
    names no secret."""
    host, _, repo = private.url.rpartition("/")
    environ = {"GIT_TOKEN": PASSWORD}
    auth = {"username": USERNAME, "password": "env://GIT_TOKEN"}
    config = load_lists(
        environ,
        sources=[{"name": "private", "url": host, "auth": auth}],
        plugins=[{"name": "library", "source": f"private://{repo}"}],
        libraries=[{"name": "library", "plugins": ["library"]}],
    )
    loader = loaders(config, tmp_path)["private"]

    assert "second" in _body(loader.materialise(f"private://{repo}?ref=main"))

    environ["GIT_TOKEN"] = "wrong-" + PASSWORD
    with pytest.raises(AccessRefused, match="the credentials were refused") as raised:
        loader.materialise(f"private://{repo}?ref=main")
    assert "wrong-" not in str(raised.value)


@pytest.mark.unit
def test_an_anonymous_refusal_is_a_failed_fetch_not_a_refusal(private, tmp_path):
    """SRC-59: a remote asking a source without ``auth`` for credentials is a
    failed fetch, in words that never say whether it is private or missing."""
    fetch = _anonymous(private)

    with pytest.raises(SourceError) as raised:
        materialise_git(fetch, tmp_path)

    assert not isinstance(raised.value, AccessRefused)
    assert str(raised.value) == (
        f"{fetch.key}: clone failed: "
        "the repository needs credentials the source does not have"
    )


@pytest.mark.unit
@pytest.mark.parametrize("call", ["resolve", "fingerprint"])
def test_an_anonymous_refusal_after_the_clone_says_what_it_was_doing(
    call, private, tmp_path
):
    """The fetch of a ref and the ref listing are refused alike, each naming
    what it was doing."""
    root = materialise_git(_private(private, ref="main"), tmp_path)
    anon = _anonymous(private, ref="main")

    with pytest.raises(SourceError) as raised:
        if call == "resolve":
            resolve(anon, tmp_path)
        else:
            fingerprint_git(anon, tmp_path, root)

    doing = "fetch failed" if call == "resolve" else f"cannot reach {anon.url}"
    assert not isinstance(raised.value, AccessRefused)
    assert str(raised.value) == (
        f"{anon.key}: {doing}: "
        "the repository needs credentials the source does not have"
    )
    assert PASSWORD not in str(raised.value)


def _refused_at_boot(private, origin, tmp_path, case) -> Config:
    """``origin`` served as library ``good``, beside ``anon://priv`` on the
    private remote's host, which no request without the password gets past."""
    host = private.url.rpartition("/")[0]
    config = {
        "sources": [
            {"name": "lab", "url": f"git+file://{origin.path.parent}"},
            {"name": "anon", "url": host},
        ],
        "plugins": [{"name": "good", "source": f"lab://{origin.path.name}"}],
        "libraries": [{"name": "good", "plugins": ["good"]}],
    }
    if case == "plugin":
        config["plugins"].append({"name": "secret", "source": "anon://priv"})
        config["libraries"].append({"name": "shelf", "plugins": ["secret"]})
    elif case == "entry":
        market = tmp_path / "market"
        (market / ".claude-plugin").mkdir(parents=True)
        (market / ".claude-plugin" / "marketplace.json").write_text(
            json.dumps(
                {
                    "name": "market",
                    "owner": {"name": "someone"},
                    "plugins": [
                        {
                            "name": "secret",
                            "source": {
                                "source": "url",
                                "url": host.removeprefix("git+") + "/priv.git",
                            },
                        }
                    ],
                }
            )
        )
        config["marketplaces"] = [{"name": "market", "source": f"file://{market}"}]
        config["libraries"].append({"name": "shelf", "plugins": ["secret@market"]})
    else:
        config["marketplaces"] = [{"name": "market", "source": "anon://priv"}]
    return Config.model_validate(config)


@pytest.mark.integration
@pytest.mark.parametrize("case", ["plugin", "entry", "marketplace"])
async def test_an_anonymous_refusal_fails_its_fetch_alone_at_boot(
    case, private, origin, tmp_path
):
    """SRC-59 at the cold start: the fetch fails, the rest is served.

    ``anon://priv`` is ``/priv`` on the fixture's server, where no repository
    lives; the fixture answers 401 before it looks at the path, as GitHub
    answers for a missing repository.
    """
    config = _refused_at_boot(private, origin, tmp_path, case)

    knowledge_base = KnowledgeBase(config, tmp_path / "cache")
    health = await _health(knowledge_base)

    words = ": the repository needs credentials the source does not have"
    assert health["fetches"]["anon://priv"]["status"] == "failed"
    assert health["fetches"]["anon://priv"]["error"].endswith(words)
    if case == "marketplace":
        assert words in health["marketplaces"]["market"]["error"]
    assert health["libraries"]["good"]["skills"] == 1
    assert "authentication" not in json.dumps(health)


# -- a credential read through a reference (CFG-26, CFG-27) --------------------


def _referenced(private, **auth) -> Config:
    """``_private``'s config with its credential as references, ``auth`` over
    ``env://GIT_TOKEN``, loaded as the server loads them."""
    host, _, repo = private.url.rpartition("/")
    referenced = {"username": USERNAME, "password": "env://GIT_TOKEN", **auth}
    return load_lists(
        {"GIT_TOKEN": PASSWORD},
        sources=[{"name": "private", "url": host, "auth": referenced}],
        plugins=[{"name": "library", "source": f"private://{repo}"}],
        libraries=[{"name": "library", "plugins": ["library"]}],
    )


@pytest.mark.integration
@pytest.mark.parametrize("item", ["password", "username"])
def test_git_reads_a_rotated_reference_at_the_next_connect(private, tmp_path, item):
    """CFG-26: each call that reaches the remote reads the file again, with no
    reload between them, and the trailing newline a mounted secret has is gone."""
    right = {"username": USERNAME, "password": PASSWORD}[item]
    held = tmp_path / item
    held.write_text(f"{right}\n")
    config = _referenced(private, **{item: f"file://{held}"})
    fetch = fetch_for(config, config.plugins[0].address)
    cache = tmp_path / "cache"

    root = materialise_git(fetch, cache)
    held.write_text("wrong-202\n")
    with pytest.raises(AccessRefused) as refused:
        fingerprint_git(fetch, cache, root)
    held.write_text(f"{right}\n")

    assert fingerprint_git(fetch, cache, root)["remote"] == private.second
    assert "wrong-202" not in str(refused.value)
    assert PASSWORD not in str(refused.value)


def _missing_at_boot(case, private, origin, tmp_path, request):
    """The config loaded for ``case``: `good` on ``origin``, then `second`, whose
    ``auth`` carries the case's reference; and the fetch key `second` makes."""
    held = tmp_path / "held"
    environ: dict[str, str] = {}
    if case == "webdav-password":
        webdav = request.getfixturevalue("webdav")
        url, path = webdav.url, webdav.folder
        auth = {"username": "dr-k", "password": "env://ABSENT"}
    else:
        url, _, path = private.url.rpartition("/")
        auth = {"username": USERNAME, "password": "env://GIT_TOKEN"}
        environ["GIT_TOKEN"] = PASSWORD
    if case == "git-password":
        auth["password"] = "env://ABSENT"
    elif case == "git-username":
        auth["username"] = "env://ABSENT"
    elif case == "blank-env":
        auth["password"] = "env://BLANK"
        environ["BLANK"] = "  "
    elif case.startswith("blank-file"):
        item = case.rpartition("-")[2]
        held.write_text("  \n" if "at-load" in case else f"{auth[item]}\n")
        auth[item] = f"file://{held}"
    config = load_lists(
        environ,
        sources=[
            {"name": "lab", "url": f"git+file://{origin.path.parent}"},
            {"name": "second", "url": url, "auth": auth},
        ],
        plugins=[
            {"name": "good", "source": f"lab://{origin.path.name}"},
            {"name": "second", "source": f"second://{path}"},
        ],
        libraries=[
            {"name": "good", "plugins": ["good"]},
            {"name": "second", "plugins": ["second"]},
        ],
    )
    if "later" in case:
        held.write_text("  \n")
    return config, f"second://{path}"


BLANK_AT_LOAD = pytest.mark.xfail(
    strict=True,
    raises=ConfigError,
    reason="kubed-mcp 0.18.0rc1 fails the load for a file blank at load: "
    "kubed-io/quick-mcp#274",
)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "webdav-password",
        "git-password",
        "git-username",
        "blank-env",
        "blank-file-later-password",
        "blank-file-later-username",
        pytest.param("blank-file-at-load-password", marks=BLANK_AT_LOAD),
        pytest.param("blank-file-at-load-username", marks=BLANK_AT_LOAD),
    ],
)
async def test_a_missing_reference_fails_its_fetch_alone_at_boot(
    case, private, origin, tmp_path, request, caplog
):
    """CFG-27: no exit (SRC-41), no failed load, and the rest is served."""
    item = "username" if case.endswith("username") else "password"
    config, key = _missing_at_boot(case, private, origin, tmp_path, request)

    with caplog.at_level(logging.DEBUG):
        knowledge_base = KnowledgeBase(config, tmp_path / "cache")
        health = await _health(knowledge_base)

    assert health["fetches"][key]["status"] == "failed"
    assert f"sources[1].auth.{item}" in health["fetches"][key]["error"]
    assert health["libraries"]["good"]["skills"] == 1
    assert PASSWORD not in json.dumps(health)
    assert PASSWORD not in caplog.text


@pytest.mark.integration
@pytest.mark.parametrize("item", ["password", "username"])
async def test_a_reference_gone_by_a_refresh_makes_its_fetch_stale(
    private, tmp_path, item, caplog
):
    """CFG-27 once serving: the last good tree stays served (SRC-45)."""
    right = {"username": USERNAME, "password": PASSWORD}[item]
    held = tmp_path / item
    held.write_text(f"{right}\n")
    config = _referenced(private, **{item: f"file://{held}"})
    key = fetch_for(config, config.plugins[0].address).key
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")
    held.unlink()

    with caplog.at_level(logging.DEBUG):
        knowledge_base.refresh(force=True)
        health = await _health(knowledge_base)

    fetched = health["fetches"][key]
    assert fetched["status"] == "stale"
    assert f"sources[0].auth.{item}" in fetched["error"]
    assert "second" in served(knowledge_base.catalogue, "skill://library/x/SKILL.md")
    assert PASSWORD not in json.dumps(health)
    assert PASSWORD not in caplog.text


@pytest.mark.unit
def test_a_remote_is_cloned_bare_and_shallow(private, tmp_path):
    """Bare and shallow is the whole cost story, and only a real transport shows
    it: libgit2 refuses a shallow fetch over ``file://``."""
    fetch = _private(private)
    materialise_git(fetch, tmp_path)

    clone = tmp_path / "git" / fetch.slug
    assert pygit2.Repository(str(clone)).is_bare
    assert not (clone / ".git").exists()
    assert (clone / "shallow").is_file()


@pytest.mark.unit
def test_a_pin_below_the_shallow_tip_is_fetched_by_sha(private, tmp_path):
    """The one commit a depth-1 clone holds is the tip. An older pin is the
    reason ``ref`` is a field and not part of the URL."""
    root = materialise_git(_private(private, ref=private.first), tmp_path)

    assert "first" in _body(root)


# -- the real thing ------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(
    not os.environ.get("MCP_KB_NETWORK"), reason="needs GitHub over the network"
)
def test_a_github_source_against_the_real_thing(tmp_path):
    def github(ref=None):
        address = "github://obra/superpowers" + (f"?ref={ref}" if ref else "")
        config = Config.model_validate(
            {
                "sources": [{"name": "github", "url": "git+https://github.com"}],
                "plugins": [{"name": "superpowers", "source": address}],
                "libraries": [{"name": "superpowers", "plugins": ["superpowers"]}],
            }
        )
        return fetch_for(config, config.plugins[0].address)

    with pytest.raises(SourceError):
        # A sha that does not exist: proves the pin is fetched, not guessed.
        materialise_git(github("b36e0825a2f1c0e2c0b4d7a0e3c7b1f2a4d6e8c0"), tmp_path)

    floating = github()
    root = materialise_git(floating, tmp_path)

    assert (root / "skills").is_dir()
    stamp = fingerprint_git(floating, tmp_path, root)
    assert stamp["commit"] == stamp["remote"]

    # The GitHub-specific path the plan singles out: a pin far below the tip,
    # which a depth-1 clone cannot contain and has to fetch by sha. A floating
    # HEAD never exercises it, and neither does a pin that happens to be HEAD.
    old = github("00029480418050a896d8b41e9f10cae8bb4320ab")
    older = materialise_git(old, tmp_path)

    assert older != root
    assert fingerprint_git(old, tmp_path, older)["commit"] == old.ref


@pytest.mark.integration
@pytest.mark.skipif(
    not os.environ.get("MCP_KB_NETWORK"), reason="needs GitHub over the network"
)
async def test_the_pinned_third_party_sources_serve_corrected(tmp_path):
    """Two repositories whose skills kb skipped before SKL-66: Detection-Skills'
    Title Case names, and secskills' unquoted ``verified:`` dates. Pinned, so
    the counts move only with the corrector. Read off ``/health``, because a
    plugin's ``corrected`` is the plugin layer's report of what it serves."""
    triage = "790ebc6dbb64469d4aac6cbe7199c56e8bf157bf"
    defense = "ca53957bcd8e3b83b5d4d190bb3ad008a4f15c84"
    config = Config.model_validate(
        {
            "sources": [{"name": "github", "url": "git+https://github.com"}],
            "plugins": [
                {
                    "name": "triage",
                    "source": "github://CDESpace/Detection-Skills//skills/triage"
                    f"?ref={triage}",
                    "skills": ["."],
                },
                {
                    "name": "defense",
                    "source": "github://trilwu/secskills//secskills-defense/skills"
                    f"?ref={defense}",
                    "skills": ["."],
                },
            ],
            "libraries": [
                {"name": "triage", "plugins": ["triage"]},
                {"name": "defense", "plugins": ["defense"]},
            ],
        }
    )
    health = await _health(KnowledgeBase(config, tmp_path / "cache"))

    triaged, defended = health["plugins"]["triage"], health["plugins"]["defense"]
    # Four Detection-Skills folders break the rule and are now served renamed
    # (SKL-68), so they join the 45.
    assert health["libraries"]["triage"]["skills"] == 49, triaged.get("skipped")
    assert sum("folder" in row for row in triaged["corrected"]) == 4
    assert health["libraries"]["defense"]["skills"] == 22, defended.get("skipped")
    assert {
        "from": "Cloud Stolen Credential First Use",
        "to": "cloud-stolen-credential-first-use",
    } in [row.get("name") for row in triaged["corrected"]]
    assert {"key": "verified", "from": "2026-07-26", "to": "2026-07-26"} in [
        value for row in defended["corrected"] for value in row.get("values", ())
    ]


@pytest.mark.unit
def test_the_docs_qualify_git_file_as_not_shallow():
    """git+file:// is cloned whole, because libgit2's local transport refuses a
    shallow fetch (see the module docstring above). The CHANGELOG and the wiki's
    Sources page each describe how the git schemes are cloned, and each must say
    so rather than call every git scheme shallow.
    """
    repo = Path(__file__).parent.parent
    docs = [repo / "CHANGELOG.md"]
    if (repo / "wiki" / "Sources.md").is_file():
        docs.append(repo / "wiki" / "Sources.md")
    for path in docs:
        name = path.name
        text = path.read_text(encoding="utf-8")
        line = next(
            line
            for line in text.splitlines()
            if "git+file://" in line and "clone" in line
        )
        assert "whole" in line, f"{name}: {line!r} does not qualify git+file://"
