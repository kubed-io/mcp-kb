"""``webdav+…`` sources: copy the folder, key it by its ETags, revalidate a file.

Every test runs against a real WebDAV server on a loopback port that refuses an
unauthenticated request (``tests/webdav_server.py``), so the credentials are
under test rather than assumed. No test here needs the network.

The server's ETag is ``inode-mtime-size``, which is why a test that edits a file
changes its length: two bodies of the same size written in the same second are
one ETag to wsgidav. Nextcloud's are content-derived and have no such quirk.
"""

import json
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

import pytest
from pydantic import SecretStr

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.plugins import Fetch, fetch_for
from kubed.mcp_kb.sources import AccessRefused, SourceError
from kubed.mcp_kb.sources import export as exports
from kubed.mcp_kb.sources.webdav import (
    ETAGS_FILE,
    VERSION,
    VERSION_FILE,
    client,
    download,
    fingerprint_webdav,
    materialise_webdav,
    remote_etags,
)
from tests.conftest import load_lists, served
from tests.webdav_server import FOLDER, PASSWORD, USERNAME

pytestmark = pytest.mark.unit

ENV = "WEBDAV_PASSWORD"
SKILL = "skills/x/SKILL.md"
AUTH = {"username": USERNAME, "password": SecretStr(PASSWORD)}
WRONG = {"username": USERNAME, "password": SecretStr("not-the-password")}
REFERENCED = {"username": USERNAME, "password": f"env://{ENV}"}


def _config(webdav, *, auth=None, folder=None, environ=None, **plugin):
    """A `notes` source at the server and one plugin at the served folder; with
    ``environ``, loaded as the server loads one, so ``auth`` may reference it."""
    lists = {
        "sources": [{"name": "notes", "url": webdav.url, "auth": auth or AUTH}],
        "plugins": [
            {
                "name": "notes",
                "source": f"notes://{folder or webdav.folder}",
                "files": ["**/*"],
                **plugin,
            }
        ],
        "libraries": [{"name": "notes", "plugins": ["notes"]}],
    }
    if environ is None:
        return Config.model_validate(lists)
    return load_lists(environ, **lists)


def _fetch(webdav, **kwargs) -> Fetch:
    """The fetch ``_config``'s plugin resolves to, through the real resolution."""
    config = _config(webdav, **kwargs)
    return fetch_for(config, config.plugins[0].address)


KEY = f"notes://{FOLDER}"


def _body(root):
    return (root / SKILL).read_text()


# -- the copy ------------------------------------------------------------------


def test_a_webdav_folder_is_copied_into_the_cache(webdav, tmp_path):
    fetch = _fetch(webdav)
    root = materialise_webdav(fetch, tmp_path)

    assert root.parent == tmp_path / "src" / fetch.slug
    assert "first" in _body(root)
    assert (root / "docs" / "guide.md").read_text() == "library-level guidance\n"
    assert json.loads((root / ETAGS_FILE).read_text())[SKILL]
    assert (root / VERSION_FILE).read_text().split()[0] == root.name


def test_an_unchanged_folder_is_listed_again_but_never_downloaded_again(
    webdav, tmp_path
):
    """The ETag set is the version, so the listing alone answers "has it moved".

    A refresh of a folder that has not changed costs the PROPFINDs and not one
    byte of content -- and returns the export already being served, rather than
    writing over it.
    """
    source = _fetch(webdav)
    first = materialise_webdav(source, tmp_path)
    webdav.requests.clear()

    again = materialise_webdav(source, tmp_path)

    assert again == first
    assert webdav.method("GET") == []
    assert webdav.method("PROPFIND")


def test_an_edited_folder_is_exported_beside_the_one_being_served(webdav, tmp_path):
    """E3's rule: a refresh adds a tree, it never rewrites the one in use."""
    source = _fetch(webdav)
    old = materialise_webdav(source, tmp_path)
    webdav.skill("x", "second version")

    new = materialise_webdav(source, tmp_path)

    assert new != old
    assert "first" in _body(old)
    assert "second version" in _body(new)


def test_a_truncated_export_is_rebuilt_beside_the_one_being_served(webdav, tmp_path):
    """A stamp is not proof: the tree must still hold the files it wrote.

    And the repair goes to a directory of its own. The folder has not moved, so
    the version has not moved either, so the truncated tree is sitting at the
    exact path the live snapshot is serving out of -- rebuilding over it means
    deleting it under a reader.
    """
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    (root / SKILL).unlink()

    again = materialise_webdav(source, tmp_path)

    assert again != root, "the repair must not be published over the served tree"
    assert again.name.startswith(root.name), "still the same version, a later name"
    assert "first" in _body(again)
    assert (again / VERSION_FILE).read_text().split()[0] == root.name


def test_a_rebuild_never_interrupts_a_reader_of_the_served_tree(webdav, tmp_path):
    """Measured on this branch as 549 failed reads in 25 852; now none.

    The trigger is the one a live source makes real: a temp file left inside
    the export by a download that was killed makes the export's count disagree
    with its stamp, and the next pass rebuilds a version that has not moved.
    """
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    served = root / SKILL
    errors: list[str] = []
    stop = threading.Event()

    def read():
        while not stop.is_set():
            try:
                if "first" not in served.read_text():
                    errors.append("torn")
            except OSError as exc:
                errors.append(type(exc).__name__)

    readers = [threading.Thread(target=read, daemon=True) for _ in range(6)]
    for reader in readers:
        reader.start()
    try:
        current = root
        for round_ in range(4):
            (current / "skills" / "x" / f".tmp-{round_}").write_text("killed")
            current = materialise_webdav(source, tmp_path)
            time.sleep(0.05)
    finally:
        stop.set()
        for reader in readers:
            reader.join(timeout=5)

    assert errors == []
    assert "first" in _body(root), "the tree the readers held is still whole"


def test_a_crashed_export_leaves_nothing_at_a_version_path(webdav, tmp_path):
    """What a crash may leave is a work directory, swept on the next pass."""
    source = _fetch(webdav)
    home = tmp_path / "src" / source.slug
    half = home / (exports.WORK_PREFIX + "0" * 64)
    half.mkdir(parents=True)
    (half / "leftover.md").write_text("never finished\n")

    root = materialise_webdav(source, tmp_path)

    assert not half.exists()
    assert not (root / "leftover.md").exists()


# -- authentication ------------------------------------------------------------


def test_the_server_under_test_refuses_an_anonymous_request(webdav):
    """The premise of every test above it.

    E3's git remote asked for nothing, so its whole suite passed while the one
    thing production needed -- authenticating -- had never run. A server that
    serves an anonymous reader would do the same here, quietly.
    """
    connection = HTTPConnection(webdav.url.removeprefix("webdav+http://"))
    connection.request("PROPFIND", f"/{webdav.folder}/", headers={"Depth": "1"})

    assert connection.getresponse().status == 401


def test_the_wrong_credentials_are_a_source_error_naming_the_status_not_the_password(
    webdav, tmp_path
):
    """The failure an operator reads in /health says 401 and says nothing else."""
    with pytest.raises(SourceError) as raised:
        materialise_webdav(_fetch(webdav, auth=WRONG), tmp_path)

    message = str(raised.value)
    assert isinstance(raised.value, AccessRefused)
    assert "HTTP 401: the credentials were refused" in message
    assert message.startswith(f"{KEY}:")
    assert PASSWORD not in message
    assert "not-the-password" not in message
    assert not (tmp_path / "src").exists(), "a refused fetch exports nothing"


def test_a_missing_env_variable_fails_before_the_first_request(webdav, tmp_path):
    """A credential that was never configured is a config fault, and it is one
    whatever the server would have said: the error names the variable, and no
    request is made for it to answer with a 401."""
    source = _fetch(webdav, auth=REFERENCED, environ={})
    webdav.requests.clear()

    with pytest.raises(SourceError) as raised:
        materialise_webdav(source, tmp_path)

    assert ENV in str(raised.value)
    assert "401" not in str(raised.value)
    assert webdav.requests == []


def test_a_missing_username_variable_fails_only_its_own_source(webdav, tmp_path):
    """The username may be a reference too, so it has the same way of finding
    nothing -- and reading it outside the guard would make that a plain
    `ConfigError`, which `build_fetch` does not catch. One unset variable
    would then abort the whole pass instead of failing the fetch that declared
    it, which is the invariant every other failure here respects.
    """
    source = _fetch(
        webdav,
        auth={"username": "env://WEBDAV_USER", "password": f"env://{ENV}"},
        environ={ENV: PASSWORD},
    )
    webdav.requests.clear()

    with pytest.raises(SourceError) as raised:
        materialise_webdav(source, tmp_path)

    assert "WEBDAV_USER" in str(raised.value)
    assert webdav.requests == []


@pytest.mark.integration
@pytest.mark.parametrize("item", ["password", "username"])
def test_webdav_reads_a_rotated_reference_at_the_next_connect(webdav, tmp_path, item):
    """CFG-26: each connect reads the file again, with no reload between them,
    and the trailing newline a mounted secret has is gone."""
    right = {"username": USERNAME, "password": PASSWORD}[item]
    held = tmp_path / item
    held.write_text(f"{right}\n")
    auth = {**REFERENCED, item: f"file://{held}"}
    source = _fetch(webdav, auth=auth, environ={ENV: PASSWORD})
    cache = tmp_path / "cache"

    materialise_webdav(source, cache)
    held.write_text("wrong-202\n")
    with pytest.raises(AccessRefused) as refused:
        materialise_webdav(source, cache)
    held.write_text(f"{right}\n")
    materialise_webdav(source, cache)

    assert "wrong-202" not in str(refused.value)
    assert PASSWORD not in str(refused.value)


def test_the_password_never_lands_under_the_cache(webdav, tmp_path):
    materialise_webdav(_fetch(webdav), tmp_path)

    written = [p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()]
    assert written
    assert not any(PASSWORD.encode() in blob for blob in written)


# -- the fingerprint -----------------------------------------------------------


def test_the_fingerprint_is_a_digest_of_every_files_etag(webdav, tmp_path):
    """An edit moves the digest and an addition moves the count with it."""
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)

    before = fingerprint_webdav(source, tmp_path, root)
    assert before["remote"] == root.name, "the copy is level with the folder"
    assert before["remote_files"] == 2
    assert fingerprint_webdav(source, tmp_path, root) == before, (
        "an idle folder must compare equal"
    )

    webdav.skill("x", "an edit that is longer than the first")
    edited = fingerprint_webdav(source, tmp_path, root)
    assert edited != before
    assert edited["remote_files"] == 2

    webdav.skill("y", "another skill")
    assert fingerprint_webdav(source, tmp_path, root)["remote_files"] == 3


def test_the_fingerprint_carries_the_digest_and_not_the_map(webdav, tmp_path):
    """It is published in /health and written to index.json, so it stays small.

    The map itself is the export's own file, which is where a live read reads
    it from -- not a thing to republish once per file per source.
    """
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)

    stamp = json.dumps(fingerprint_webdav(source, tmp_path, root))

    assert SKILL not in stamp and "docs/guide.md" not in stamp
    assert len(stamp) < 200
    assert json.loads((root / ETAGS_FILE).read_text()).keys() >= {SKILL}


def test_the_fingerprint_moves_when_the_export_loses_a_file(webdav, tmp_path):
    """The remote has not changed, but what is being served has -- and a
    fingerprint that ignored that would report `ok` over a gutted tree."""
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    before = fingerprint_webdav(source, tmp_path, root)

    (root / SKILL).unlink()

    assert fingerprint_webdav(source, tmp_path, root) != before


def test_the_fingerprint_of_an_export_from_before_the_corrector_cannot_be_taken(
    webdav, tmp_path
):
    """SRC-56: a stamp of two lines, the version then the count, is what a kb
    from before the corrector wrote. Nothing else about it has moved, so only
    a fingerprint that fails gets it rebuilt."""
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    version, count = (root / VERSION_FILE).read_text().split()[:2]
    (root / VERSION_FILE).write_text(f"{version}\n{count}\n")

    with pytest.raises(
        SourceError, match="the export predates this server's corrections"
    ):
        fingerprint_webdav(source, tmp_path, root)


def test_a_webdav_export_with_a_corrupt_record_cannot_be_fingerprinted(
    webdav, tmp_path
):
    webdav.write("skills/a-b/SKILL.md", "---\nname: A B\ndescription: D.\n---\n")
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    (root / exports.CORRECTIONS_FILE).write_text("{")

    with pytest.raises(SourceError, match="does not read"):
        fingerprint_webdav(source, tmp_path, root)


# -- a live read's half: one file, revalidated ---------------------------------


def test_download_replaces_the_local_copy(webdav, tmp_path):
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    webdav.skill("x", "edited in nextcloud, longer than before")

    download(source, root, SKILL, client(source))

    assert "edited in nextcloud" in _body(root)


def test_remote_etags_lists_every_file_with_its_etag(webdav, tmp_path):
    source = _fetch(webdav)

    etags = remote_etags(source, client(source))

    assert set(etags) >= {SKILL, "docs/guide.md"}
    assert etags == json.loads(
        (materialise_webdav(source, tmp_path) / ETAGS_FILE).read_text()
    )


def test_a_remote_file_named_like_kbs_own_stamps_is_neither_listed_nor_exported(
    webdav, tmp_path
):
    """Names starting ``.mcp-kb-`` are kb's: an upstream file of that name is
    not in the listing, the recorded map or the export, and the stamps stay kb's."""
    webdav.write(ETAGS_FILE, '{"forged": "yes"}')
    webdav.write(VERSION_FILE, "forged\n")
    webdav.write("docs/.mcp-kb-other", "nested\n")
    source = _fetch(webdav)

    assert not [p for p in remote_etags(source, client(source)) if ".mcp-kb-" in p]
    root = materialise_webdav(source, tmp_path)

    recorded = json.loads((root / ETAGS_FILE).read_text())
    assert recorded and not [p for p in recorded if ".mcp-kb-" in p]
    assert (root / VERSION_FILE).read_text().split()[0] == root.name
    assert not (root / "docs" / ".mcp-kb-other").exists()
    assert fingerprint_webdav(source, tmp_path, root)["exported"] == root.name


def test_a_webdav_export_is_corrected_and_recorded(webdav, tmp_path):
    """SRC-56: a WebDAV export is corrected like a git one, and the record at its
    root says what was corrected."""
    webdav.write("skills/a-b/SKILL.md", "---\nname: A B\ndescription: D.\n---\n")

    root = materialise_webdav(_fetch(webdav), tmp_path)

    assert json.loads((root / exports.CORRECTIONS_FILE).read_text()) == {
        "skills/a-b": {"name": {"from": "A B", "to": "a-b"}}
    }


def test_a_remote_folder_named_like_kbs_own_stamps_is_neither_listed_nor_exported(
    webdav, tmp_path
):
    """The reservation holds for a folder too: one named like a stamp would
    otherwise be copied over the place the stamp is written, and fail the export
    with a path under the cache in its message."""
    webdav.write(f"{ETAGS_FILE}/a.md", "under a stamp\n")
    webdav.write(f"{VERSION_FILE}/b.md", "under the other\n")
    source = _fetch(webdav)

    assert not [p for p in remote_etags(source, client(source)) if ".mcp-kb-" in p]
    root = materialise_webdav(source, tmp_path)

    recorded = json.loads((root / ETAGS_FILE).read_text())
    assert recorded and not [p for p in recorded if ".mcp-kb-" in p]
    assert (root / ETAGS_FILE).is_file() and (root / VERSION_FILE).is_file()
    assert (root / VERSION_FILE).read_text().split()[0] == root.name
    assert not list(root.rglob("a.md")) and not list(root.rglob("b.md"))
    held = exports.Exports.under(
        tmp_path, source.slug, stamp=VERSION_FILE, version=VERSION
    )
    assert held.complete(root, root.name)
    assert fingerprint_webdav(source, tmp_path, root)["exported"] == root.name


def test_download_replaces_the_local_copy_rather_than_rewriting_it(webdav, tmp_path):
    """The atomicity, pinned. A reader that already opened the file must read
    the bytes it opened all the way to the end -- which a rename gives it and a
    write over the same inode takes away."""
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    webdav.skill("x", "edited in nextcloud, and very much longer than it was")

    with (root / SKILL).open("rb") as handle:
        download(source, root, SKILL, client(source))
        held = handle.read().decode()

    assert "first" in held, "a reader holding the old file must read the old file"
    assert "edited in nextcloud" in _body(root)


def test_download_of_a_skill_refuses_an_unreadable_record_before_fetching(
    webdav, tmp_path
):
    """SRC-56: the file would be replaced and its record not, so nothing is
    fetched, nothing is replaced and no temp file is left."""
    rel = "skills/a-b/SKILL.md"
    webdav.write(rel, "---\nname: A B\ndescription: D.\n---\n")
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    (root / exports.CORRECTIONS_FILE).write_text("{")
    before = (root / rel).read_bytes()
    webdav.write(rel, "---\nname: C D\ndescription: Longer than before.\n---\n")

    with pytest.raises(SourceError, match="does not read"):
        download(source, root, rel, client(source))
    with pytest.raises(SourceError, match="does not read"):
        download(source, root, rel, client(source), to="skills/renamed/SKILL.md")

    assert not (root / "skills/renamed").exists()
    assert (root / rel).read_bytes() == before
    assert (root / exports.CORRECTIONS_FILE).read_text() == "{"
    assert list(exports.workspace(root.parent).iterdir()) == []


def test_download_stages_its_file_outside_the_export(webdav, tmp_path):
    """A download the kernel kills leaves its temp file behind, and ``finally``
    does not run. Inside the export that file counts towards the export's
    extent, so the tree looks truncated for good -- and ``collect`` walks the
    source's home, so it could never reach one buried in a skill directory."""
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    webdav.skill("x", "edited in nextcloud, and longer than before")
    staged = []

    class _Watched:
        """The real client, recording where each download is written."""

        def __init__(self, real):
            self._real = real

        def get_file(self, rel, local):
            staged.append(Path(local))
            return self._real.get_file(rel, local)

    download(source, root, SKILL, _Watched(client(source)))

    assert staged, "nothing was downloaded, so this test proved nothing"
    for tmp in staged:
        assert not tmp.is_relative_to(root)
        assert tmp.parent == root.parent / exports.WORK_DIR


def test_a_failed_write_names_the_reason_and_not_the_path(webdav, tmp_path):
    """An ``OSError`` carries the temporary file's path; the message does not."""
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    secret = tmp_path / "cache" / "secret-dir" / "part"

    class _Full:
        def get_file(self, rel, local):
            raise OSError(28, "No space left on device", str(secret))

    with pytest.raises(SourceError) as raised:
        download(source, root, SKILL, _Full())

    assert "No space left on device" in str(raised.value)
    assert "secret-dir" not in str(raised.value)
    assert str(tmp_path) not in str(raised.value)


def test_a_temp_file_a_killed_fetch_left_does_not_truncate_the_export(webdav, tmp_path):
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    (exports.workspace(root.parent) / ".tmp-killed").write_text("half a download")

    assert materialise_webdav(source, tmp_path) == root, "the export is still whole"


# -- names a URL has to carry --------------------------------------------------

AWKWARD = ("hash#.md", "question?.md", "with space.md", "café-筆記.md")


def test_a_folder_whose_names_need_encoding_is_copied_whole(webdav, tmp_path):
    """One ``#`` anywhere under the folder failed the entire source.

    webdav4 reads the listing's href through httpx, which decodes it, and then
    re-addresses that decoded path -- which httpx refuses for a ``#`` or a
    ``?``. Both are ordinary in a Nextcloud note's filename.
    """
    for name in AWKWARD:
        webdav.write(f"docs/{name}", f"body of {name}\n")
    webdav.write("docs/deep#dir/note?.md", "in a folder that needs it too\n")

    root = materialise_webdav(_fetch(webdav), tmp_path)

    for name in AWKWARD:
        assert (root / "docs" / name).read_text() == f"body of {name}\n"
    assert "in a folder" in (root / "docs" / "deep#dir" / "note?.md").read_text()


def test_a_name_that_needs_encoding_is_revalidated_like_any_other(webdav, tmp_path):
    """The live half of the same address, since it re-addresses one file."""
    rel = "docs/hash#and?both.md"
    webdav.write(rel, "first\n")
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)
    webdav.write(rel, "edited upstream, and rather longer than before\n")

    download(source, root, rel, client(source))
    assert "edited upstream" in (root / rel).read_text()


def test_download_refuses_a_path_that_leaves_the_export(webdav, tmp_path):
    source = _fetch(webdav)
    root = materialise_webdav(source, tmp_path)

    with pytest.raises(SourceError, match="outside"):
        download(source, root, "../escaped.md", client(source))


# -- through the catalogue -----------------------------------------------------


def test_a_webdav_source_is_served_without_naming_the_backend_anywhere(
    webdav, tmp_path
):
    """A backend is config-only: no cache path, no WebDAV URL, no scheme name."""
    knowledge_base = KnowledgeBase(_config(webdav), tmp_path / "cache")

    assert [s.name for s in knowledge_base.index.visible()] == ["x"]
    assert knowledge_base.status["fetches"][KEY]["status"] == "ok"
    assert "first" in served(knowledge_base.catalogue, "skill://notes/x/SKILL.md")
    rows = "\n".join(str(entry) for entry in knowledge_base.catalogue.entries())
    assert "webdav" not in rows
    assert "127.0.0.1" not in rows
    assert "cache" not in rows
    assert ETAGS_FILE not in rows and VERSION_FILE not in rows
    assert knowledge_base.resources.files("notes") == ["docs/guide.md"]


def test_a_webdav_fetch_that_cannot_be_reached_fails_only_itself(webdav, tmp_path):
    """§C1.12: one bad fetch is a record, and the others are still served."""
    config = Config.model_validate(
        {
            "sources": [
                {
                    "name": "notes",
                    # A port nothing listens on: the failure is a connection
                    # refused rather than a status, and it must read as one.
                    "url": "webdav+http://127.0.0.1:1",
                    "auth": AUTH,
                },
            ],
            "plugins": [
                {"name": "notes", "source": f"notes://{FOLDER}"},
                {
                    "name": "local",
                    "source": f"file://{_local(tmp_path)}",
                },
            ],
            "libraries": [
                {"name": "notes", "plugins": ["notes"]},
                {"name": "local", "plugins": ["local"]},
            ],
        }
    )
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")

    assert knowledge_base.status["fetches"][KEY]["status"] == "failed"
    assert knowledge_base.status["plugins"]["notes"]["status"] == "failed"
    assert knowledge_base.status["plugins"]["local"]["status"] == "ok"
    assert [s.name for s in knowledge_base.index.visible()] == ["y"]


def _local(tmp_path: Path) -> Path:
    root = tmp_path / "local"
    skill = root / "skills" / "y"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: y\ndescription: Local.\n---\n\nbody\n")
    return root


def test_a_folder_that_does_not_exist_is_named_as_that(webdav, tmp_path):
    """Not a copy failure with an empty path in it: the folder is not there."""
    source = _fetch(webdav, folder="Agents")

    with pytest.raises(SourceError) as raised:
        materialise_webdav(source, tmp_path)

    assert str(raised.value) == "notes://Agents: the folder /Agents does not exist"
    assert not isinstance(raised.value, AccessRefused)


def _served_config(
    webdav, tmp_path, *, libraries=("notes", "local"), environ=None, **source
):
    """`notes` on the server and `local` on disk, each a library of its name;
    ``libraries`` keeps only those named, and ``source`` adds to `notes`'s. With
    ``environ``, loaded as the server loads one, its password `env://` ENV."""
    lists = {
        "sources": [
            {
                "name": "notes",
                "url": webdav.url,
                "auth": AUTH if environ is None else REFERENCED,
                **source,
            },
        ],
        "plugins": [
            {"name": "notes", "source": f"notes://{FOLDER}"},
            {
                "name": "local",
                "source": f"file://{_local(tmp_path)}",
            },
        ],
        "libraries": [{"name": name, "plugins": [name]} for name in libraries],
    }
    if environ is None:
        return Config.model_validate(lists)
    return load_lists(environ, **lists)


def test_refused_credentials_on_the_first_build_stop_the_server(webdav, tmp_path):
    """The failure a wait does not fix: exit, and be restarted until it is fixed."""
    with pytest.raises(AccessRefused, match=rf"{KEY}: .*HTTP 401"):
        KnowledgeBase(_served_config(webdav, tmp_path, auth=WRONG), tmp_path / "cache")


def test_refused_credentials_on_an_unheld_plugin_stop_nothing(webdav, tmp_path):
    """SRC-41 reaches only a fetch something holds: `notes` is in no library."""
    knowledge_base = KnowledgeBase(
        _served_config(webdav, tmp_path, libraries=("local",), auth=WRONG),
        tmp_path / "cache",
    )

    assert knowledge_base.status["plugins"]["notes"]["status"] == "listed"
    assert KEY not in knowledge_base.status["fetches"]


def test_an_unheld_live_plugin_is_never_revalidated(webdav, tmp_path):
    """The live fetch is built, for a marketplace on it, and still nothing on it
    is held: neither its entry `x@shelf` nor the declared `notes`."""
    webdav.write(
        ".claude-plugin/marketplace.json",
        json.dumps({"name": "shelf", "plugins": [{"name": "x", "source": "./"}]}),
    )
    config = _served_config(webdav, tmp_path, libraries=("local",), cache="live")
    raw = config.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["sources"][0]["auth"] = AUTH  # the dump masks the secret
    raw["marketplaces"] = [{"name": "shelf", "source": KEY}]
    knowledge_base = KnowledgeBase(Config.model_validate(raw), tmp_path / "cache")

    assert knowledge_base.status["fetches"][KEY]["status"] == "ok"
    assert knowledge_base.status["plugins"]["x@shelf"]["status"] == "listed"
    assert knowledge_base.status["plugins"]["notes"]["status"] == "listed"
    assert knowledge_base.status["fetches"][KEY]["live"] is True
    assert knowledge_base.snapshot.live is None


def test_main_exits_naming_the_source_whose_credentials_were_refused(
    webdav, tmp_path, monkeypatch, capsys
):
    from kubed.mcp_kb.main import main

    monkeypatch.delenv("CONFIG", raising=False)
    monkeypatch.setenv(ENV, "not-the-password")
    config = tmp_path / "config.yaml"
    raw = _served_config(webdav, tmp_path).model_dump(mode="json", by_alias=True)
    raw["sources"][0]["auth"] = REFERENCED  # the dump masks the secret
    config.write_text(json.dumps(raw))

    with pytest.raises(SystemExit) as raised:
        main(
            ["serve", "--config-file", str(config), "--cache-dir", str(tmp_path / "c")]
        )

    assert raised.value.code == 3
    err = capsys.readouterr().err
    assert f"mcp-kb: {KEY}: " in err
    assert "HTTP 401: the credentials were refused" in err
    assert "not-the-password" not in err


def test_refused_credentials_on_a_refresh_leave_the_source_stale(webdav, tmp_path):
    """Already serving: keep serving, say why it stopped moving, do not exit."""
    environ = {ENV: PASSWORD}
    config = _served_config(webdav, tmp_path, environ=environ)
    knowledge_base = KnowledgeBase(config, tmp_path / "cache")
    environ[ENV] = "not-the-password"

    knowledge_base.refresh(force=True)

    notes = knowledge_base.status["fetches"][KEY]
    assert notes["status"] == "stale"
    assert "HTTP 401: the credentials were refused" in notes["error"]
    assert "first" in served(knowledge_base.catalogue, "skill://notes/x/SKILL.md")
