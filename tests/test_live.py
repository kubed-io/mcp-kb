"""``cache: live``: a read starts a background revalidation, and the first
request after it lands serves the edit.

Every test drives a real ``KnowledgeBase`` over the real WebDAV server
(``tests/webdav_server.py``), which refuses an unauthenticated request. What is
being proved is one sentence: *a file edited upstream is served by the first
request after a revalidation saw it, and everything else about the server stays
where it was.* ``landed`` is how a test waits for that revalidation: no request
waits for one.

Two quirks of the server under test:

- Its ETag is ``inode-mtime-size``, so a test that edits a file makes it a
  different length. Nextcloud's ETags are content-derived and have no such
  requirement.
- The revalidation TTL is off by default here (``TTL_SECONDS`` monkeypatched to
  zero), because a test that edits a file and reads it again does so in
  microseconds. The one test about the TTL turns it back on.
"""

import asyncio
import hashlib
import json
import logging
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from fastmcp import Client
from kubed.mcp.protocol import MCPError
from pydantic import SecretStr

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.catalogue.uris import AGENT_META
from kubed.mcp_kb.config import BasicAuth, Config
from kubed.mcp_kb.plugins import Fetch
from kubed.mcp_kb.sources import live
from kubed.mcp_kb.sources.errors import SourceError
from kubed.mcp_kb.sources.export import CORRECTIONS_FILE
from tests.conftest import (
    DEEP_YAML,
    ext_request,
    http_client,
    read_served,
    run_client,
    serve_http,
    server_of,
    serving_of,
)
from tests.webdav_server import FOLDER, PASSWORD, USERNAME

pytestmark = pytest.mark.unit

KEY = f"notes://{FOLDER}"
SKILL = "skill://notes/x"
URI = f"{SKILL}/SKILL.md"
GUIDE = "skill://notes/docs/guide.md"
PROMPT = "---\ndescription: A prompt.\n---\n\n{body}\n"
ARGUED = (
    "---\ndescription: A prompt.\narguments:\n- name: who\n  description: Whom.\n"
    "  required: true\n---\n\n{body}\n"
)
EDITED = "---\nname: x\ndescription: Edited upstream.\n---\n\nedited in nextcloud, and longer\n"
OTHER = "skill://other/z/SKILL.md"
AGENT = "---\nname: helper\ndescription: {description}\n---\n\n{body}\n"


@pytest.fixture(autouse=True)
def no_refresh_loop(monkeypatch):
    """Reads go through an MCP client, whose connection starts the server's
    lifespan; its refresh loop would list the source on its own schedule, and
    what is under test here is what a read alone asks of the server."""
    import asyncio

    from kubed.mcp_kb import server

    async def idle(knowledge_base):
        await asyncio.Event().wait()

    monkeypatch.setattr(server, "loop", idle)


@pytest.fixture(autouse=True)
def no_ttl(monkeypatch):
    """Ask the server on every read, because a test edits faster than 2 seconds."""
    monkeypatch.setattr(live, "TTL_SECONDS", 0.0)


def _knowledge_base(webdav, tmp_path, cache="live", extra=None):
    """``extra`` is one more plugin, and a library of its own to serve it."""
    config = Config.model_validate(
        {
            "sources": [
                {
                    "name": "notes",
                    "url": webdav.url,
                    "auth": {"username": USERNAME, "password": SecretStr(PASSWORD)},
                    "cache": cache,
                }
            ],
            "plugins": [
                {
                    "name": "notes",
                    "source": KEY,
                    "prompts": ["prompts/*.md"],
                    "files": ["docs/**/*"],
                },
                *([extra] if extra else []),
            ],
            "libraries": [
                {"name": "notes", "plugins": ["notes"]},
                *(
                    [{"name": extra["name"], "plugins": [extra["name"]]}]
                    if extra
                    else []
                ),
            ],
        }
    )
    return KnowledgeBase(config, tmp_path / "cache")


# -- what live mode buys -------------------------------------------------------


def test_an_edit_upstream_is_visible_on_the_next_read_without_a_refresh(
    webdav, tmp_path
):
    """SKL-37: the first request after the pass that saw the edit re-adds the
    plugin and serves the edit itself, its pin included (N6)."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "first" in read_served(knowledge_base, URI)

    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)

    assert "edited in nextcloud" in read_served(knowledge_base, URI), (
        "the first request after the pass"
    )
    assert knowledge_base.generation == 0, "no refresh happened; the read did the work"


BROKEN = "---\nname: X Edited Upstream\ndescription: Edited.\n---\n\nedited in nextcloud, and longer\n"


def test_a_live_edit_that_breaks_the_name_is_served_corrected(webdav, tmp_path):
    """SRC-56: a downloaded ``SKILL.md`` is corrected before it replaces the
    local copy, and its row is recorded at the export's root."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "first" in read_served(knowledge_base, URI)
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write("skills/x/SKILL.md", BROKEN)
    landed(knowledge_base)

    text = read_served(knowledge_base, URI)
    assert text.startswith("---\nname: x\n") and "edited in nextcloud" in text
    record = knowledge_base.served_tree(KEY) / CORRECTIONS_FILE
    assert json.loads(record.read_text()) == {
        "skills/x": {"name": {"from": "X Edited Upstream", "to": "x"}}
    }


DEEP = "---\nname: MFA Deepdive\ndescription: Deep.\n---\n\nfirst\n"
RENAMED = "skill://notes/mfa-deepdive/SKILL.md"


def test_a_live_edit_in_a_renamed_folder_is_served_where_it_is(webdav, tmp_path):
    webdav.write("skills/MFA Deepdive/SKILL.md", DEEP)
    webdav.write("skills/MFA Deepdive/notes.md", "kept\n")
    deep = {"name": "deep", "source": f"{KEY}//skills/MFA Deepdive", "skills": ["."]}
    knowledge_base = _knowledge_base(webdav, tmp_path, extra=deep)
    assert read_served(knowledge_base, RENAMED).startswith("---\nname: mfa-deepdive\n")
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write(
        "skills/MFA Deepdive/SKILL.md",
        DEEP.replace("MFA Deepdive", "MFA Deep Dive").replace(
            "first", "edited upstream, and longer"
        ),
    )
    landed(knowledge_base)

    text = read_served(knowledge_base, RENAMED)
    assert (
        text.startswith("---\nname: mfa-deepdive\n")
        and "edited upstream, and longer" in text
    )
    assert "edited upstream, and longer" in read_served(
        knowledge_base, "skill://deep/mfa-deepdive/SKILL.md"
    )
    tree = knowledge_base.served_tree(KEY)
    assert not (tree / "skills/MFA Deepdive").exists()
    assert knowledge_base.snapshot.stats(KEY)["fetched"] == 1, (
        "nothing unchanged was fetched"
    )
    assert json.loads((tree / CORRECTIONS_FILE).read_text())["skills/mfa-deepdive"] == {
        "folder": {"from": "skills/MFA Deepdive", "to": "skills/mfa-deepdive"},
        "name": {"from": "MFA Deep Dive", "to": "mfa-deepdive"},
    }


def test_a_live_fix_upstream_drops_its_row(webdav, tmp_path):
    """SRC-56: a download with nothing left to correct drops its folder's row,
    and the record goes once it is empty."""
    webdav.write("skills/x/SKILL.md", BROKEN)
    knowledge_base = _knowledge_base(webdav, tmp_path)
    record = knowledge_base.served_tree(KEY) / CORRECTIONS_FILE
    assert "skills/x" in json.loads(record.read_text())
    assert read_served(knowledge_base, URI) is not None
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write("skills/x/SKILL.md", EDITED + "\nand longer still\n")
    landed(knowledge_base)

    assert "and longer still" in read_served(knowledge_base, URI)
    assert not record.exists()


def test_the_rereading_read_builds_the_set_it_reread(webdav, tmp_path):
    """N6 and MD-57: the first request after the pass, whose view re-reads a
    live skill FastMCP now refuses, builds the set the re-read served, against that set's state, so it
    serves nothing at the skill, and nor does a read after it."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    # Served, and never read: a read now would keep a build of the set, which
    # the re-reading read would then share instead of making its own.
    plugin = next(p for p in serving_of(knowledge_base)._mcp.plugins)
    assert URI in plugin.skills

    webdav.write("skills/x/SKILL.md", "---\nname: x\ndescription: ''\n---\nBody.\n")
    landed(knowledge_base)

    assert read_served(knowledge_base, URI) is None, "the first request after the pass"
    assert read_served(knowledge_base, URI) is None, "MD-57: x no longer builds"


def test_a_remote_file_named_like_the_etag_stamp_is_never_downloaded_over_it(
    webdav, tmp_path
):
    """The folder's own ``.mcp-kb-etags.json`` is an upstream file like any
    other until the listing leaves it out: a revalidation that saw it move would
    replace kb's stamp with it."""
    from kubed.mcp_kb.sources.webdav import ETAGS_FILE

    webdav.write(ETAGS_FILE, "{}")
    knowledge_base = _knowledge_base(webdav, tmp_path)
    stamp = knowledge_base.served_tree(KEY) / ETAGS_FILE
    before = stamp.read_text(encoding="utf-8")

    webdav.write(ETAGS_FILE, json.dumps({"skills/x/SKILL.md": "forged", "pad": "x"}))
    webdav.requests.clear()
    landed(knowledge_base)

    assert stamp.read_text(encoding="utf-8") == before
    assert f"/kb/{ETAGS_FILE}" not in webdav.method("GET")


def _skill_site(serving, view_key=None):
    """The ``Site`` kubed-mcp's build hands the rewriter for x's ``SKILL.md``."""
    from kubed.mcp.plugins import Site

    plugin = next(p for p in serving._mcp.plugins if p.namespace == "notes")
    assert URI in plugin.skills
    return Site(
        plugin=plugin,
        namespace=plugin.namespace,
        kind="skill",
        path="skills/x/SKILL.md",
        uri=URI,
        view=view_key,
        admitted=(plugin,),
        skills={"skills/x": SKILL},
    )


def test_a_build_pinned_before_a_refresh_publishes_reads_its_own_state(
    webdav, tmp_path
):
    """A refresh publishing from another thread while a build is in flight: the
    build's rewriter reads the state its request's view pinned, not the new one;
    a build no view pinned reads what is published now.

    The refresh lands inside an ``agents/get``'s build, after its view and
    kubed-mcp both pinned: that request answers from its own generation, kb's
    ``_meta`` key included, and the next one from the new generation (AGT-17).
    Since kubed-mcp 0.4.2 it takes its state after the view, so a refresh inside
    the view would land before both pins; the build's first rewrite is where
    one lands after them. The rewriter goes in after the handshake because, from
    kubed-mcp 0.6, the handshake's skill count builds too."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace

    command = "---\ndescription: Cite.\n---\nUse notes:x.\n"
    webdav.write("prompts/cite.md", command)
    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    webdav.write(
        "agents/a.md",
        "---\nname: a\ndescription: Cites.\nskills: [x, y]\n---\n"
        "Use notes:x and notes:y.\n",
    )
    knowledge_base = _knowledge_base(webdav, tmp_path)
    serving = serving_of(knowledge_base)
    text = (webdav.root / "skills/x/SKILL.md").read_text()
    pinned = contextvars.copy_context()
    view = pinned.run(serving.view)
    site = _skill_site(serving, view.key)
    # The same build's command: its body cites x by its qualified name (D6).
    cite = replace(
        site, kind="command", path="prompts/cite.md", uri="prompt://notes/cite.md"
    )
    plugin = site.plugin

    # x renamed y: x's SKILL.md is gone, so x no longer serves.
    (webdav.root / "skills/x/SKILL.md").unlink()
    webdav.skill("y", "renamed")
    refreshed: list[list[str]] = []

    def refresh_inside_the_build(site, text):
        # The plugin layer has taken its state, and kb's view its published
        # one: a refresh publishing from another thread now lands after both.
        if not refreshed:
            with ThreadPoolExecutor(1) as pool:
                done = pool.submit(knowledge_base.refresh, force=True)
                refreshed.append(done.result())
        return text

    async def get_twice(client):
        # After kb's own rewriter, as a build calls them in order, and after
        # the handshake, whose skill count builds too.
        serving._mcp.add_rewriter(refresh_inside_the_build)
        first = await ext_request(client, "agents/get", name="notes_a")
        return first, await ext_request(client, "agents/get", name="notes_a")

    first, then = run_client(knowledge_base, get_twice)
    assert refreshed == [[KEY]]
    assert first["instructions"] == "Use skill://notes/x/SKILL.md and notes:y."
    assert first["_meta"][AGENT_META]["skills"] == {"x": "skill://notes/x/SKILL.md"}
    assert then["instructions"] == "Use notes:x and skill://notes/y/SKILL.md."
    assert then["_meta"][AGENT_META]["skills"] == {"y": "skill://notes/y/SKILL.md"}
    assert serving._published.snapshot.index.get(SKILL.removeprefix("skill://")) is None

    assert "first" in pinned.run(serving.rewrite, site, text)
    with pytest.raises(ValueError, match="not one kb found"):
        contextvars.Context().run(serving.rewrite, site, text)

    # The pinned build renders the command against its own generation's names,
    # where x serves; the generation published since serves no x to name.
    rendered = pinned.run(serving.rewrite, cite, command)
    assert rendered.endswith("Use skill://notes/x/SKILL.md.\n")
    assert contextvars.Context().run(serving.rewrite, cite, command) == command
    prompt = pinned.run(
        serving.read_command, rendered, "prompts/cite.md", "notes_cite", plugin
    )
    assert prompt.file.template == "Use skill://notes/x/SKILL.md.\n"


def test_a_build_pinned_before_a_serve_that_raises_reads_its_own_generation(
    webdav, tmp_path, monkeypatch
):
    """A refresh whose ``serve()`` raises serves nothing new: a build pinned
    before it reads its own generation, inside the window too, and after it
    both a pinned and an unpinned build read the generation still served."""
    import contextvars

    knowledge_base = _knowledge_base(webdav, tmp_path)
    serving = serving_of(knowledge_base)
    mcp = serving._mcp
    previous = serving._published
    text = (webdav.root / "skills/x/SKILL.md").read_text()
    pinned = contextvars.copy_context()
    view = pinned.run(serving.view)
    site = _skill_site(serving, view.key)
    during = {}

    def refused(staging):
        # A build of the set served, made while the new state is swapped in.
        try:
            during["pinned"] = pinned.run(serving.rewrite, site, text)
        except ValueError as exc:
            during["pinned"] = f"raised: {exc}"
        raise RuntimeError("the plugin layer fell over")

    monkeypatch.setattr(mcp, "serve", refused)
    webdav.write("skills/x/.draft.md", "draft\n")
    with pytest.raises(RuntimeError, match="fell over"):
        knowledge_base.refresh(force=True)

    assert "first" in during["pinned"]
    assert serving._published is previous
    assert "first" in pinned.run(serving.rewrite, site, text)
    assert "first" in contextvars.Context().run(serving.rewrite, site, text)


def test_an_edit_upstream_fastmcp_refuses_unlists_the_skill(webdav, tmp_path):
    """MD-57 for a live skill: once it no longer builds, nothing names it --
    from the first request after the pass on (N6)."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "skill://notes/x/SKILL.md" in read_served(
        knowledge_base, "skill://notes/_index.md"
    )

    webdav.write("skills/x/SKILL.md", "---\nname: x\ndescription: ''\n---\nBody.\n")
    landed(knowledge_base)

    assert read_served(knowledge_base, URI) is None, "the first request after the pass"
    index = read_served(knowledge_base, "skill://notes/_index.md")
    assert index is None or "skill://notes/x" not in index
    assert knowledge_base.generation == 0, "the read did it, not a refresh"


def test_a_skill_a_live_edit_breaks_is_logged_once(webdav, tmp_path, caplog):
    """K6 D5: a skill a live re-read newly skips is a ``skipped`` row, and the
    re-read logs it once, by kb, as a refresh would; a refresh after it does
    not say it again. The first request after the pass is the one that skips
    it (N6)."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "first" in read_served(knowledge_base, URI)
    reason = "description must contain 1-1024 characters"

    with caplog.at_level(logging.WARNING):
        webdav.write("skills/x/SKILL.md", "---\nname: x\ndescription: ''\n---\nBody.\n")
        landed(knowledge_base)
        assert read_served(knowledge_base, URI) is None, (
            "the first request after the pass"
        )
        knowledge_base.refresh(force=True)

    assert knowledge_base.generation == 1
    rows = knowledge_base.status["plugins"]["notes"]["skipped"]
    assert {"path": "skills/x", "reason": reason} in rows
    lines = [r.getMessage() for r in caplog.records if "skills/x" in r.getMessage()]
    assert lines == [f"plugin notes skips 'skills/x': {reason}"]


def test_a_library_level_file_is_revalidated_too(webdav, tmp_path):
    """A skill's instructions are not the only thing a live source serves."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert read_served(knowledge_base, GUIDE) == "library-level guidance\n"

    webdav.write("docs/guide.md", "guidance, revised and lengthened upstream\n")
    landed(knowledge_base)

    assert "revised and lengthened" in read_served(knowledge_base, GUIDE)


async def _rendered(client, name, **arguments) -> str:
    got = await client.get_prompt(name, arguments)
    return "".join(m.content.text for m in got.messages)


async def test_a_live_prompt_edit_serves_from_the_request_that_notices_it(
    webdav, tmp_path
):
    """PRM-58, PRM-59: the first request after the pass that saw an edit
    re-reads it and serves the edit, with its arguments."""
    webdav.write("prompts/p.md", PROMPT.format(body="the first body"))
    kb = _knowledge_base(webdav, tmp_path)
    async with Client(server_of(kb)) as client:
        assert "the first body" in await _rendered(client, "notes_p")
        webdav.write(
            "prompts/p.md", ARGUED.format(body="the second, longer body {{ who }}")
        )
        landed(kb)
        assert "the second, longer body you" in await _rendered(  # the first after it
            client, "notes_p", who="you"
        )
        (listed,) = [p for p in await client.list_prompts() if p.name == "notes_p"]
        assert [a.name for a in listed.arguments] == ["who"]


async def _keeps_the_last_good_build(webdav, tmp_path, caplog, broken, reason):
    webdav.write("prompts/p.md", PROMPT.format(body="the first body"))
    kb = _knowledge_base(webdav, tmp_path)
    async with Client(server_of(kb)) as client:
        assert "the first body" in await _rendered(client, "notes_p")
        webdav.write("prompts/p.md", broken)
        landed(kb)
        with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb"):
            assert "the first body" in await _rendered(client, "notes_p")
            assert "the first body" in await _rendered(client, "notes_p")
        warned = [
            r.getMessage() for r in caplog.records if "not read again" in r.getMessage()
        ]
        assert len(warned) == 1 and "prompts/p.md" in warned[0], warned
        assert reason in warned[0], warned
        assert str(tmp_path) not in warned[0], warned
        webdav.write(
            "prompts/p.md", PROMPT.format(body="the third body, longest of all")
        )
        landed(kb)
        assert "the third body" in await _rendered(
            client, "notes_p"
        )  # the first after it
        assert "the third body" in await _rendered(client, "notes_p")


async def test_a_live_prompt_saved_mid_edit_keeps_the_last_good_build(
    webdav, tmp_path, caplog
):
    """PRM-60: an unquoted `[a] [b]` is no YAML at all."""
    await _keeps_the_last_good_build(
        webdav,
        tmp_path,
        caplog,
        "---\ndescription: A prompt.\nargument-hint: [a] [b]\n---\n\nthe edited body\n",
        "did not find expected key",
    )


async def test_a_live_prompt_saved_too_deep_keeps_the_last_good_build(
    webdav, tmp_path, caplog, frontmatter_out_of_stack
):
    await _keeps_the_last_good_build(
        webdav,
        tmp_path,
        caplog,
        f"---\ndescription: A prompt.\nx: {DEEP_YAML}\n---\n\nthe edited body\n",
        "nested too deeply",
    )


def test_a_prompt_broken_by_a_refresh_does_not_block_a_live_skill_edit(
    webdav, tmp_path, caplog
):
    """PRM-60: a refresh that finds the plugin's only prompt broken adds the
    plugin with no prompt read, so a later re-read has no prompt to vet, and a
    skill's edit serves from the first request after the pass."""
    webdav.write("prompts/p.md", PROMPT.format(body="the first body"))
    kb = _knowledge_base(webdav, tmp_path)
    assert "first" in read_served(kb, URI)
    webdav.write("prompts/p.md", "no frontmatter here at all, and longer than before\n")
    kb.refresh(force=True)
    assert [p.name for p in kb.prompts] == []
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(kb)
    with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb"):
        assert "edited in nextcloud" in read_served(kb, URI), (
            "the first request after the pass"
        )
    assert not [r for r in caplog.records if "not read again" in r.getMessage()]


def test_a_broken_edit_to_a_file_that_lost_its_name_does_not_block_a_reread(
    webdav, tmp_path, caplog
):
    """PRM-60 vets what the plugin served: a file the layer refused for a name
    another file took serves nothing, so breaking it blocks no re-read."""
    config = Config.model_validate(
        {
            "sources": [
                {
                    "name": "notes",
                    "url": webdav.url,
                    "auth": {"username": USERNAME, "password": SecretStr(PASSWORD)},
                    "cache": "live",
                }
            ],
            "plugins": [
                {
                    "name": "notes",
                    "source": KEY,
                    # Both are notes_p: a/p.md is read first and claims it.
                    "prompts": ["prompts/a/*.md", "prompts/b/*.md"],
                }
            ],
            "libraries": [{"name": "notes", "plugins": ["notes"]}],
        }
    )
    webdav.write("prompts/a/p.md", PROMPT.format(body="the served body"))
    webdav.write("prompts/b/p.md", PROMPT.format(body="the losing body"))
    kb = KnowledgeBase(config, tmp_path / "cache")
    assert "first" in read_served(kb, URI)
    assert [p.template for p in kb.prompts] == ["the served body\n"]
    webdav.write("prompts/b/p.md", "no frontmatter here, and longer than before\n")
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(kb)
    with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb"):
        assert "edited in nextcloud" in read_served(kb, URI), (
            "the first request after the pass"
        )
    assert not [r for r in caplog.records if "not read again" in r.getMessage()]


# -- and what it does not ------------------------------------------------------


def test_a_manifest_is_priced_against_the_server_before_it_is_served(webdav, tmp_path):
    """A size and a hash are claims about bytes. Served without revalidating,
    they describe the copy on disk and the very next read serves something
    else.

    The first request after the pass re-adds the plugin and prices the edit,
    and leaves the build cache holding the one build it made, of the set the
    re-read served: no build of the set before it is kept (N6)."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    manifest = "skill://notes/x/_manifest"

    def size() -> int:
        files = json.loads(read_served(knowledge_base, manifest))["files"]
        return next(f["size"] for f in files if f["path"] == "SKILL.md")

    before = size()
    generation = mcp.generation
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)

    assert size() > before, "the first request after the pass prices the edit"
    assert mcp.generation == generation + 1
    # Reads a kubed-mcp internal: the build cache is public nowhere, so a 0.5.x
    # patch may move it.
    built = list(mcp._plugins._memo.builds)
    assert [key[0] for key in built] == [mcp.generation], built


def test_a_new_upstream_file_needs_a_refresh(webdav, tmp_path):
    """Revalidation prices a file that has a URI. A new one has none yet."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    webdav.skill("y", "a skill added after the folder was indexed")

    assert read_served(knowledge_base, "skill://notes/y/SKILL.md") is None
    assert [s.name for s in knowledge_base.index.visible()] == ["x"]

    assert knowledge_base.refresh() == [KEY]
    assert "a skill added after" in read_served(
        knowledge_base, "skill://notes/y/SKILL.md"
    )


def test_reads_within_the_ttl_do_not_hit_the_server(webdav, tmp_path, monkeypatch):
    """One read of a skill is several reads of its files; one listing is enough,
    and the TTL is the fetch's (SKL-38)."""
    monkeypatch.setattr(live, "TTL_SECONDS", 60.0)
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)
    assert knowledge_base.snapshot.live.wait(5)
    webdav.requests.clear()

    read_served(knowledge_base, URI)
    read_served(knowledge_base, URI)
    assert knowledge_base.snapshot.live.wait(5)

    assert webdav.requests == []


def test_a_snapshot_source_never_revalidates(webdav, tmp_path, monkeypatch):
    """The default dial is disk and nothing else: not one request on a read."""
    knowledge_base = _knowledge_base(webdav, tmp_path, cache="snapshot")
    reached = []

    def boom(*args, **kwargs):
        # Recorded as well as raised: a revalidator swallows what a read
        # raises, so a raise alone would leave this test green either way.
        reached.append(args)
        raise AssertionError("a snapshot source must not touch the network")

    monkeypatch.setattr(live, "remote_etags", boom)
    monkeypatch.setattr(live, "download", boom)
    webdav.requests.clear()

    assert "first" in read_served(knowledge_base, URI)
    assert read_served(knowledge_base, GUIDE) == "library-level guidance\n"
    assert reached == [], "the read path never reached the network"
    assert webdav.requests == []


# -- degrading --------------------------------------------------------------


def test_a_flaky_server_degrades_to_the_cached_copy(webdav, tmp_path):
    """A read is answered from disk whatever the network is doing.

    The copy is on disk and complete; a server that has stopped answering is a
    reason to serve it unrevalidated, never a reason to fail the read.
    """
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "first" in read_served(knowledge_base, URI)

    webdav.stop()

    assert "first" in read_served(knowledge_base, URI)
    assert read_served(knowledge_base, GUIDE) == "library-level guidance\n"


def test_a_failed_revalidation_says_nothing_about_the_credentials(
    webdav, tmp_path, caplog
):
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)
    # The pass in flight, which must not be the one that meets the stopped server.
    assert knowledge_base.snapshot.live.wait(5)
    webdav.stop()

    with caplog.at_level("WARNING"):
        landed(knowledge_base)
        read_served(knowledge_base, URI)

    assert caplog.text, "a revalidation that failed is worth a line in the log"
    assert PASSWORD not in caplog.text
    assert USERNAME not in caplog.text


def test_a_failed_revalidation_names_the_source_once(webdav, tmp_path, caplog):
    """The listing's error already carries the fetch, and the log line adds it:
    `notes://kb: revalidating … failed: notes://kb: …` reads as two fetches."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)
    # The pass in flight, which must not be the one that meets the stopped server.
    assert knowledge_base.snapshot.live.wait(5)
    webdav.stop()

    with caplog.at_level("WARNING"):
        landed(knowledge_base)
        read_served(knowledge_base, URI)

    assert caplog.text.count(f"{KEY}:") == 1
    assert "revalidating the listing failed" in caplog.text


def test_a_server_that_hangs_is_asked_once_and_then_left_alone(
    tmp_path, black_hole, monkeypatch, caplog
):
    """The measured collapse: every read paid httpx's 5s default against a 2s
    TTL, and repeats of the *same* file paid it too.

    Three things stop it. The read never waits for the server at all: the pass
    asks it on a thread of its own. The revalidation client has a timeout, so
    one pass costs a bounded moment; and a failure puts the source in a
    cooldown, so nothing after the first pays anything at all.

    "Nothing" is counted, not timed: a read that never asks the hung server
    cannot wait on it, and a wall-clock bound on the repeats only measures the
    runner (one of them took 122 ms on a loaded 3.11 job, against 50 ms).
    """
    monkeypatch.setattr(live, "REVALIDATE_TIMEOUT", 2.0)
    monkeypatch.setattr(live, "COOLDOWN_SECONDS", 60.0)
    knowledge_base = black_hole(tmp_path)
    asked: list[str] = []
    asking = live.remote_etags

    def counted(fetch, fs):
        asked.append(fetch.key)
        return asking(fetch, fs)

    monkeypatch.setattr(live, "remote_etags", counted)

    with caplog.at_level("WARNING"):
        first = _elapsed(knowledge_base, URI)
        assert not knowledge_base.snapshot.live.wait(0), (
            "the read did not wait for the pass"
        )
        assert knowledge_base.snapshot.live.wait(5)
        for _ in range(5):
            read_served(knowledge_base, URI)
        read_served(knowledge_base, GUIDE)
        assert knowledge_base.snapshot.live.wait(5)

    assert first < 1.0, f"one read must not wait for the server: {first:.2f}s"
    assert asked == [KEY], f"a wedged server must not be asked twice: {asked}"
    assert "first" in read_served(knowledge_base, URI), (
        "the cached copy is still served"
    )
    assert caplog.text.count("revalidating") == 1


async def test_health_says_a_live_source_is_cooling_after_a_failure(
    webdav, tmp_path, monkeypatch
):
    """An operator reading /health has to be able to tell "nothing changed"
    from "we stopped asking"."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)
    # The pass in flight, which must not be the one that meets the wedged server.
    assert knowledge_base.snapshot.live.wait(5)
    monkeypatch.setattr(live, "remote_etags", _wedged)
    landed(knowledge_base)

    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://knowledge_base"
    ) as http:
        body = (await http.get("/health")).json()["components"]["catalogue"]

    assert body["fetches"][KEY]["cooling"] is True


def test_a_source_that_answers_again_stops_cooling(webdav, tmp_path, monkeypatch):
    """The cooldown is a pause, not a verdict: a folder comes back by itself."""
    monkeypatch.setattr(live, "COOLDOWN_SECONDS", 0.05)
    knowledge_base = _knowledge_base(webdav, tmp_path)
    answering = live.remote_etags
    monkeypatch.setattr(live, "remote_etags", _wedged)
    landed(knowledge_base)
    assert knowledge_base.snapshot.stats(KEY)["cooling"] is True

    monkeypatch.setattr(live, "remote_etags", answering)
    time.sleep(0.1)
    landed(knowledge_base)

    assert "cooling" not in knowledge_base.snapshot.stats(KEY)


def test_the_ttl_runs_from_the_answer_and_not_from_the_question(
    webdav, tmp_path, monkeypatch
):
    """Stamped when the pass starts but measured against elapsed time, a
    listing slower than the TTL leaves the fetch due for another the instant it
    comes back -- so a slow server is asked once per kick, not once per TTL."""
    monkeypatch.setattr(live, "TTL_SECONDS", 0.3)
    knowledge_base = _knowledge_base(webdav, tmp_path)
    revalidator = knowledge_base.snapshot.live
    read_served(knowledge_base, URI)
    assert revalidator.wait(5)
    answering = live.remote_etags

    def slow(*args, **kwargs):
        time.sleep(0.4)
        return answering(*args, **kwargs)

    time.sleep(0.35)
    monkeypatch.setattr(live, "remote_etags", slow)
    landed(knowledge_base)

    monkeypatch.setattr(live, "remote_etags", answering)
    webdav.requests.clear()
    revalidator.revalidate(knowledge_base.index.get("notes/x").path)
    assert revalidator.wait(5)

    assert webdav.requests == [], "the TTL must bound a slow server too"


# -- the machinery ------------------------------------------------------------


def test_a_thread_that_will_not_start_fails_no_read(
    webdav, tmp_path, monkeypatch, caplog
):
    """SRC-23: the kick swallows a start failure, logs it and frees the flag."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    revalidator = knowledge_base.snapshot.live
    path = knowledge_base.index.get("notes/x").path
    assert revalidator.wait(5)

    with monkeypatch.context() as patched:

        def refuse(self):
            raise RuntimeError("can't start new thread")

        patched.setattr(live.threading.Thread, "start", refuse)
        with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb"):
            revalidator.revalidate(path)

    lines = [
        r.getMessage() for r in caplog.records if "could not start" in r.getMessage()
    ]
    assert lines == [f"{KEY}: revalidating could not start: can't start new thread"]

    revalidator.revalidate(path)
    assert revalidator._thread is not None, "the flag was released, so a pass started"
    assert revalidator.wait(5)


def test_the_revalidator_follows_the_export_a_refresh_created(webdav, tmp_path):
    """A refresh moves the source to a new directory; live reads must follow it.

    A revalidator that outlived its snapshot would go on writing into the
    export nothing is serving any more, and the edit would never appear.
    """
    knowledge_base = _knowledge_base(webdav, tmp_path)
    retired = knowledge_base.index.get("notes/x").path
    webdav.skill("y", "a second skill, which moves the whole folder's digest")
    assert knowledge_base.refresh() == [KEY]
    current = knowledge_base.index.get("notes/x").path
    assert current != retired

    webdav.skill("x", "edited after the refresh, and longer than it was")
    landed(knowledge_base)

    assert "edited after the refresh" in read_served(knowledge_base, URI), (
        "the first request after the pass"
    )
    assert "first" in (retired / "SKILL.md").read_text(), "the retired export stands"


def test_one_client_serves_every_live_read(webdav, tmp_path, monkeypatch):
    """A client per read is a TCP connection and a TLS handshake per read."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    built = []
    original = live.client

    def counted(fetch, **kwargs):
        built.append(fetch.key)
        return original(fetch, **kwargs)

    monkeypatch.setattr(live, "client", counted)

    read_served(knowledge_base, URI)
    read_served(knowledge_base, URI)
    read_served(knowledge_base, GUIDE)
    assert knowledge_base.snapshot.live.wait(5)

    assert built == [KEY]


async def test_health_reports_what_a_live_source_revalidated(webdav, tmp_path):
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)
    # A pass still listing while the edit lands would download the half-written
    # file twice (size 0, then the final ETag), so settle the pass first.
    assert knowledge_base.snapshot.live.wait(5), "no pass overlaps the edit"
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)
    read_served(knowledge_base, URI)
    assert knowledge_base.snapshot.live.wait(5)

    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://knowledge_base"
    ) as http:
        body = (await http.get("/health")).json()["components"]["catalogue"]

    fetch = body["fetches"][KEY]
    assert fetch["live"] is True
    # Every file of the export, once per pass: the boot publish's and landed's
    # at least (L3). The read's own pass is settled above, so the counts are final.
    files = len(live.recorded_etags(knowledge_base.served_tree(KEY)))
    assert files == 2
    assert fetch["revalidated"] >= 2 * files
    assert fetch["fetched"] == 1


async def test_health_says_nothing_about_the_backend_or_the_credentials(
    webdav, tmp_path
):
    """A backend is config-only, and /health is not where it stops being one."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)

    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(
        transport=transport, base_url="http://knowledge_base"
    ) as http:
        body = (await http.get("/health")).text

    assert PASSWORD not in body
    assert "127.0.0.1" not in body
    assert "SKILL.md" not in body, "the fingerprint is a digest, not a file listing"


def test_a_snapshot_source_reports_no_live_fields(webdav, tmp_path):
    knowledge_base = _knowledge_base(webdav, tmp_path, cache="snapshot")

    assert "live" not in knowledge_base.status["fetches"][KEY]


# -- the background pass -------------------------------------------------------


@pytest.mark.integration
async def test_a_blocked_listing_delays_no_request(webdav, tmp_path, monkeypatch):
    """L1: the server holds every PROPFIND for 2 s, and no request waits for it --
    not the one that starts the revalidation, not another client's, not ``/health``."""
    monkeypatch.setattr(
        live, "REVALIDATE_TIMEOUT", 5.0
    )  # a read on the loop would wait 2 s
    kb = _knowledge_base(webdav, tmp_path)
    serving_of(kb)
    assert kb.snapshot.live.wait(5), "the boot publish's pass is done"
    arrived = webdav.stall("PROPFIND", 2.0)
    with serve_http(kb) as url:
        async with http_client(url) as kicker, http_client(url) as other:
            start = time.monotonic()
            await kicker.list_resources()  # kicks the pass
            kicked = time.monotonic() - start
            assert await asyncio.to_thread(arrived.wait, 5), (
                "the pass never reached the server"
            )
            start = time.monotonic()
            await other.list_resources()
            listed = time.monotonic() - start
            async with httpx.AsyncClient() as http:
                start = time.monotonic()
                assert (
                    await http.get(url.removesuffix("/mcp") + "/health")
                ).status_code == 200
                health = time.monotonic() - start
    assert kicked < 1.0 and listed < 1.0 and health < 1.0, (kicked, listed, health)


def _held_listing(monkeypatch, *, hold_first=True):
    """``live.remote_etags``, counted by fetch key; the first call answers and
    then waits on ``release`` (5 s at most) when ``hold_first``."""
    calls: list[str] = []
    entered = threading.Event()
    release = threading.Event()
    real = live.remote_etags

    def listing(fetch, fs):
        calls.append(fetch.key)
        listed = real(fetch, fs)
        entered.set()
        if hold_first:
            release.wait(5)
        return listed

    monkeypatch.setattr(live, "remote_etags", listing)
    return calls, entered, release


def test_kicks_while_a_pass_runs_start_no_second(webdav, tmp_path, monkeypatch):
    """SKL-38: one revalidation at a time. Kicks that land while a pass runs
    start nothing, and wait for nothing."""
    kb = _knowledge_base(webdav, tmp_path)
    revalidator = kb.snapshot.live
    assert revalidator.wait(5)
    calls, entered, release = _held_listing(monkeypatch)
    path = kb.index.get("notes/x").path / "SKILL.md"

    revalidator.revalidate(path)
    assert entered.wait(5), "the pass listed"
    for _ in range(9):
        start = time.monotonic()
        revalidator.revalidate(path)
        assert time.monotonic() - start < 0.5, "a kick waits for nothing"

    assert calls == [KEY]
    assert [t.name for t in threading.enumerate()].count("kb-revalidate") == 1
    release.set()
    assert revalidator.wait(5)


def test_one_pass_prices_every_due_live_fetch(webdav, tmp_path, monkeypatch):
    """SKL-38: the pass a kick starts covers every live fetch that is due, the
    one kicked and the others, one listing each."""
    webdav.write("other/skills/z/SKILL.md", "---\nname: z\ndescription: Z.\n---\n\nz\n")
    kb = _live_config(
        webdav,
        tmp_path,
        [
            {"name": "notes", "source": KEY},
            {"name": "other", "source": f"{KEY}/other"},
        ],
        [
            {"name": "notes", "plugins": ["notes"]},
            {"name": "other", "plugins": ["other"]},
        ],
    )
    revalidator = kb.snapshot.live
    assert revalidator.wait(5)
    calls, _, _ = _held_listing(monkeypatch, hold_first=False)

    revalidator.revalidate(kb.index.get("notes/x").path / "SKILL.md")
    assert revalidator.wait(5)

    assert sorted(calls) == sorted([KEY, f"{KEY}/other"])


def test_a_retired_revalidator_stops_between_files_and_ignores_kicks(
    webdav, tmp_path, monkeypatch
):
    """A revalidator retired mid-pass finishes the download under way and
    starts no other, and a kick after it starts nothing."""
    kb = _knowledge_base(webdav, tmp_path)
    revalidator = kb.snapshot.live
    export = kb.index.get("notes/x").path
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    webdav.write("docs/guide.md", "guidance, revised and lengthened upstream\n")
    calls, _, _ = _held_listing(monkeypatch, hold_first=False)
    downloads = []
    real = live.download

    def download(fetch, root, rel, fs, to=None):
        downloads.append(rel)
        if len(downloads) == 1:
            revalidator.retire()
        return real(fetch, root, rel, fs, to=to)

    monkeypatch.setattr(live, "download", download)

    landed(kb)

    assert downloads == ["docs/guide.md"]
    assert "first" in (export / "SKILL.md").read_text(), "the second file is left"
    assert revalidator.retired is True
    listed = len(calls)
    thread = revalidator._thread
    revalidator.revalidate(export / "SKILL.md")
    assert revalidator._thread is thread, "a kick after retire() starts no thread"
    assert revalidator.wait(0)
    assert len(calls) == listed, "a retired revalidator starts nothing"


def test_an_edit_during_a_pass_is_seen_by_the_next(webdav, tmp_path, monkeypatch):
    """An edit that lands after a pass listed is not lost: that pass brings it
    nothing, and the next due one does."""
    kb = _knowledge_base(webdav, tmp_path)
    serving_of(kb)
    revalidator = kb.snapshot.live
    assert revalidator.wait(5)
    _, entered, release = _held_listing(monkeypatch)

    revalidator.revalidate(kb.index.get("notes/x").path / "SKILL.md")
    assert entered.wait(5), "the pass listed"
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    release.set()
    assert revalidator.wait(5)
    assert revalidator.stats(KEY)["fetched"] == 0, "that pass listed before the edit"

    landed(kb)
    assert "edited in nextcloud" in read_served(kb, URI)


def test_a_pass_that_raises_releases_the_flag(webdav, tmp_path, monkeypatch):
    """A pass that dies of something nobody expected, a full disk, still lets
    the next one start once its fetch has cooled."""
    monkeypatch.setattr(live, "COOLDOWN_SECONDS", 0.05)
    kb = _knowledge_base(webdav, tmp_path)
    serving_of(kb)
    assert kb.snapshot.live.wait(5)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    calls, _, _ = _held_listing(monkeypatch, hold_first=False)
    real = live.download
    failed = []

    def download(*args, **kwargs):
        if not failed:
            failed.append(args[2])
            raise OSError("No space left on device")
        return real(*args, **kwargs)

    monkeypatch.setattr(live, "download", download)

    landed(kb)
    assert failed == ["skills/x/SKILL.md"]
    listed = len(calls)
    time.sleep(0.1)
    landed(kb)

    assert len(calls) == listed + 1
    assert "edited in nextcloud" in read_served(kb, URI)


def test_a_missing_local_copy_is_downloaded_again(webdav, tmp_path):
    """A local copy that lost a file whose ETag has not moved is put back."""
    kb = _knowledge_base(webdav, tmp_path)
    copy = kb.index.get("notes/x").path / "SKILL.md"
    copy.unlink()

    landed(kb)

    assert "first" in copy.read_text()
    assert kb.snapshot.stats(KEY)["fetched"] == 1


def test_a_file_gone_upstream_keeps_its_local_copy(webdav, tmp_path):
    """SRC-24: a file deleted upstream goes on serving from the local copy until
    a refresh, and a pass downloads and counts nothing for it."""
    kb = _knowledge_base(webdav, tmp_path)
    landed(kb)
    files = len(live.recorded_etags(kb.served_tree(KEY)))
    before = kb.snapshot.stats(KEY)["revalidated"]
    (webdav.root / "docs/guide.md").unlink()
    webdav.requests.clear()

    landed(kb)

    stats = kb.snapshot.stats(KEY)
    assert webdav.method("GET") == [], "nothing is downloaded for it"
    assert "cooling" not in stats, "a file gone upstream is no failure"
    assert stats["revalidated"] - before == files - 1, "and nothing is counted for it"
    assert stats["fetched"] == 0
    assert read_served(kb, GUIDE) == "library-level guidance\n"


def test_a_failed_download_names_its_file_once(webdav, tmp_path, monkeypatch, caplog):
    """SRC-23: a GET that fails names its fetch once, and its file."""
    kb = _knowledge_base(webdav, tmp_path)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")

    def refused(fetch, root, rel, fs, to=None):
        raise SourceError(f"{KEY}: fetch of skills/x/SKILL.md failed: HTTP 500")

    monkeypatch.setattr(live, "download", refused)

    with caplog.at_level(logging.WARNING):
        landed(kb)

    lines = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert lines == [f"{KEY}: revalidating skills/x/SKILL.md failed: HTTP 500"]


def test_a_full_disk_names_no_cache_path(webdav, tmp_path, monkeypatch, caplog):
    """SRC-23: an ``OSError`` from a download, a full disk, is said by its words;
    its filename, a temporary file under the cache, is not in the log."""
    kb = _knowledge_base(webdav, tmp_path)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    staged = str(tmp_path / "cache" / "src" / "notes-kb" / ".work" / "kb-tmp")

    def full(fetch, root, rel, fs, to=None):
        raise OSError(28, "No space left on device", staged)

    monkeypatch.setattr(live, "download", full)

    with caplog.at_level(logging.WARNING):
        landed(kb)

    (line,) = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert "skills/x/SKILL.md" in line
    assert "No space left on device" in line
    assert str(tmp_path) not in line, line


# -- re-reading on view (D9) ----------------------------------------------------


@pytest.fixture
def clock(monkeypatch):
    """The revalidator's clock, moved on by hand: past the 2 s trust without
    sleeping through it. Only ``sources/live.py`` reads it."""
    offset = [0.0]
    monkeypatch.setattr(
        live, "time", SimpleNamespace(monotonic=lambda: time.monotonic() + offset[0])
    )
    monkeypatch.setattr(live, "TTL_SECONDS", 2.0)

    def advance(seconds: float) -> None:
        offset[0] += seconds

    return advance


def _live_config(webdav, tmp_path, plugins, libraries):
    """A knowledge base over the live source ``notes`` with these plugins."""
    config = Config.model_validate(
        {
            "sources": [
                {
                    "name": "notes",
                    "url": webdav.url,
                    "auth": {"username": USERNAME, "password": SecretStr(PASSWORD)},
                    "cache": "live",
                }
            ],
            "plugins": plugins,
            "libraries": libraries,
        }
    )
    return KnowledgeBase(config, tmp_path / "cache")


def _two_libraries(webdav, tmp_path):
    """``notes`` as ``_knowledge_base`` has it, and ``other``, a plugin in a
    folder of the same live source, in a library of its own."""
    webdav.write("other/skills/z/SKILL.md", "---\nname: z\ndescription: Z.\n---\n\nz\n")
    return _live_config(
        webdav,
        tmp_path,
        [
            {"name": "notes", "source": KEY},
            {"name": "other", "source": f"{KEY}//other"},
        ],
        [
            {"name": "notes", "plugins": ["notes"]},
            {"name": "other", "plugins": ["other"]},
        ],
    )


def _skill_view(knowledge_base) -> tuple[str, dict, dict]:
    """One client, three requests: ``URI``, its ``_manifest`` and ``skills/get``."""

    async def read(client):
        text = (await client.read_resource(URI))[0].text
        manifest = json.loads(
            (await client.read_resource(f"{SKILL}/_manifest"))[0].text
        )
        entry = await ext_request(client, "skills/get", uri=URI)
        return text, manifest, entry

    return run_client(knowledge_base, read)


def test_a_live_edit_reads_after_trust(webdav, tmp_path, clock):
    """D9: within the 2 s trust an edit is not looked for; past it, the first
    request after the pass re-adds the plugin and serves the edit, and the
    reads after it serve it too, its ``_manifest`` and its entry agreeing (N6)."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "first" in read_served(knowledge_base, URI)
    # The boot publish's pass, which must not be the one that sees the edit.
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write("skills/x/SKILL.md", EDITED)
    assert "first" in read_served(knowledge_base, URI), "trusted for 2 s"

    clock(2.5)
    landed(knowledge_base)
    assert "edited in nextcloud" in read_served(knowledge_base, URI), (
        "the first request after the pass"
    )
    text, manifest, entry = _skill_view(knowledge_base)

    assert "edited in nextcloud" in text
    size = len(EDITED.encode())
    digest = hashlib.sha256(EDITED.encode()).hexdigest()
    listed = next(f for f in manifest["files"] if f["path"] == "SKILL.md")
    assert listed["size"] == size
    assert digest in listed["hash"]
    assert entry["skill"]["frontmatter"]["description"] == "Edited upstream."
    resource = next(r for r in entry["skill"]["resources"] if r["uri"] == URI)
    assert resource["digest"] == f"sha256:{digest}"
    assert resource["size"] == size
    assert knowledge_base.generation == 0, "the read did it, not a refresh"


def test_a_reread_keeps_every_other_plugin(webdav, tmp_path):
    """Only the plugin whose file moved is read again; the rest are kept as served."""
    knowledge_base = _two_libraries(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    before = {p.namespace: p for p in mcp.plugins}
    generation = mcp.generation
    assert set(before) == {"notes", "other"}

    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)
    assert "edited in nextcloud" in read_served(knowledge_base, URI)

    after = {p.namespace: p for p in mcp.plugins}
    assert after["other"] is before["other"]
    assert after["notes"] is not before["notes"]
    assert mcp.generation == generation + 1


def test_no_reread_while_a_refresh_publishes(webdav, tmp_path):
    """The serving lock is taken without blocking: a publish holding it is
    about to serve a new set anyway, so the request reads what is served."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    serving = serving_of(knowledge_base)
    mcp = serving._mcp
    generation = mcp.generation
    webdav.skill("x", "edited in nextcloud, and rather longer than before")

    with serving._lock:
        assert "first" in read_served(knowledge_base, URI)
        assert "first" in read_served(knowledge_base, URI)
        assert mcp.generation == generation

    landed(knowledge_base)
    assert "edited in nextcloud" in read_served(knowledge_base, URI)
    assert mcp.generation == generation + 1


async def test_an_out_of_scope_live_plugin_is_not_reread(webdav, tmp_path):
    """D10: a pass lists the whole fetch, but a request re-reads only the
    plugins its scope admits; every other one is kept as served."""
    knowledge_base = _two_libraries(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    before = {p.namespace: p for p in mcp.plugins}
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    webdav.write(
        "other/skills/z/SKILL.md",
        "---\nname: z\ndescription: Z.\n---\n\nz, edited upstream and longer\n",
    )
    landed(knowledge_base)

    with serve_http(knowledge_base) as url:
        async with http_client(url + "?library=other") as client:
            text = (await client.read_resource(OTHER))[0].text
            assert "z, edited upstream" in text

    after = {p.namespace: p for p in mcp.plugins}
    assert after["notes"] is before["notes"], "out of scope: not re-read"
    assert after["other"] is not before["other"]


def test_a_live_agent_edit_reads_after_trust(webdav, tmp_path, clock, caplog):
    """N6 for an agent: the first request after the pass serves the edit, and so
    does the one after it, on ``agents/get`` and ``agents/list`` both; an edit that no longer
    parses keeps the plugin's last good build, said once (AGT-16), and the next good
    one is served."""
    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    webdav.write(
        "agents/helper.md", AGENT.format(description="Helps.", body="Help first.")
    )
    knowledge_base = _knowledge_base(webdav, tmp_path)
    name = "notes_helper"

    async def served(client):
        return await ext_request(client, "agents/get", name=name)

    assert run_client(knowledge_base, served)["instructions"] == "Help first."
    # The boot publish's pass, which must not be the one that sees the edit.
    assert knowledge_base.snapshot.live.wait(5)

    def edit(text: str):
        webdav.write("agents/helper.md", text)
        clock(2.5)
        landed(knowledge_base)

        async def go(client):
            try:
                first = await ext_request(client, "agents/get", name=name)
            except MCPError:
                first = None
            try:
                got = await ext_request(client, "agents/get", name=name)
            except MCPError:
                got = None
            listed = (await ext_request(client, "agents/list"))["agents"]
            return first, got, {card["name"]: card for card in listed}

        return run_client(knowledge_base, go)

    first, got, listed = edit(
        AGENT.format(description="Helps, edited upstream.", body="Help, edited.")
    )
    assert first["instructions"] == "Help, edited.", "the first request after the pass"
    assert got["instructions"] == "Help, edited."
    for key in ("io.kubed/agent", "io.kubed.mcp-kb/agent"):
        assert got["_meta"][key]["frontmatter"]["description"] == (
            "Helps, edited upstream."
        ), key
    assert listed[name]["description"] == "Helps, edited upstream."

    first, got, listed = edit(  # an unquoted `[a] [b]` is no YAML at all
        "---\nname: helper\ndescription: [a] [b]\n---\n\nHalfway through a save.\n"
    )
    assert first["instructions"] == "Help, edited."
    assert got["instructions"] == "Help, edited.", "AGT-16: the last good build"
    assert listed[name]["description"] == "Helps, edited upstream."
    assert "was not read again" in caplog.text and "agents/helper.md" in caplog.text

    first, got, listed = edit(
        AGENT.format(description="Helps again.", body="Help, saved properly.")
    )
    assert first["instructions"] == "Help, saved properly.", (
        "the first request after the pass"
    )
    assert got["instructions"] == "Help, saved properly."
    assert listed[name]["description"] == "Helps again."


RULE = "---\ntrigger: always_on\ndescription: {d}\n---\n# R\n\nBody.\n"
RULE_URI = "rule://notes/house.md"


def test_a_live_rule_edit_reads_after_the_pass(webdav, tmp_path, clock):
    """SKL-65: an edited rule file is served from the first request after the
    background revalidation that finds it."""
    webdav.write("rules/house.md", RULE.format(d="House."))
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert "House." in run_client(knowledge_base, _rule_text)
    # The first read's pass, which must not be the one that sees the edit.
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write("rules/house.md", RULE.format(d="House, edited upstream."))
    clock(2.5)
    landed(knowledge_base)

    assert "House, edited upstream." in run_client(knowledge_base, _rule_text), (
        "the first request after the pass"
    )
    assert knowledge_base.generation == 0, "no refresh did it"


async def _rule_text(client) -> str:
    return (await client.read_resource(RULE_URI))[0].text


def test_an_unedited_plugin_with_prompts_and_rules_is_not_reread(webdav, tmp_path):
    """A live plugin's watch stamps its prompt and rule files in one order, at the
    publish and at every request's look, so a plugin nothing moved in is kept."""
    webdav.write("prompts/p.md", PROMPT.format(body="Say hello."))
    webdav.write("rules/house.md", RULE.format(d="House."))
    knowledge_base = _knowledge_base(webdav, tmp_path)
    serving = serving_of(knowledge_base)
    (watch,) = serving._published.live.values()
    assert [p.name for p in watch.commands] == ["p.md"]
    assert [p.name for p in watch.rules] == ["house.md"]
    mcp = serving._mcp
    landed(knowledge_base)
    before = {p.namespace: p for p in mcp.plugins}
    generation = mcp.generation

    assert "first" in read_served(knowledge_base, URI)
    assert "House." in run_client(knowledge_base, _rule_text)

    after = {p.namespace: p for p in mcp.plugins}
    assert after["notes"] is before["notes"], "nothing moved: not re-read"
    assert mcp.generation == generation


def test_a_live_agent_saved_with_an_unusable_name_keeps_its_name(
    webdav, tmp_path, clock, caplog
):
    """AGT-16: an edit to a name the plugin layer refuses keeps the plugin's last
    good build, the agent under its name and with its body, said once and with
    no cache path in it."""
    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    webdav.write(
        "agents/helper.md", AGENT.format(description="Helps.", body="Help first.")
    )
    knowledge_base = _knowledge_base(webdav, tmp_path)

    async def names(client):
        listed = (await ext_request(client, "agents/list"))["agents"]
        return {card["name"] for card in listed}

    assert run_client(knowledge_base, names) == {"notes_helper"}
    # The boot publish's pass, which must not be the one that sees the edit.
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write(
        "agents/helper.md",
        '---\nname: "a b"\ndescription: Helps, renamed.\n---\n\nRenamed.\n',
    )
    clock(2.5)
    landed(knowledge_base)

    async def go(client):
        first = await names(client)
        then = await names(client)
        got = await ext_request(client, "agents/get", name="notes_helper")
        return first, then, got

    first, then, got = run_client(knowledge_base, go)
    assert first == {"notes_helper"}, "the first request after the pass"
    assert then == {"notes_helper"}, "AGT-16: the agent keeps its name"
    assert got["instructions"] == "Help first."
    assert got["_meta"]["io.kubed.mcp-kb/agent"]["frontmatter"]["name"] == "helper"
    kbs = [r.getMessage() for r in caplog.records if r.name.startswith("kubed.mcp_kb")]
    warned = [message for message in kbs if "agents/helper.md" in message]
    assert len(warned) == 1, warned
    assert "was not read again" in warned[0]
    assert "is not a usable name" in warned[0]
    assert not [message for message in kbs if str(tmp_path) in message]


def test_a_live_edit_taking_a_twins_name_serves_the_first_in_path_order(
    webdav, tmp_path, clock
):
    """AGT-16's carve-out: an edit that gives an agent the name another file of
    its plugin serves still reads, so no build is kept. From the first request
    after the pass, the first file in path order is served under that name and the other is
    skipped (AGT-6), as a refresh of the same tree serves them."""
    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    webdav.write(
        "agents/alpha.md", "---\nname: alpha\ndescription: A.\n---\n\nAlpha's.\n"
    )
    webdav.write(
        "agents/helper.md", AGENT.format(description="Helps.", body="Helper's.")
    )
    knowledge_base = _knowledge_base(webdav, tmp_path)

    async def names(client):
        listed = (await ext_request(client, "agents/list"))["agents"]
        return {card["name"] for card in listed}

    assert run_client(knowledge_base, names) == {"notes_alpha", "notes_helper"}
    # The boot publish's pass, which must not be the one that sees the edit.
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write(
        "agents/alpha.md",
        "---\nname: helper\ndescription: A, renamed.\n---\n\nAlpha's, renamed.\n",
    )
    clock(2.5)
    landed(knowledge_base)

    async def go(client):
        first = await names(client)
        then = await names(client)
        got = await ext_request(client, "agents/get", name="notes_helper")
        return first, then, got

    first, then, got = run_client(knowledge_base, go)
    assert first == {"notes_helper"}, "the first request after the pass"
    assert then == {"notes_helper"}, "AGT-6: one name, the first file in path order"
    assert got["instructions"] == "Alpha's, renamed."
    assert knowledge_base.generation == 0, "no refresh did it"


def test_a_live_watch_stamps_the_agents_the_manifest_lists(webdav, tmp_path, clock):
    """I2: the watch stamps the agent files kb harvested, which a ``plugin.json``
    listing ``agents`` decides, not the config's globs: an edit to the listed
    ``roles/r.md`` re-reads, one to the unlisted ``agents/old.md`` does not."""
    webdav.write(
        ".claude-plugin/plugin.json",
        json.dumps({"name": "notes", "agents": ["./roles/r.md"]}),
    )
    webdav.write("roles/r.md", AGENT.format(description="Roles.", body="Role first."))
    webdav.write(
        "agents/old.md",
        "---\nname: old\ndescription: Old.\n---\n\nNot listed.\n",
    )
    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    name = "notes_helper"

    async def twice(client):
        first = await ext_request(client, "agents/get", name=name)
        got = await ext_request(client, "agents/get", name=name)
        return first, got

    assert run_client(knowledge_base, twice)[1]["instructions"] == "Role first."
    generation = mcp.generation
    # The boot publish's pass, which must not be the one that sees the edit.
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write(
        "agents/old.md",
        "---\nname: old\ndescription: Old, edited.\n---\n\nNot listed, and longer.\n",
    )
    clock(2.5)
    landed(knowledge_base)
    run_client(knowledge_base, twice)
    assert mcp.generation == generation, "an unlisted file is not watched"

    webdav.write(
        "roles/r.md", AGENT.format(description="Roles, edited.", body="Role, edited.")
    )
    clock(2.5)
    landed(knowledge_base)
    first, got = run_client(knowledge_base, twice)
    assert first["instructions"] == "Role, edited.", "the first request after the pass"
    assert got["instructions"] == "Role, edited."
    assert mcp.generation == generation + 1


def test_no_reread_while_a_refresh_builds(webdav, tmp_path, monkeypatch):
    """A refresh points the fetch at its new export before it builds and
    publishes. A re-read in that window would add the plugin from the new tree
    while the generation served is still the old tree's, so it waits for the
    publish, which serves the edit and still no hidden file."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    seen = {}
    build = knowledge_base._build

    def building(*args, **kwargs):
        generation = mcp.generation
        read_served(knowledge_base, URI)
        seen["hidden"] = read_served(knowledge_base, f"{SKILL}/.secret.md")
        read_served(knowledge_base, URI)
        seen["moved"] = mcp.generation - generation
        return build(*args, **kwargs)

    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    webdav.write("skills/x/.secret.md", "SECRET=1\n")
    webdav.skill("y", "a second skill, which moves the whole folder's digest")
    monkeypatch.setattr(knowledge_base, "_build", building)

    assert knowledge_base.refresh() == [KEY]

    assert seen == {"hidden": None, "moved": 0}
    assert read_served(knowledge_base, f"{SKILL}/.secret.md") is None
    assert "rather longer than before" in read_served(knowledge_base, URI)


def test_a_refresh_retires_the_revalidator_it_swaps_out(webdav, tmp_path):
    kb = _knowledge_base(webdav, tmp_path)
    serving_of(kb)
    was = kb.snapshot.live
    webdav.skill("y", "a second skill, which moves the whole folder's digest")
    assert kb.refresh() == [KEY]
    assert was.retired
    assert kb.snapshot.live is not was and not kb.snapshot.live.retired


def test_a_live_reread_does_not_retire_the_revalidator(webdav, tmp_path):
    kb = _knowledge_base(webdav, tmp_path)
    serving_of(kb)
    live = kb.snapshot.live
    webdav.skill("x", "edited live, and rather longer than it was before")
    landed(kb)
    assert "edited live" in read_served(kb, URI)
    assert kb.snapshot.live is live
    assert not live.retired


def test_a_refresh_keeps_a_revalidator_the_swapped_in_snapshot_shares(
    webdav, tmp_path, monkeypatch
):
    kb = _knowledge_base(webdav, tmp_path)
    serving_of(kb)
    served = kb.snapshot
    monkeypatch.setattr(kb, "_publish", lambda built: served)
    webdav.skill("y", "a second skill, which moves the whole folder's digest")
    assert kb.refresh() == [KEY]
    assert kb.snapshot is served and not served.live.retired


def test_a_publisher_that_raises_leaves_the_records_as_they_were(
    webdav, tmp_path, monkeypatch
):
    """I3: a refresh whose publish raises keeps the fetches, plugins, libraries
    and harvests it had, so live re-reads go on against the tree being served,
    and the next refresh publishes the new content."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    snapshot = knowledge_base.snapshot
    before = (
        knowledge_base._fetches,
        knowledge_base._plugins,
        knowledge_base._libraries,
        knowledge_base._harvests,
    )
    publish = knowledge_base._publish
    raised = []
    discarded = []

    def flaky(published):
        if not raised:
            raised.append(published.generation)
            discarded.append(published.live)
            raise RuntimeError("the plugin layer fell over")
        return publish(published)

    monkeypatch.setattr(knowledge_base, "_publish", flaky)
    webdav.skill("x", "edited for the refresh that fails to publish")
    with pytest.raises(RuntimeError, match="fell over"):
        knowledge_base.refresh(force=True)
    assert raised
    assert knowledge_base.snapshot is snapshot
    # The discarded build's revalidator is retired; the served one is not.
    assert discarded[0] is not None and discarded[0] is not snapshot.live
    assert discarded[0].retired
    assert knowledge_base.snapshot.live is snapshot.live
    assert not snapshot.live.retired
    assert (
        knowledge_base._fetches,
        knowledge_base._plugins,
        knowledge_base._libraries,
        knowledge_base._harvests,
    ) == before

    # Live re-reads resume against the tree being served (N6).
    webdav.skill("x", "edited live after the failed refresh, and longer again")
    landed(knowledge_base)
    assert "edited live after the failed refresh" in read_served(knowledge_base, URI)

    webdav.skill("x", "edited for the refresh that publishes, much longer than that")
    generation = mcp.generation
    assert knowledge_base.refresh(force=True) == [KEY]
    assert knowledge_base.snapshot.generation == snapshot.generation + 1
    assert mcp.generation > generation
    assert "edited for the refresh that publishes" in read_served(knowledge_base, URI)

    webdav.skill("x", "and live again after it, the longest edit of all of them")
    landed(knowledge_base)
    assert "and live again after it" in read_served(knowledge_base, URI)


def test_a_reread_that_reads_a_new_export_is_abandoned(webdav, tmp_path, monkeypatch):
    """The root a moved plugin is added from is checked after it is read, not
    only before: a refresh that points the fetch at a new export in between
    leaves the re-read unserved, for the refresh to publish."""
    import dataclasses
    import shutil

    from kubed.mcp_kb.sources import ServedTrees

    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    generation = mcp.generation
    snapshot = knowledge_base.snapshot
    old = knowledge_base.served_tree(KEY)
    new = tmp_path / "next-export"
    shutil.copytree(old, new)
    (new / "skills/x/.secret.md").write_text("SECRET=1\n")
    real = ServedTrees.materialise
    switched = []

    def materialise(self, address):
        if not switched:
            # A refresh's assignment, landing as the moved plugin is read.
            record = knowledge_base._fetches[KEY]
            knowledge_base._fetches = {
                **knowledge_base._fetches,
                KEY: dataclasses.replace(record, root=str(new)),
            }
            switched.append(address)
        return real(self, address)

    monkeypatch.setattr(ServedTrees, "materialise", materialise)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)

    read_served(knowledge_base, URI)
    assert switched, "the moved plugin was read"
    assert read_served(knowledge_base, f"{SKILL}/.secret.md") is None
    assert "first" in read_served(knowledge_base, URI)
    assert mcp.generation == generation
    assert knowledge_base.snapshot is snapshot


async def test_a_reread_in_a_refreshs_window_names_no_cache_path(
    webdav, tmp_path, monkeypatch, caplog
):
    """HTTP-11: a re-read that reads its plugin from one export while a refresh
    points the fetch at the next has the layer's reasons quoting the export it
    read, not the one ``served_tree`` now answers. Both are cleaned, so neither
    ``/health`` nor the log names a cache path."""
    import dataclasses
    import shutil

    from kubed.mcp_kb.mcp import skills
    from kubed.mcp_kb.sources import ServedTrees

    webdav.write("prompts/bad.md", PROMPT.format(body="a prompt kb cannot read"))
    real_parse = skills.parse_prompt

    def parse_prompt(text, path, **kwargs):
        # A malformed file's reason, quoting the file at the root it was read at.
        if path.name == "bad.md":
            raise ValueError(f"{path} cannot be read")
        return real_parse(text, path, **kwargs)

    monkeypatch.setattr(skills, "parse_prompt", parse_prompt)
    knowledge_base = _knowledge_base(webdav, tmp_path)
    read_served(knowledge_base, URI)
    new = tmp_path / "next-export"
    shutil.copytree(knowledge_base.served_tree(KEY), new)
    real = ServedTrees.materialise
    switched = []

    def materialise(self, address):
        root = real(self, address)
        if not switched:
            # A refresh's assignment, landing just after the plugin was read.
            record = knowledge_base._fetches[KEY]
            knowledge_base._fetches = {
                **knowledge_base._fetches,
                KEY: dataclasses.replace(record, root=str(new)),
            }
            switched.append(address)
        return root

    monkeypatch.setattr(ServedTrees, "materialise", materialise)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)
    with caplog.at_level(logging.WARNING):
        read_served(knowledge_base, URI)
        read_served(knowledge_base, URI)

    assert switched, "the moved plugin was read"
    transport = httpx.ASGITransport(app=server_of(knowledge_base).http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://kb") as http:
        body = (await http.get("/health")).text
    (row,) = json.loads(body)["components"]["catalogue"]["plugins"]["notes"]["skipped"]
    assert row["path"] == "prompts/bad.md"
    assert "cannot be read" in row["reason"]
    assert str(tmp_path) not in body
    kbs = [r.getMessage() for r in caplog.records if r.name.startswith("kubed.mcp_kb")]
    assert any("bad.md" in message for message in kbs), "the re-read said it"
    assert not [message for message in kbs if str(tmp_path) in message], kbs


def test_no_reread_between_a_publish_and_its_swap(webdav, tmp_path, monkeypatch):
    """A set served but not yet swapped in: the request reads what is served
    and leaves the swap to land."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    seen = {}
    publish = knowledge_base._publish

    def published(snapshot):
        narrowed = publish(snapshot)
        webdav.skill("x", "edited again while the swap is pending, and longer")
        generation = mcp.generation
        read_served(knowledge_base, URI)
        read_served(knowledge_base, URI)
        seen["moved"] = mcp.generation - generation
        return narrowed

    webdav.skill("y", "a second skill, which moves the whole folder's digest")
    monkeypatch.setattr(knowledge_base, "_publish", published)
    assert knowledge_base.refresh() == [KEY]

    assert seen == {"moved": 0}
    landed(knowledge_base)
    assert "edited again" in read_served(knowledge_base, URI), (
        "the first request after the pass"
    )


def test_a_reread_that_cannot_serve_says_so_once(webdav, tmp_path, monkeypatch, caplog):
    """A re-read whose set will not serve leaves what is served, logs once
    with no cache path, and is not tried again until a file moves again."""
    knowledge_base = _knowledge_base(webdav, tmp_path)
    mcp = serving_of(knowledge_base)._mcp
    generation = mcp.generation
    tree = knowledge_base.served_tree(KEY)
    calls = []

    def refused(staging):
        calls.append(staging)
        raise RuntimeError(f"the set at {tree.resolve()} and {tree} is not served")

    monkeypatch.setattr(mcp, "serve", refused)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)

    with caplog.at_level("WARNING"):
        for _ in range(4):
            assert "first" in read_served(knowledge_base, URI)

    assert len(calls) == 1, "no retry until a file moves again"
    assert mcp.generation == generation
    failures = [r for r in caplog.records if "re-reading" in r.getMessage()]
    assert len(failures) == 1
    assert str(tmp_path) not in caplog.text
    assert KEY in failures[0].getMessage()


def test_a_plugin_refused_at_publish_is_not_reread(webdav, tmp_path, monkeypatch):
    """A plugin kubed-mcp refused is not served, so a re-read neither
    re-reads nor adds it, whatever the scope: its conflict carries over."""
    from kubed.mcp.plugins import PluginError, PluginSet

    real = PluginSet.add
    asked = []

    def add(self, address, *, namespace=None, manifest=None):
        asked.append(namespace)
        if namespace == "other":
            raise PluginError("other is refused here")
        return real(self, address, namespace=namespace, manifest=manifest)

    monkeypatch.setattr(PluginSet, "add", add)
    knowledge_base = _two_libraries(webdav, tmp_path)
    serving_of(knowledge_base)
    conflicts = knowledge_base.status["libraries"]["other"]["conflicts"]
    assert conflicts == {"other": "conflict: other is refused here"}
    assert asked == ["notes", "other"]

    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)
    assert "edited in nextcloud" in read_served(knowledge_base, URI)

    assert asked == ["notes", "other", "notes"]
    assert knowledge_base.status["libraries"]["other"]["conflicts"] == conflicts


def test_a_kept_plugins_agents_are_not_read_again(webdav, tmp_path, monkeypatch):
    """A re-read reads the moved plugin; a kept one's agents are what its last
    add read, not whatever its folder holds now."""
    from kubed.mcp_kb.mcp import skills as serving_module

    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    webdav.write("other/.claude-plugin/plugin.json", json.dumps({"name": "other"}))
    webdav.write("other/agents/z.md", AGENT.format(description="Z.", body="Zed."))
    knowledge_base = _two_libraries(webdav, tmp_path)
    serving_of(knowledge_base)
    read = []
    original = serving_module._frontmatter

    def counted(root, path):
        read.append(path)
        return original(root, path)

    monkeypatch.setattr(serving_module, "_frontmatter", counted)
    webdav.skill("x", "edited in nextcloud, and rather longer than before")
    landed(knowledge_base)
    assert "edited in nextcloud" in read_served(knowledge_base, URI)

    assert "agents/z.md" not in read

    async def get(client):
        return await ext_request(client, "agents/get", name="other_helper")

    got = run_client(knowledge_base, get)
    assert got["instructions"] == "Zed."
    assert got["_meta"]["io.kubed.mcp-kb/agent"]["frontmatter"]["description"] == "Z."


def test_a_kept_local_plugins_agents_are_not_read_again(webdav, tmp_path, caplog):
    """A re-read keeps every plugin that is not live as its last add read it,
    agents included: a ``file://`` agent edited in place serves what the layer
    read, kb's ``frontmatter`` agreeing with the layer's, and one saved halfway
    through stays listed, with no ``agent_meta`` failure (AGT-16)."""
    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    local = tmp_path / "kit"
    (local / ".claude-plugin").mkdir(parents=True)
    (local / ".claude-plugin/plugin.json").write_text(json.dumps({"name": "kit"}))
    (local / "agents").mkdir()
    agent = local / "agents/aide.md"
    agent.write_text("---\nname: aide\ndescription: Aids.\n---\n\nKit's.\n")
    knowledge_base = _live_config(
        webdav,
        tmp_path,
        [
            {"name": "notes", "source": KEY},
            {"name": "kit", "source": f"file://{local}"},
        ],
        [
            {"name": "notes", "plugins": ["notes"]},
            {"name": "kit", "plugins": ["kit"]},
        ],
    )
    name = "kit_aide"

    async def go(client):
        got = await ext_request(client, "agents/get", name=name)
        listed = (await ext_request(client, "agents/list"))["agents"]
        return got, {card["name"]: card for card in listed}

    assert run_client(knowledge_base, go)[0]["instructions"] == "Kit's."

    def reread(text: str, edit: str):
        agent.write_text(text)
        webdav.skill("x", edit)
        landed(knowledge_base)
        assert edit in read_served(knowledge_base, URI), "the live plugin re-read"
        return run_client(knowledge_base, go)

    with caplog.at_level("WARNING"):
        got, listed = reread(
            "---\nname: aide\ndescription: Aids, edited in place.\n---\n\nKit's, longer.\n",
            "edited in nextcloud, and rather longer than before",
        )
        layer = got["_meta"]["io.kubed/agent"]["frontmatter"]
        assert got["_meta"]["io.kubed.mcp-kb/agent"]["frontmatter"] == layer
        assert layer["description"] == "Aids."
        assert listed[name]["description"] == "Aids."

        got, listed = reread(
            "---\nname: aide\n---\n\nSaved halfway through.\n",
            "edited in nextcloud a second time, and longer again than that",
        )
    assert name in listed, "AGT-16: a kept plugin's agent stays served"
    assert got["_meta"]["io.kubed.mcp-kb/agent"]["frontmatter"]["description"] == (
        "Aids."
    )
    assert "agent_meta failed" not in caplog.text


def test_a_live_rename_renames_a_later_clashing_agent(webdav, tmp_path):
    """N6: a live edit of an agent's frontmatter ``name`` is served under the
    new name from the first request after the pass, without a refresh, and a later plugin's
    agent it now clashes with is renamed ``<name>@<plugin>`` (PLUG-64)."""
    webdav.write(".claude-plugin/plugin.json", json.dumps({"name": "notes"}))
    webdav.write("agents/helper.md", AGENT.format(description="Helps.", body="Mine."))
    webdav.write("kit/.claude-plugin/plugin.json", json.dumps({"name": "kit"}))
    webdav.write(
        "kit/agents/aide.md",
        "---\nname: aide\ndescription: Aids.\n---\n\nKit's.\n",
    )
    knowledge_base = _live_config(
        webdav,
        tmp_path,
        [
            {"name": "notes", "source": KEY},
            {"name": "kit", "source": f"{KEY}//kit"},
        ],
        [{"name": "notes", "plugins": ["notes", "kit"]}],
    )

    async def names(client):
        return {
            card["name"]
            for card in (await ext_request(client, "agents/list"))["agents"]
        }

    assert run_client(knowledge_base, names) == {"notes_helper", "notes_aide"}

    webdav.write(
        "agents/helper.md",
        "---\nname: aide\ndescription: Helps, renamed.\n---\n\nMine, renamed.\n",
    )
    landed(knowledge_base)

    async def go(client):
        first = await names(client)
        then = await names(client)
        mine = await ext_request(client, "agents/get", name="notes_aide")
        kits = await ext_request(client, "agents/get", name="notes_aide@kit")
        return first, then, mine, kits

    first, then, mine, kits = run_client(knowledge_base, go)
    assert first == {"notes_aide", "notes_aide@kit"}, "the first request after the pass"
    assert then == {"notes_aide", "notes_aide@kit"}
    assert mine["instructions"] == "Mine, renamed."
    assert kits["instructions"] == "Kit's."
    assert knowledge_base.generation == 0, "no refresh did it"


async def test_a_live_edit_of_a_renamed_prompt_is_served_and_vetted(
    webdav, tmp_path, caplog
):
    """PRM-59, PRM-60: an edit serves from the request that notices it, and one that
    no longer reads keeps the last good build."""
    webdav.write("prompts/p.md", PROMPT.format(body="notes' own"))
    webdav.write("kit/prompts/p.md", PROMPT.format(body="the first body"))
    kb = _live_config(
        webdav,
        tmp_path,
        [{"name": "notes", "source": KEY}, {"name": "kit", "source": f"{KEY}//kit"}],
        [{"name": "notes", "plugins": ["notes", "kit"]}],
    )

    async with Client(server_of(kb)) as client:

        async def rendered(**arguments):
            got = await client.get_prompt("notes_p@kit", arguments)
            return got.messages[0].content.text

        assert "the first body" in await rendered()
        webdav.write("kit/prompts/p.md", ARGUED.format(body="the second for {{ who }}"))
        landed(kb)
        assert "the second for you" in await rendered(who="you")
        webdav.write(
            "kit/prompts/p.md", "no frontmatter here, and longer than before\n"
        )
        landed(kb)
        with caplog.at_level(logging.WARNING, logger="kubed.mcp_kb"):
            assert "the second for you" in await rendered(who="you")
    assert [r for r in caplog.records if "not read again" in r.getMessage()]
    assert kb.status["libraries"]["notes"]["prompts"] == 2
    assert kb.generation == 0


# -- helpers -------------------------------------------------------------------


def landed(kb) -> None:
    """A revalidation that started after this call has run to its end.

    Waiting on the pass in flight alone is not enough: it may have listed
    before the test's edit, and then brings nothing down. So: wait for it,
    kick one, and wait for that one too (D12). The kick must start a pass. One
    that does not means the pass in flight ended after the clock moved, so it
    stamped the fetch fresh; or it failed and cooled the fetch; or the
    revalidator is retired. Fail there, loudly, rather than return having
    waited on a pass that never saw the edit."""
    revalidator = kb.snapshot.live
    assert revalidator.wait(5)
    before = revalidator._thread
    revalidator.revalidate(kb.index.get("notes/x").path.parent)
    assert revalidator._thread is not before, (
        "no pass started: the pass in flight ended after the clock moved, failed "
        "and cooled the fetch, or the revalidator is retired; wait for it "
        "(knowledge_base.snapshot.live.wait(5)) before the edit or the failure"
    )
    assert revalidator.wait(5)


def _wedged(*args, **kwargs):
    """A revalidation against a server that never answers."""
    raise TimeoutError("timed out")


def _elapsed(knowledge_base, uri: str) -> float:
    start = time.monotonic()
    read_served(knowledge_base, uri)
    return time.monotonic() - start


@pytest.fixture
def black_hole(webdav, monkeypatch):
    """A knowledge base whose revalidations go to a socket that accepts and never answers.

    Not "refused", which is instant and is what the flaky-server test already
    covers. This is the Nextcloud failure mode that costs a timeout. The folder
    is indexed against the real server, so the copy on disk is whole and only
    the revalidation is wedged -- which is exactly the shape of the failure:
    every byte is already on disk and the server is what has gone quiet.
    """

    def build(tmp_path):
        knowledge_base = _knowledge_base(webdav, tmp_path)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        accepted: list[socket.socket] = []

        def accept():
            while True:
                try:
                    accepted.append(listener.accept()[0])
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()
        void = Fetch(
            key=KEY,
            backend="webdav",
            url=f"http://127.0.0.1:{listener.getsockname()[1]}/{FOLDER}",
            auth=BasicAuth(username=USERNAME, password=SecretStr(PASSWORD)),
            cache="live",
        )
        answering = live.client
        monkeypatch.setattr(
            live, "client", lambda _, **kwargs: answering(void, **kwargs)
        )
        monkeypatch.setattr(live, "TTL_SECONDS", 0.0)
        return knowledge_base

    return build
