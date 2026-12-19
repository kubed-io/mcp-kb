# Corrected Third-Party Skills Implementation Plan

> **History.** Shipped in #168 (#160, part of the epic #161). What it asked for now lives in the
> living spec: [skills](../specs/skills.md) (SKL-6, SKL-37, SKL-66, SKL-67),
> [config-and-sources](../specs/config-and-sources.md) (SRC-56) and
> [http-and-tools](../specs/http-and-tools.md) (HTTP-9).
> **Overtaken in the code:**
> - D3: a valid `name` that differs from its folder is skipped at a plugin root too, not served
>   there: kubed-mcp names a plugin-root skill after its root folder.
> - D5's `applies` also admits a `SKILL.md` not yet on disk, because a live pass re-downloads a
>   known file the export lost.
> - D6: an impossible date (`2026-02-30`) and nesting that overflows the walk or the dump are left
>   byte for byte too, so one bad file never fails its export.
> - D9: no record is read for a `file://` fetch, and a record entry not shaped as kb writes it
>   gives no row.
> - D1: at the pinned commits, Detection-Skills `skills/triage` serves 45 skills (4 skipped for
>   their folder names) and secskills `secskills-defense/skills` serves 22.
> - Frontmatter whose `---` lines end in CRLF is not corrected (D6 reads it with kb's own
>   `split_frontmatter`).

> **For agentic workers:** REQUIRED SUB-SKILL: Use skill://superpowers/subagent-driven-development/SKILL.md (recommended) or skill://superpowers/executing-plans/SKILL.md to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A git or WebDAV skill whose `name` breaks the Agent Skills character rule, or whose
frontmatter holds a YAML date, is served corrected instead of skipped, and `/health` lists every
correction.

**Architecture:**
- A pure `catalogue/conform.py` decides and rewrites one `SKILL.md`, and walks a tree (Task 1).
- `Exports.ensure` runs it on every git and WebDAV export, records what it changed, and stamps the
  corrector's revision. The fingerprints refuse an export of an older revision, so an upgrade
  rebuilds (Task 2).
- WebDAV's live `download` corrects a `SKILL.md` before it lands (Task 3).
- The snapshot reads the record into a per-plugin `corrected` list, narrowed at publish to what
  the plugin layer serves (Task 4).
- The wiki, `AGENTS.md` and the changelog come last (Task 5).

**Tech Stack:** Python ≥3.11, PyYAML (`safe_load`/`safe_dump`), pygit2, webdav4, kubed-mcp's plugin
layer, pytest, the GitHub wiki as the `wiki/` submodule.

**Spec:** [2026-12-19-corrected-skills-design.md](2026-12-19-corrected-skills-design.md). It changes
these living spec rows:
- [skills.md](../specs/skills.md): SKL-6 and SKL-37, and the new SKL-66 and SKL-67;
- [config-and-sources.md](../specs/config-and-sources.md): the new SRC-56;
- [http-and-tools.md](../specs/http-and-tools.md): HTTP-9.

## Global Constraints

- **Byte for byte.** A `SKILL.md` with nothing to correct is written exactly as upstream has it:
  no re-encode, no line-ending change, no re-dump. A corrected one keeps its body bytes after the
  closing `---` line exactly.
- **The emit.** The frontmatter is re-emitted as exactly
  `"---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=float("inf")) + "---\n"`.
- **Names.** The record is `CORRECTIONS_FILE = RESERVED + "corrections.json"`, defined in
  `sources/export.py` beside `RESERVED`. The revision is `conform.REVISION = 1`.
- **The stamp** is exactly `f"{version}\n{count}\n{REVISION}\n"`.
- **What is never corrected.** `file://` fetches. A valid `name` is never changed, and nor is a
  folder.
- **Layering.** `catalogue/` imports no FastMCP; `tests/test_boundaries.py` holds it, and walks
  `conform.py` by itself. `conform.py` imports nothing from `sources/` or `mcp/`.
- **No cache path and no credential** in a `/health` row, a log line or an error (HTTP-11).
  Upstream strings in a row pass through `config.scrub`.
- **Spec IDs** stay stable. SKL-66, SKL-67 and SRC-56 are the only new IDs. Spec files hold
  statements only: no dates, no issue numbers. Each row's text is the design's "Requirement text",
  word for word.
- **Wiki edits** go on the wiki submodule's `issue-160` branch, never `master`. Commit them there
  before the superproject records the pointer. Generated pages (`Configuration.md`, `Tools.md`,
  `Endpoints.md`) come only from `python scripts/generate_wiki.py`.
- **`CHANGELOG.md`:** edit `[Unreleased]` only, with exactly the design's one `### Fixed` line.
- **Commits** are signed (`git commit -S`) and name `#160`.
- **Live tests:** a live test that reads through the app before an edit must first
  `assert knowledge_base.snapshot.live.wait(5)` (#157). An edit must change the file's length,
  because wsgidav's ETag is inode-mtime-size. A test building a `KnowledgeBase` over git or WebDAV
  needs a writable cache under `tmp_path` (#155).
- **Checks.** Every task passes these, from the repository root with `wiki/` checked out
  (`git submodule update --init wiki`, so the wiki tests run instead of skipping):
  `ruff check . && pytest && python scripts/generate_wiki.py --check`. That is `test.yml`'s lint
  and suite, plus the wiki drift check. Task 4 also runs `lint.yml`'s OpenAPI job:
  `python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`.
- **Failures.** Do not weaken an assertion to make it pass. A failure the design does not explain
  is a finding: stop, and report it with its output. In particular:
  - If FastMCP still refuses a file `conform` rewrote (a `safe_dump` quirk), stop.
  - If the `examples/t/SKILL.md` fixture turns out to be a skill to kubed-mcp, stop.

## Review Focus

1. **A valid skill shipping a nested template `SKILL.md`** with a Title Case `name` or a date, as a
   skill-writing skill does. The template must stay byte for byte (D5). Task 1
   (`test_a_tree_corrects_each_outermost_skill_below_its_root`) and Task 2
   (`test_a_git_skill_is_served_corrected_and_a_valid_one_byte_for_byte`).
2. **An upgrade over a cache v0.1.x wrote, at the same pinned commit.** The first background pass
   must rebuild at `<commit>.1` and serve the skill corrected. Without D8 it serves the old tree
   for ever. Task 2 (`test_an_export_from_before_the_corrector_is_rebuilt_by_the_first_pass`).
3. **A CRLF `SKILL.md` with a Title Case name.** It must be corrected with its CRLF body kept, and
   the read, `_manifest` and entry must agree after the rewriter's LF pass. Task 1
   (`test_a_name_that_breaks_the_rule_becomes_its_folder`, whose body is CRLF) and Task 2
   (`test_the_manifest_the_entry_and_the_read_agree_on_a_corrected_skill`).
4. **A skill both corrected and refused** (a date and a `.nan` side by side). It must be in
   `skipped` with FastMCP's reason, and in no `corrected` row and no `corrects` log line. Task 4
   (`test_health_lists_each_correction_of_a_served_skill`, `test_a_correction_is_logged_once`).
5. **A live edit that fixes the upstream name.** Its row must leave the record, and the record must
   go once it is empty, or a later refresh's `/health` would show a stale row. Task 3
   (`test_a_live_fix_upstream_drops_its_row`).

---

### Task 1: `catalogue/conform.py`, the corrector (D3 to D6, D10)

**Files:**
- Create: `kubed/mcp_kb/catalogue/conform.py`
- Modify: `kubed/mcp_kb/catalogue/skills.py:37-50` (move `NAME`, `NAME_MAX` and `naming_problem`
  out, and import them back from `.conform`)
- Modify: `kubed/mcp_kb/catalogue/snapshot.py:57` (import `naming_problem` from `.conform`)
- Create: `tests/test_conform.py`

**Seams:**
- `conform.correct(raw, folder)`: one file's bytes in, bytes and row out. Its tests catch the name
  rule's four outcomes, the value walk and its dotted keys, the byte-for-byte guarantees and every
  refusal class left untouched. They miss whether FastMCP accepts the output; Task 2 catches that.
- `conform.tree(root)`: a directory in, its record out and files rewritten. Its tests catch which
  files are corrected (the export root, hidden paths, nested `SKILL.md`, conventional dot folders)
  and the record's keys.
- The naming rule's existing test (`tests/test_skipped.py::test_the_agent_skills_naming_rule`)
  covers the move, through `skills.naming_problem`. Add no test for it.

**Interfaces:**
- Produces, in `kubed/mcp_kb/catalogue/conform.py`:
  - `REVISION: int = 1`
  - `NAME`, `NAME_MAX`, `naming_problem(name: str) -> str | None`: moved verbatim
  - `Correction = dict[str, Any]`, a row: `{"name": {"from": str, "to": str}}` and/or
    `{"values": [{"key": str, "from": str, "to": str}, ...]}`, `name` first when both
  - `name_for(name: object, folder: str) -> str | None` (D3)
  - `correct(raw: bytes, folder: str) -> tuple[bytes, Correction | None]` (D4, D6)
  - `applies(root: Path, rel: PurePosixPath) -> bool` (D5)
  - `tree(root: Path) -> dict[str, Correction]`, keyed by the folder's posix path relative to
    `root` (D7)
- Consumes: `harvest.MAIN_FILE`, `harvest.hidden`, `names.split_frontmatter`.

- [ ] **Step 1: Write the `correct` tests** in a new `tests/test_conform.py` (`pytestmark = pytest.mark.unit`)

```python
TITLE = (
    b"---\nname: Cloud Stolen Credential First Use\ndescription: Triage.\n---\n"
    b"\r\n# Body\r\nkept\r\n"
)


def test_a_name_that_breaks_the_rule_becomes_its_folder():
    out, row = conform.correct(TITLE, "cloud-stolen-credential-first-use")
    assert row == {
        "name": {
            "from": "Cloud Stolen Credential First Use",
            "to": "cloud-stolen-credential-first-use",
        }
    }
    assert out == (
        b"---\nname: cloud-stolen-credential-first-use\ndescription: Triage.\n---\n"
        b"\r\n# Body\r\nkept\r\n"
    )


def test_dates_become_iso_strings_wherever_they_sit():
    raw = (
        b"---\nname: x\ndescription: D.\nverified: 2026-07-26\n"
        b"metadata:\n  seen: [2026-01-02T03:04:05]\n---\nBody\n"
    )
    out, row = conform.correct(raw, "x")
    assert row == {
        "values": [
            {"key": "verified", "from": "2026-07-26", "to": "2026-07-26"},
            {"key": "metadata.seen.0", "from": "2026-01-02 03:04:05", "to": "2026-01-02T03:04:05"},
        ]
    }
    head, body = out.split(b"---\n")[1:3]
    assert yaml.safe_load(head) == {
        "name": "x", "description": "D.", "verified": "2026-07-26",
        "metadata": {"seen": ["2026-01-02T03:04:05"]},
    }
    assert body == b"Body\n"


def test_a_date_name_is_converted_and_then_keeps_the_rule():
    out, row = conform.correct(b"---\nname: 2026-01-01\ndescription: D.\n---\n", "x")
    assert row == {"values": [{"key": "name", "from": "2026-01-01", "to": "2026-01-01"}]}
    assert yaml.safe_load(out.split(b"---\n")[1])["name"] == "2026-01-01"


@pytest.mark.parametrize(
    ("raw", "folder"),
    [
        (b"---\nname: x\ndescription: D.\n---\nB\n", "x"),                 # valid
        (b"---\nname: other\ndescription: D.\n---\nB\n", "x"),             # valid, not its folder
        (b"---\ndescription: D.\n---\nB\n", "x"),                          # absent: SKL-5's
        (b"---\nname: 123\ndescription: D.\n---\nB\n", "x"),               # not a string
        (b"---\nname: MFA Deepdive\ndescription: D.\n---\nB\n", "MFA Deepdive"),  # #167's
        (b"---\nname: x\nscore: .nan\n---\nB\n", "x"),                     # refused as before
        (b"---\nname: Title Case\n1: one\n---\nB\n", "title-case"),        # non-string key
        (b"---\nname: [unclosed\n---\nB\n", "x"),                          # does not parse
        (b"---\n- a\n- b\n---\nB\n", "x"),                                 # not a mapping
        (b"no frontmatter\n", "x"),
        (b"---\nname: Title Case\n---\nB\xff\n", "title-case"),            # not UTF-8
    ],
)
def test_what_is_not_corrected_is_left_byte_for_byte(raw, folder):
    assert conform.correct(raw, folder) == (raw, None)
```

- [ ] **Step 2: Write the `tree` test** in the same file

```python
def test_a_tree_corrects_each_outermost_skill_below_its_root(tmp_path):
    named = b"---\nname: {n}\ndescription: D.\n---\n"
    files = {
        "SKILL.md": TITLE,                                                # the tree's root
        "skills/a-b/SKILL.md": named.replace(b"{n}", b"A B"),
        "skills/a-b/examples/c/SKILL.md": named.replace(b"{n}", b"C Example"),  # inside a skill
        ".hidden/d/SKILL.md": named.replace(b"{n}", b"D D"),
        ".claude/skills/e/SKILL.md": named.replace(b"{n}", b"E"),
    }
    for rel, raw in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(raw)

    assert conform.tree(tmp_path) == {
        ".claude/skills/e": {"name": {"from": "E", "to": "e"}},
        "skills/a-b": {"name": {"from": "A B", "to": "a-b"}},
    }
    for rel in ("SKILL.md", "skills/a-b/examples/c/SKILL.md", ".hidden/d/SKILL.md"):
        assert (tmp_path / rel).read_bytes() == files[rel], rel
    assert b"name: a-b\n" in (tmp_path / "skills/a-b/SKILL.md").read_bytes()
    assert conform.tree(tmp_path / "absent") == {}
```

- [ ] **Step 3: Run them to verify they fail**

Run: `pytest tests/test_conform.py -v`
Expected: FAIL at collection, `cannot import name 'conform'`.

- [ ] **Step 4: Implement `kubed/mcp_kb/catalogue/conform.py`**

Write the module docstring first, saying why this module exists:
- kubed-mcp parses each `SKILL.md` off disk when kb adds the plugin, before kb's rewriter runs, so
  a correction has to be made in the copy kb exports.
- Only kb serves skills somebody else wrote, which is why quick-mcp and FastMCP stay strict.
- #167 extends `name_for` and bumps `REVISION`.

Move the naming rule in verbatim, and leave `skills.py` with
`from .conform import NAME, NAME_MAX, naming_problem` and `snapshot.py` importing it from
`.conform`.

`correct` runs in this order (D6):
1. Decode the bytes strictly.
2. `split_frontmatter` the text.
3. `yaml.safe_load` the lines between the delimiters.
4. Check for a mapping with `str` keys at every depth.
5. Walk the values, then apply `name_for(meta.get("name"), folder)`, set only when `"name"` is in
   `meta`.
6. Re-emit only when a row resulted.

`applies` checks ancestors on disk with `(root / parent / MAIN_FILE).is_file()` for each parent
strictly between `root` and `rel.parent`. `tree` walks `root.rglob(MAIN_FILE)` sorted, keeps the
regular non-symlink files `applies` admits, and writes back only a changed file.

- [ ] **Step 5: Run the tests, and the suites the move touches**

Run: `pytest tests/test_conform.py tests/test_skipped.py tests/test_boundaries.py -v`
Expected: PASS.

- [ ] **Step 6: Run the checks, then commit**

Run: `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb/catalogue/conform.py kubed/mcp_kb/catalogue/skills.py \
  kubed/mcp_kb/catalogue/snapshot.py tests/test_conform.py
git commit -S -m "feat(conform): correct a SKILL.md's broken name and YAML dates, byte for byte otherwise (#160)"
```

---

### Task 2: Every git and WebDAV export is corrected, and an old one is rebuilt (D2, D7, D8)

**Files:**
- Modify: `kubed/mcp_kb/sources/export.py`:
  - beside `RESERVED` (`:58-62`), add `CORRECTIONS_FILE` and `corrections`;
  - in `ensure` (`:134-154`), correct the tree, write the record and the new stamp;
  - in `complete`/`exported` (`:190-202`), parse the new stamp, and add `revision`.
- Modify: `kubed/mcp_kb/sources/git.py:90-93` and `kubed/mcp_kb/sources/webdav.py:168-171` (the
  revision check in each fingerprint)
- Modify: `docs/superpowers/specs/skills.md` (SKL-6's sentence, and the new SKL-66 after SKL-6)
- Modify: `docs/superpowers/specs/config-and-sources.md` (the new SRC-56 after SRC-29, without its
  live part)
- Create: `tests/test_corrections.py`
- Test: `tests/test_exports.py`, `tests/test_git_source.py`, `tests/test_webdav_source.py`

**Seams:**
- `Exports.ensure(version, build)`: its tests catch the record and the stamp's three lines, and the
  rebuild of an export stamped without the revision or under an older one.
- A `KnowledgeBase` over a `git+file://` repository, read through `read_served`, `skills/get` and
  `_manifest`, which is the real harvest-and-serve path the issue's done-when asks for. Its tests
  catch what FastMCP accepts after a correction and what stays skipped with today's reason. They
  also catch the byte-for-byte guarantees on disk and in the read, and the at-root cases.
- `KnowledgeBase.refresh()` over a cache an older kb wrote: catches D8's upgrade path.
- `materialise_git` / `materialise_webdav`: catches that an upstream `.mcp-kb-corrections.json`
  never lands, on either backend.

**Interfaces:**
- Consumes: Task 1's `conform.tree`, `conform.REVISION`, `Correction`.
- Produces, in `kubed/mcp_kb/sources/export.py`:
  - `CORRECTIONS_FILE: str = RESERVED + "corrections.json"`;
  - `corrections(root: Path) -> dict[str, Correction]`: the record at `root`, `{}` when it is
    absent or does not parse;
  - `Exports.revision(dest: Path) -> int | None`: the stamp's third line;
  - `exported(dest)` keeps returning `(version, count)`;
  - `complete(dest, version)` also requires `revision(dest) == conform.REVISION`.
- Produces, in `tests/test_corrections.py`, for Task 4: `TREE`, `repo` (a fixture: `TREE`
  committed to a `main` branch as `git+file://`, in `test_git_source.py`'s `origin` style), and
  `_kb(repo, tmp_path) -> KnowledgeBase`, with three plugins each in a library of its own name:
  - `triage` at `lab://<repo>`;
  - `solo` at `lab://<repo>//skills/solo`;
  - `titled` at `lab://<repo>//skills/title-root`.

  The source is `{"name": "lab", "url": f"git+file://{repo.parent}"}`, and the cache is
  `tmp_path / "cache"`.

`TREE`, path to bytes:

```python
TITLE = b"---\nname: Cloud Stolen Credential First Use\ndescription: Triage stolen keys.\n---\n\r\n# Triage\r\n"
VALID = b"---\nname: ok\ndescription: Already valid.\n---\n\nKept exactly.\n"
NESTED = b"---\nname: Template Example\ndescription: A template.\ncreated: 2026-01-01\n---\n"
TREE = {
    "skills/cloud-stolen-credential-first-use/SKILL.md": TITLE,
    "skills/dated/SKILL.md": b"---\nname: dated\ndescription: Dated.\nverified: 2026-07-26\n---\n\nBody.\n",
    "skills/ok/SKILL.md": VALID,
    "skills/ok/examples/t/SKILL.md": NESTED,
    "skills/MFA Deepdive/SKILL.md": b"---\nname: MFA Deepdive\ndescription: D.\n---\n",
    "skills/nan/SKILL.md": b"---\nname: nan\ndescription: D.\nscore: .nan\n---\n",
    "skills/keyed/SKILL.md": b"---\nname: Keyed Skill\ndescription: D.\n1: one\n---\n",
    "skills/both/SKILL.md": b"---\nname: Both Broken\ndescription: D.\nverified: 2026-07-26\nscore: .nan\n---\n",
    "skills/solo/SKILL.md": b"---\nname: solo-skill\ndescription: D.\n---\n",
    "skills/title-root/SKILL.md": b"---\nname: Title Root\ndescription: D.\n---\n",
}
```

- [ ] **Step 1: Write the `ensure` tests** in `tests/test_exports.py`

```python
def _named(name):
    def build(tmp):
        (tmp / "s" / "a-b").mkdir(parents=True)
        (tmp / "s" / "a-b" / "SKILL.md").write_bytes(
            f"---\nname: {name}\ndescription: D.\n---\n".encode()
        )
    return build


def test_an_export_is_corrected_and_its_record_counted(tmp_path):
    root = _exports(tmp_path).ensure(V, _named("A B"))
    assert json.loads((root / CORRECTIONS_FILE).read_text()) == {
        "s/a-b": {"name": {"from": "A B", "to": "a-b"}}
    }
    assert (root / STAMP).read_text().splitlines() == [V, "2", str(REVISION)]


def test_an_export_with_nothing_to_correct_has_no_record(tmp_path):
    root = _exports(tmp_path).ensure(V, _named("a-b"))
    assert not (root / CORRECTIONS_FILE).exists()
    assert (root / STAMP).read_text().splitlines() == [V, "1", str(REVISION)]


@pytest.mark.parametrize("stamp", [f"{V}\n1\n", f"{V}\n1\n{REVISION - 1}\n"])
def test_an_export_of_another_revision_is_rebuilt_beside_it(tmp_path, stamp):
    exports = _exports(tmp_path)
    root = exports.ensure(V, _build("first"))
    (root / STAMP).write_text(stamp)  # what v0.1.x, or an older corrector, wrote
    assert exports.ensure(V, _build("second")) == tmp_path / f"{V}.1"
    assert (root / "skills" / "SKILL.md").read_text() == "first", "the old tree stands"
```

- [ ] **Step 2: Write the serving tests** in a new `tests/test_corrections.py`
  (`pytestmark = pytest.mark.unit`), with `TREE`, `repo` and `_kb` as above. Import `read_served`
  from `tests.conftest`, and `_health` and `_skipped` from `tests.test_skipped`. All three plugins
  share one fetch, whose key is
  `next(p.fetch.key for p in kb.snapshot.plugins if p.id == "triage")`.

`test_a_git_skill_is_served_corrected_and_a_valid_one_byte_for_byte`:
- `read_served(kb, "skill://triage/cloud-stolen-credential-first-use/SKILL.md")` starts with
  `"---\nname: cloud-stolen-credential-first-use\ndescription: Triage stolen keys.\n---\n"`.
- `"verified: '2026-07-26'"` is in `read_served(kb, "skill://triage/dated/SKILL.md")`.
- With `tree = kb.served_tree(<the triage fetch key>)`:
  - `(tree / "skills/ok/SKILL.md").read_bytes() == VALID`;
  - `read_served(kb, "skill://triage/ok/SKILL.md") == VALID.decode()`;
  - `(tree / "skills/ok/examples/t/SKILL.md").read_bytes() == NESTED`.
- `read_served` is None at `skill://triage/<f>/SKILL.md` for each `f` of `"MFA Deepdive"`, `nan`,
  `keyed`, `both` and `solo`.
- `_skipped(await _health(kb), "triage")` has:
  - `"skills/MFA Deepdive"` with a reason containing `"breaks the Agent Skills naming rule"`;
  - `"skills/solo"` with exactly `"name 'solo-skill' differs from its directory 'solo'"`.

`test_a_plugin_that_is_one_skill_keeps_a_valid_name_and_corrects_a_broken_one`:
- `read_served(kb, "skill://solo/solo-skill/SKILL.md") == TREE["skills/solo/SKILL.md"].decode()`.
- `read_served(kb, "skill://titled/title-root/SKILL.md")` starts with `"---\nname: title-root\n"`.

`test_the_manifest_the_entry_and_the_read_agree_on_a_corrected_skill`: as
`tests/test_skills_extension.py::test_the_manifest_the_entry_and_the_read_are_one_set_of_bytes`
does, over `skill://triage/cloud-stolen-credential-first-use`. Reuse that file's `request` and
`_sha`. Assert:
- `entry["frontmatter"]["name"] == "cloud-stolen-credential-first-use"`;
- `manifest["skill"]` is the same name;
- for `SKILL.md`, the digest, `_sha(text)` and the manifest's `hash` are equal.

`test_an_export_from_before_the_corrector_is_rebuilt_by_the_first_pass` (D8, Review Focus 2):
1. Build `kb` once, and take `old = kb.served_tree(key)`.
2. Make `old` what v0.1.x wrote:
   - `TITLE` back at `skills/cloud-stolen-credential-first-use/SKILL.md`;
   - `old / CORRECTIONS_FILE` deleted;
   - `old / COMMIT_FILE` rewritten as `f"{commit}\n{count}\n"`, `count` being the files now in
     `old`.
3. Build a new `KnowledgeBase` over the same config and cache. Assert the skill reads None (boot
   reused the index's tree, as SRC-37 says).
4. Call `kb.refresh()`. Assert `kb.served_tree(key) == old.with_name(f"{commit}.1")`, and that the
   skill reads corrected.

- [ ] **Step 3: Write the backend tests**

In `tests/test_webdav_source.py`,
`test_a_webdav_export_is_corrected_and_an_upstream_record_never_lands`:
- Upstream writes:
  - `webdav.write("skills/a-b/SKILL.md", "---\nname: A B\ndescription: D.\n---\n")`;
  - `webdav.write(".mcp-kb-corrections.json", '{"forged": {}}')`.
- After `materialise_webdav`, the record at the root reads
  `{"skills/a-b": {"name": {"from": "A B", "to": "a-b"}}}`, with no `forged` key.

In `tests/test_git_source.py`, `test_an_upstream_corrections_record_is_left_out_of_the_export`:
- Build the tree with `_tree`, as `test_an_entry_named_like_a_kb_stamp_is_left_out_of_the_export`
  does: a valid `skills/x/SKILL.md` and a root `.mcp-kb-corrections.json` blob.
- After `materialise_git`, `CORRECTIONS_FILE` is not in the export.

In the same file, `test_a_skill_md_at_the_export_root_is_not_corrected`:
- A tree whose root `SKILL.md` is `TITLE`.
- After `materialise_git`, its bytes are `TITLE`.

- [ ] **Step 4: Run them to verify they fail**

Run: `pytest tests/test_exports.py tests/test_corrections.py tests/test_git_source.py tests/test_webdav_source.py -v`
Expected: the new tests FAIL. For example, the Title Case skill reads None, and
`CORRECTIONS_FILE` is not importable.

- [ ] **Step 5: Implement**

In `Exports.ensure`, inside the existing `try`, after `build(tmp)`:
1. `record = conform.tree(tmp)`.
2. Write `tmp / CORRECTIONS_FILE` as `json.dumps(record, indent=1, sort_keys=True) + "\n"`, only
   when `record` is not empty.

The stamp after it is D8's three lines. In `fingerprint_git` and `fingerprint_webdav`, right after
the `exported is None` check, raise
`SourceError(f"{fetch.key}: the export predates this server's corrections")` when
`exports.revision(root) != conform.REVISION`.

- [ ] **Step 6: Write the spec rows.** Use the design's "Requirement text" for SKL-6's sentence,
  SKL-66 and SRC-56 without its live part.

- [ ] **Step 7: Run the tests, then the checks, then commit**

Run: `pytest tests/test_exports.py tests/test_corrections.py tests/test_git_source.py tests/test_webdav_source.py tests/test_refresh.py -v`, then `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb/sources docs/superpowers/specs tests
git commit -S -m "feat(sources): correct every git and WebDAV export, and rebuild one an older kb wrote (#160)"
```

---

### Task 3: A live download is corrected before it lands (D2, D7)

**Files:**
- Modify: `kubed/mcp_kb/sources/webdav.py:181-203` (`download`)
- Modify: `kubed/mcp_kb/sources/export.py` (add `record_correction`)
- Modify: `docs/superpowers/specs/config-and-sources.md` (append SRC-56's live part)
- Modify: `docs/superpowers/specs/skills.md` (SKL-37's sentence)
- Test: `tests/test_live.py`

**Seams:**
- A live read through the app (`read_served`) after `landed()`: catches that a re-introduced broken
  name is served corrected, by the request after the pass.
- The record on disk at `knowledge_base.served_tree(KEY) / CORRECTIONS_FILE`, which SRC-56 makes
  part of the contract: catches the row replaced, then dropped, and the file deleted once empty.
  `/health` shows a live correction only from the next refresh (SKL-67), so it is not this seam.

**Interfaces:**
- Consumes: `conform.applies`, `conform.correct`, `CORRECTIONS_FILE`, `corrections`, `workspace`.
- Produces: `record_correction(root: Path, folder: str, row: Correction | None) -> None` in
  `sources/export.py`. It sets or pops `folder`, writes through `tempfile.mkstemp` in
  `workspace(root.parent)` and `replace`, and unlinks the record once it is empty.

- [ ] **Step 1: Write the live tests** in `tests/test_live.py`, beside
  `test_an_edit_upstream_is_visible_on_the_next_read_without_a_refresh`

```python
BROKEN = "---\nname: X Edited Upstream\ndescription: Edited.\n---\n\nedited in nextcloud, and longer\n"


def test_a_live_edit_that_breaks_the_name_is_served_corrected(webdav, tmp_path):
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


def test_a_live_fix_upstream_drops_its_row(webdav, tmp_path):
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
```

- [ ] **Step 2: Run them to verify they fail**

Run: `pytest tests/test_live.py -k "breaks_the_name or drops_its_row" -v`
Expected: FAIL. The first reads None, because FastMCP refuses the downloaded name.

- [ ] **Step 3: Implement**

In `download`, between `fs.get_file` and `tmp.replace(target)`, when
`conform.applies(root, PurePosixPath(rel))`:
1. Correct the staged bytes with the folder `PurePosixPath(rel).parent.name`, and write them back
   only when they changed.
2. After the replace, `record_correction(root, PurePosixPath(rel).parent.as_posix(), row)`.

`applies` reads ancestors in `root`, so it needs the export, not the staged file.

- [ ] **Step 4: Write the spec rows.** Use the design's text: SRC-56's live part, and SKL-37's
  sentence.

- [ ] **Step 5: Run the live suite, then the checks, then commit**

Run: `pytest tests/test_live.py -v`, then `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb/sources docs/superpowers/specs tests/test_live.py
git commit -S -m "feat(live): correct a downloaded SKILL.md before it replaces the local copy (#160)"
```

---

### Task 4: `/health` lists each correction, and the log says it once (D9)

**Files:**
- Modify: `kubed/mcp_kb/catalogue/snapshot.py`:
  - in `Snapshot` (`:167-205`), add `corrections`;
  - in `build_snapshot` (`:669-780`), read the records;
  - in `log_changes` (`:989-1003`), log new rows;
  - add a `_corrected` helper beside `_relative`.
- Modify: `kubed/mcp_kb/mcp/skills.py:_narrowed` (`:822-927`)
- Modify: `kubed/mcp_kb/spec/builder.py` (`CORRECTED` beside `SKIPPED` at `:64`, and
  `PLUGIN_STATUS["properties"]["corrected"]` after `"skipped"` at `:207`)
- Modify: `docs/superpowers/specs/skills.md` (the new SKL-67 after SKL-66),
  `docs/superpowers/specs/http-and-tools.md` (HTTP-9's sentence)
- Modify: `wiki/Endpoints.md`, regenerated only
- Test: `tests/test_corrections.py`, `tests/test_openapi.py`

**Seams:**
- `GET /health`'s `components.catalogue.plugins.<id>.corrected`, through the ASGI app: catches the
  rows' shape and paths (`.` at root), and narrowing to served skills. It also catches the key's
  absence when there is nothing to list, and a plugin with no row.
- The log, through `caplog`: catches the exact `INFO` line, said once across a refresh.
- `validate("Health", body)` in `tests/test_openapi.py`: catches a response the published schema
  does not describe.

**Interfaces:**
- Consumes: Task 2's `export.corrections`, `TREE`, `repo` and `_kb`.
- Produces:
  - `Snapshot.corrections: Mapping[str, tuple[dict, ...]] = field(default_factory=dict)`, by plugin
    id: rows for kb-admitted skills, `path` relative to the plugin root;
  - `_corrected(skills: Sequence[Skill], root: Path, fetch_root: Path, record: Mapping[str, dict]) -> list[dict]`
    in `snapshot.py`.

- [ ] **Step 1: Write the `/health` and log tests** in `tests/test_corrections.py`, with
  `validate` imported from `tests.test_openapi`

```python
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
        {"path": "skills/title-root", "name": {"from": "Title Root", "to": "title-root"}},
    ]
    assert "skills/both" in _skipped(health, "triage"), "corrected, then refused for .nan"
    assert health["plugins"]["titled"]["corrected"] == [
        {"path": ".", "name": {"from": "Title Root", "to": "title-root"}}
    ]
    assert "corrected" not in health["plugins"]["solo"]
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
```

In `tests/test_openapi.py`, add `"corrected"` to the `PluginStatus` set in
`test_each_status_documents_every_field_report_can_produce`.

- [ ] **Step 2: Run them to verify they fail**

Run: `pytest tests/test_corrections.py tests/test_openapi.py -v`
Expected: FAIL with `KeyError: 'corrected'`, and the documented-fields set differs.

- [ ] **Step 3: Implement**

`build_snapshot`:
- Reads `corrections(Path(record.root))` once per fetch record whose status is in `SERVABLE`.
- For each admitted plugin, `_corrected(admitted.skills, harvest.root, fetch_root, record)` keeps a
  skill whose folder, relative to `fetch_root` (either spelling, as `_relative`), is a record key.
- Each row is `{"path": _relative(skill.path, root), **row}`, with every `from` and `to` string
  passed through `scrub`.

`_narrowed` writes, for each `ok` plugin, `entry["corrected"]`. It keeps the rows of
`snapshot.corrections[pid]` whose `path` is `_folders(...)[address]` for an address in
`mine & theirs`, from the first library that adds the plugin. It pops the key when none are left,
as it does for `skipped`.

`log_changes`, in the plugins loop: for each row of `now_.get("corrected", ())` not in
`was.get("corrected", ())`, write
`log.info("plugin %s corrects %r: %s", pid, row["path"], said)`. `said` joins with `", "` the
pieces `name '<from>' to '<to>'` (when there is one) and then `<key> '<from>' to '<to>'` for each
value.

`CORRECTED` in `builder.py`:
- An array, its description summarising SKL-67.
- Items require `path`, with optional `name` (an object requiring `from` and `to`) and `values`
  (an array of objects requiring `key`, `from` and `to`), all strings.

- [ ] **Step 4: Write the spec rows**: SKL-67, and HTTP-9's sentence, from the design.

- [ ] **Step 5: Regenerate the wiki's generated pages** on the wiki submodule's `issue-160` branch

Run: `python scripts/generate_wiki.py`, then commit `wiki/Endpoints.md` in the submodule.
Expected: only `Endpoints.md` changes, with the `corrected` property.

- [ ] **Step 6: Run the tests, then the checks and the OpenAPI lint, then commit**

Run: `pytest tests/test_corrections.py tests/test_openapi.py tests/test_skipped.py -v`, then
`ruff check . && pytest && python scripts/generate_wiki.py --check`, then
`python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`
Expected: all pass, and redocly reports no errors.

```bash
git add kubed/mcp_kb docs/superpowers/specs tests wiki
git commit -S -m "feat(health): a plugin's corrected rows, narrowed to what the plugin layer serves (#160)"
```

---

### Task 5: The wiki, AGENTS.md and the changelog (D11)

**Files:**
- Modify: `wiki/Skills.md` (a `### What kb corrects` subsection after the paragraph ending
  "under that plugin's `skipped` in [`/health`](Operations).", `:122-128`)
- Modify: `wiki/Operations.md` (one bullet after the plugin `skipped` bullet at `:62`)
- Modify: `AGENTS.md`:
  - a `⤷ conform.py` row under `kubed/mcp_kb/catalogue/`, after `skills.py`;
  - a "Where code goes" bullet, after "Changing what counts as a skill…".
- Modify: `CHANGELOG.md` (`[Unreleased]` → `### Fixed`, the design's line)

**Seams:** none new. `tests/test_wiki.py` (drift and shadowing) and the full suite cover it.

- [ ] **Step 1: Write `wiki/Skills.md`'s subsection.** It says, in the page's own voice, with the
  Detection-Skills and secskills examples:
  - what kb corrects: a `name` that breaks the rule, served under its folder's name when that
    keeps the rule; YAML dates, served as ISO strings;
  - that a valid `name` is never changed, and that a skill with nothing to correct is served byte
    for byte;
  - what it leaves alone: a skill whose folder name breaks the rule, and a value of NaN,
    infinity or a key that is not a string, are still skipped; a `SKILL.md` inside another
    skill's folder (a template) is one of that skill's files and is never touched;
  - that `file://` sources are never corrected, because kb serves an operator's folder in place
    and never writes into it;
  - that each correction is listed under the plugin's `corrected` in [`/health`](Operations).

- [ ] **Step 2: Write the `wiki/Operations.md` bullet**: "A plugin has `corrected` entries", with
  the `path` and the `name`/`values` from-and-to, and a pointer to
  [Skills](Skills#what-kb-corrects).

- [ ] **Step 3: Write `AGENTS.md`.**
  - The layout row: `⤷ conform.py` is "what kb corrects in a third-party `SKILL.md` it exports —
    `name_for`, `correct`, `tree`, `REVISION` — and the naming rule. Imports no FastMCP".
  - The bullet: "**Correcting a third-party skill** → `catalogue/conform.py`, applied by
    `Exports.ensure` and WebDAV's `download`, never in the harvest or the rewriter: kubed-mcp
    parses a `SKILL.md` off disk when kb adds the plugin, before the rewriter runs. A change to
    what is corrected bumps `conform.REVISION`, which rebuilds every export at its next pass. A
    `file://` tree is never written."

- [ ] **Step 4: Write the changelog line**, exactly as the design gives it.

- [ ] **Step 5 (optional, network): the pinned sources**

Add `test_the_pinned_third_party_sources_serve_corrected` to `tests/test_git_source.py`, in the
style of `test_a_github_source_against_the_real_thing` (`@pytest.mark.integration`, skipped unless
`MCP_KB_NETWORK`). It serves both pinned paths:
- `CDESpace/Detection-Skills` `//skills/triage?ref=790ebc6dbb64469d4aac6cbe7199c56e8bf157bf`
  serves 6 skills;
- `trilwu/secskills` `//secskills-defense/skills?ref=ca53957bcd8e3b83b5d4d190bb3ad008a4f15c84`
  serves 5.

Run it once with `MCP_KB_NETWORK=1 pytest -m integration -k pinned`, and report the counts in the
PR. If the counts differ, report them rather than changing the numbers.

- [ ] **Step 6: Commit the wiki** on the submodule's `issue-160` branch, then run the checks

Run: `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass, the integration test skipped.

```bash
git add AGENTS.md CHANGELOG.md wiki tests/test_git_source.py
git commit -S -m "docs: what kb corrects in a third-party skill, and where /health lists it (#160)"
```
