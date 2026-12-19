"""A third-party ``SKILL.md`` exported from git is served corrected (SKL-66, SRC-56).

Through the real harvest-and-serve path: a repository committed in ``tmp_path``,
fetched as ``git+file://``, exported into the cache and served by kubed-mcp's
plugin layer. What FastMCP refused before the corrector is read here as a
client reads it, and what the corrector must leave alone is read byte for byte,
on disk and through the server.
"""

import json
import logging

import pygit2
import pytest
from fastmcp import Client

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.sources.export import CORRECTIONS_FILE, read_record
from kubed.mcp_kb.sources.git import COMMIT_FILE
from tests.conftest import read_served, server_of
from tests.test_openapi import validate
from tests.test_skills_extension import _sha, request
from tests.test_skipped import _health, _skipped

pytestmark = pytest.mark.unit

SIGNATURE = pygit2.Signature("Test", "test@example.com", 1700000000, 0)

TITLE = b"---\nname: Cloud Stolen Credential First Use\ndescription: Triage stolen keys.\n---\n\r\n# Triage\r\n"
VALID = b"---\nname: ok\ndescription: Already valid.\n---\n\nKept exactly.\n"
NESTED = b"---\nname: Template Example\ndescription: A template.\ncreated: 2026-01-01\n---\n"
DEEP = b"---\nname: MFA Deepdive\ndescription: Deep.\n---\n\nSee references/notes.md\n"
TREE = {
    "skills/cloud-stolen-credential-first-use/SKILL.md": TITLE,
    "skills/dated/SKILL.md": b"---\nname: dated\ndescription: Dated.\nverified: 2026-07-26\n---\n\nBody.\n",
    "skills/ok/SKILL.md": VALID,
    "skills/ok/examples/t/SKILL.md": NESTED,
    "skills/MFA Deepdive/SKILL.md": DEEP,
    "skills/MFA Deepdive/references/notes.md": b"notes\n",
    "skills/O K/SKILL.md": b"---\nname: OK\ndescription: D.\n---\n",
    "skills/日本語/SKILL.md": "---\nname: 日本語\ndescription: D.\n---\n".encode(),
    "extra/mfa-deepdive/SKILL.md": b"---\nname: mfa-deepdive\ndescription: Another.\n---\n",
    "skills/nan/SKILL.md": b"---\nname: nan\ndescription: D.\nscore: .nan\n---\n",
    "skills/keyed/SKILL.md": b"---\nname: Keyed Skill\ndescription: D.\n1: one\n---\n",
    "skills/both/SKILL.md": b"---\nname: Both Broken\ndescription: D.\nverified: 2026-07-26\nscore: .nan\n---\n",
    "skills/solo/SKILL.md": b"---\nname: solo-skill\ndescription: D.\n---\n",
    "skills/title-root/SKILL.md": b"---\nname: Title Root\ndescription: D.\n---\n",
    "skills/bad-date/SKILL.md": b"---\nname: Bad Date\ndescription: D.\nverified: 2026-02-30\n---\n",
    "pkg/.claude-plugin/plugin.json": b'{"name": "listed", "skills": ["./extra/C2 Beacon Investigation"]}',
    "pkg/extra/C2 Beacon Investigation/SKILL.md": b"---\nname: C2 Beacon Investigation\ndescription: D.\n---\n",
    "other/Lateral Movement Investigation/SKILL.md": b"---\nname: Lateral Movement Investigation\ndescription: D.\n---\n",
}

CORRECTED = "skill://triage/cloud-stolen-credential-first-use"


@pytest.fixture
def repo(tmp_path_factory):
    """``TREE`` committed to ``main``, fetched as ``git+file://``."""
    root = tmp_path_factory.mktemp("upstream")
    repository = pygit2.init_repository(str(root), bare=False, initial_head="main")
    for rel, data in TREE.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    repository.index.add_all()
    repository.index.write()
    repository.create_commit(
        "refs/heads/main", SIGNATURE, SIGNATURE, "one", repository.index.write_tree(), []
    )
    return root


def _kb(repo, tmp_path) -> KnowledgeBase:
    """Six plugins on one fetch, each the main plugin of a library of its name.

    ``triage`` is the whole repository; ``solo`` and ``titled`` are each one
    skill, rooted at a folder below the fetch's root. The last three each name a
    folder the export renames by its upstream path: ``deep`` as its ``//subdir``,
    ``listed`` in its ``plugin.json``'s ``skills`` and ``picked`` in its own
    ``skills:`` (SRC-57).
    """
    plugins = [
        {"name": "triage", "source": f"lab://{repo.name}", "skills": ["./extra"]},
        {"name": "solo", "source": f"lab://{repo.name}//skills/solo", "skills": ["."]},
        {
            "name": "titled",
            "source": f"lab://{repo.name}//skills/title-root",
            "skills": ["."],
        },
        {
            "name": "deep",
            "source": f"lab://{repo.name}//skills/MFA Deepdive",
            "skills": ["."],
        },
        {"name": "listed", "source": f"lab://{repo.name}//pkg"},
        {
            "name": "picked",
            "source": f"lab://{repo.name}//other",
            "skills": ["./Lateral Movement Investigation"],
        },
    ]
    config = Config.model_validate(
        {
            "sources": [{"name": "lab", "url": f"git+file://{repo.parent}"}],
            "plugins": plugins,
            "libraries": [{"name": p["name"], "plugins": [p["name"]]} for p in plugins],
        }
    )
    return KnowledgeBase(config, tmp_path / "cache")


def _key(kb) -> str:
    return next(p.fetch.key for p in kb.snapshot.plugins if p.id == "triage")


async def test_a_git_skill_is_served_corrected_and_a_valid_one_byte_for_byte(
    repo, tmp_path
):
    kb = _kb(repo, tmp_path)

    assert read_served(kb, f"{CORRECTED}/SKILL.md").startswith(
        "---\nname: cloud-stolen-credential-first-use\n"
        "description: Triage stolen keys.\n---\n"
    )
    assert "verified: '2026-07-26'" in read_served(kb, "skill://triage/dated/SKILL.md")
    tree = kb.served_tree(_key(kb))
    assert (tree / "skills/ok/SKILL.md").read_bytes() == VALID
    assert read_served(kb, "skill://triage/ok/SKILL.md") == VALID.decode()
    assert (tree / "skills/ok/examples/t/SKILL.md").read_bytes() == NESTED
    for folder in ("nan", "keyed", "both", "bad-date"):
        assert read_served(kb, f"skill://triage/{folder}/SKILL.md") is None, folder
    assert read_served(kb, "skill://triage/solo/SKILL.md").startswith("---\nname: solo\n")
    assert read_served(kb, "skill://solo/solo/SKILL.md").startswith("---\nname: solo\n")

    skipped = _skipped(await _health(kb), "triage")
    assert "skills/bad-date" in skipped, "no such date: left as it is, then refused"
    assert read_served(kb, "skill://titled/title-root/SKILL.md").startswith(
        "---\nname: title-root\n"
    )


async def test_a_folder_that_breaks_the_rule_is_served_under_the_name_it_derives(
    repo, tmp_path
):
    kb = _kb(repo, tmp_path)

    assert read_served(kb, "skill://triage/mfa-deepdive/SKILL.md") == DEEP.decode().replace(
        "name: MFA Deepdive", "name: mfa-deepdive"
    )
    assert read_served(kb, "skill://triage/mfa-deepdive/references/notes.md") == "notes\n"
    tree = kb.served_tree(_key(kb))
    assert not (tree / "skills/MFA Deepdive").exists()
    assert (tree / "skills/O K/SKILL.md").is_file()
    assert read_served(kb, "skill://triage/ok/SKILL.md") == VALID.decode()

    skipped = _skipped(await _health(kb), "triage")
    assert "breaks the Agent Skills naming rule" in skipped["skills/日本語"]
    assert "skills/O K" in skipped
    assert skipped["extra/mfa-deepdive"] == "mfa-deepdive is already served by skills/mfa-deepdive"


async def test_an_upstream_path_finds_the_folder_it_names_renamed(
    repo, tmp_path, caplog
):
    """A ``//subdir``, a ``plugin.json``'s ``skills`` and a declared ``skills:``
    each name the upstream folder, and kb and the plugin layer both find it at
    the folder the export renamed it to (SRC-57). The layer's note that the
    upstream path is no folder is not logged, at any generation."""
    caplog.set_level(logging.WARNING)
    kb = _kb(repo, tmp_path)

    assert read_served(kb, "skill://deep/mfa-deepdive/SKILL.md").startswith(
        "---\nname: mfa-deepdive\n"
    )
    assert read_served(kb, "skill://deep/mfa-deepdive/references/notes.md") == "notes\n"
    assert read_served(kb, "skill://listed/c2-beacon-investigation/SKILL.md").startswith(
        "---\nname: c2-beacon-investigation\n"
    )
    assert read_served(
        kb, "skill://picked/lateral-movement-investigation/SKILL.md"
    ).startswith("---\nname: lateral-movement-investigation\n")

    health = await _health(kb)
    for pid in ("deep", "listed", "picked"):
        assert health["plugins"][pid]["status"] == "ok", pid
        assert health["plugins"][pid]["skills"] == 1, pid
        assert "skipped" not in health["plugins"][pid], pid

    kb.refresh(force=True)
    assert read_served(kb, "skill://listed/c2-beacon-investigation/SKILL.md")
    noted = [r.getMessage() for r in caplog.records if "is not a folder in" in r.getMessage()]
    assert noted == []


async def test_the_manifest_the_entry_and_the_read_agree_on_a_corrected_skill(
    repo, tmp_path
):
    kb = _kb(repo, tmp_path)
    async with Client(server_of(kb)) as client:
        entry = (await request(client, "skills/get", uri=f"{CORRECTED}/SKILL.md"))[
            "skill"
        ]
        manifest = json.loads(
            (await client.read_resource(f"{CORRECTED}/_manifest"))[0].text
        )
        text = (await client.read_resource(f"{CORRECTED}/SKILL.md"))[0].text

    assert entry["frontmatter"]["name"] == "cloud-stolen-credential-first-use"
    assert manifest["skill"] == "cloud-stolen-credential-first-use"
    digest = next(
        r["digest"] for r in entry["resources"] if r["uri"] == f"{CORRECTED}/SKILL.md"
    )
    hashed = next(f["hash"] for f in manifest["files"] if f["path"] == "SKILL.md")
    assert digest == _sha(text) == hashed


def test_an_export_from_before_the_corrector_is_rebuilt_by_the_first_pass(
    repo, tmp_path
):
    """Boot reuses ``index.json``'s tree as it stands (SRC-37), and the first
    pass, finding its revision is not this server's, rebuilds it beside (SRC-56)."""
    kb = _kb(repo, tmp_path)
    key = _key(kb)
    old = kb.served_tree(key)
    commit = str(pygit2.Repository(str(repo)).head.target)

    # What v0.1.x wrote at the same commit: the file as upstream has it, no
    # record, a two-line stamp counting what is there, and an index whose
    # fingerprint took that same count. Only the revision tells the two apart.
    (old / "skills/cloud-stolen-credential-first-use/SKILL.md").write_bytes(TITLE)
    (old / CORRECTIONS_FILE).unlink()
    count = sum(1 for p in old.rglob("*") if p.is_file() and p.name != COMMIT_FILE)
    (old / COMMIT_FILE).write_text(f"{commit}\n{count}\n")
    index = tmp_path / "cache" / "index.json"
    stored = json.loads(index.read_text())
    stored["fetches"][key]["fingerprint"]["files"] = count
    index.write_text(json.dumps(stored))

    kb = _kb(repo, tmp_path)
    assert kb.served_tree(key) == old
    assert read_served(kb, f"{CORRECTED}/SKILL.md") is None

    kb.refresh()

    assert kb.served_tree(key) == old.with_name(f"{commit}.1")
    assert read_served(kb, f"{CORRECTED}/SKILL.md").startswith(
        "---\nname: cloud-stolen-credential-first-use\n"
    )


def test_a_corrupt_record_is_rebuilt_by_the_next_pass(repo, tmp_path):
    """A record that does not read leaves the tree's paths untranslatable, so the
    fingerprint cannot be taken and the next background pass rebuilds the export (SRC-56)."""
    kb = _kb(repo, tmp_path)
    key = _key(kb)
    old = kb.served_tree(key)
    commit = str(pygit2.Repository(str(repo)).head.target)
    (old / CORRECTIONS_FILE).write_text("{")

    kb = _kb(repo, tmp_path)
    assert kb.served_tree(key) == old

    kb.refresh()

    assert kb.served_tree(key) == old.with_name(f"{commit}.1")
    assert read_record(kb.served_tree(key)) is not None
    assert read_served(kb, "skill://triage/mfa-deepdive/SKILL.md") is not None


async def test_health_lists_each_correction_of_a_served_skill(repo, tmp_path):
    health = await _health(_kb(repo, tmp_path))
    assert health["plugins"]["triage"]["corrected"] == [
        {
            "path": "skills/cloud-stolen-credential-first-use",
            "name": {
                "from": "Cloud Stolen Credential First Use",
                "to": "cloud-stolen-credential-first-use",
            },
        },
        {
            "path": "skills/dated",
            "values": [{"key": "verified", "from": "2026-07-26", "to": "2026-07-26"}],
        },
        {
            "path": "skills/mfa-deepdive",
            "folder": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
            "name": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
        },
        {"path": "skills/solo", "name": {"from": "solo-skill", "to": "solo"}},
        {"path": "skills/title-root", "name": {"from": "Title Root", "to": "title-root"}},
    ]
    assert "skills/both" in _skipped(health, "triage"), "corrected, then refused for .nan"
    assert health["plugins"]["titled"]["corrected"] == [
        {"path": ".", "name": {"from": "Title Root", "to": "title-root"}}
    ]
    assert health["plugins"]["solo"]["corrected"] == [
        {"path": ".", "name": {"from": "solo-skill", "to": "solo"}}
    ]
    assert health["plugins"]["deep"]["corrected"] == [
        {
            "path": ".",
            "folder": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
            "name": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
        }
    ]
    assert _skipped(health, "triage")["skills/O K"] == (
        "folder 'O K' corrects to 'ok', which is already there"
    )
    validate("Health", health)


async def test_a_correction_is_logged_once(repo, tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        knowledge_base = _kb(repo, tmp_path)
        await _health(knowledge_base)
        knowledge_base.refresh(force=True)
    line = (
        "plugin triage corrects 'skills/cloud-stolen-credential-first-use': "
        "name 'Cloud Stolen Credential First Use' to 'cloud-stolen-credential-first-use'"
    )
    assert caplog.text.count(line) == 1
    assert "corrects 'skills/dated': verified '2026-07-26' to '2026-07-26'" in caplog.text
    assert "corrects 'skills/both'" not in caplog.text
    renamed = (
        "plugin triage corrects 'skills/mfa-deepdive': folder 'MFA Deepdive' to "
        "'mfa-deepdive', name 'MFA Deepdive' to 'mfa-deepdive'"
    )
    assert caplog.text.count(renamed) == 1


async def test_a_file_folders_record_is_the_operators_and_never_read(tmp_path):
    """kb corrects no ``file://`` tree (SKL-66): a well-formed record there is
    the operator's own file, never read, so nothing is reported as corrected."""
    root = tmp_path / "src"
    (root / "skills/ok").mkdir(parents=True)
    (root / "skills/ok/SKILL.md").write_bytes(VALID)
    (root / "skills/real").mkdir()
    (root / "skills/real/SKILL.md").write_bytes(
        b"---\nname: real\ndescription: D.\n---\n"
    )
    (root / CORRECTIONS_FILE).write_text(
        json.dumps(
            {
                "skills/ok": {"name": {"from": "Ok Skill", "to": "ok"}},
                "skills/real": {"folder": {"from": "skills/Up", "to": "skills/real"}},
            }
        )
    )
    config = Config.model_validate(
        {
            "plugins": [
                {"name": "mine", "source": f"file://{root}"},
                {"name": "up", "source": f"file://{root}//skills/Up"},
            ],
            "libraries": [
                {"name": "mine", "plugins": ["mine"]},
                {"name": "up", "plugins": ["up"]},
            ],
        }
    )
    kb = KnowledgeBase(config, tmp_path / "cache")

    health = await _health(kb)
    assert "corrected" not in health["plugins"]["mine"]
    assert read_served(kb, "skill://mine/ok/SKILL.md") == VALID.decode()
    assert health["plugins"]["up"]["status"] == "failed"
    assert health["plugins"]["up"]["error"].startswith("skills/Up is not a directory in")
