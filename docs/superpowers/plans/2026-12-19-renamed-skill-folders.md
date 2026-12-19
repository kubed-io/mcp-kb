# Renamed Skill Folders Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use skill://superpowers/subagent-driven-development/SKILL.md (recommended) or skill://superpowers/executing-plans/SKILL.md to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A git or WebDAV skill whose folder breaks the Agent Skills naming rule is served from a
corrected folder in kb's copy. Every upstream path an operator writes still finds it, and
`/health` lists each rename.

**Architecture:**
- `catalogue/conform.py` gains the folder rule. Its `tree` renames folders inside the unpublished
  export, settles collisions per directory, and records `{upstream → served}` (Task 1).
- The record gets one writer, and an unreadable record makes the export rebuild (Task 2).
- One translator, `export.served_path`, carries upstream paths to the served tree. It reaches the
  tree through `plugin_root`, the declared skill folders kb and kubed-mcp read (Task 3), and the
  live pass (Task 4). `SourceLoader.moves` is the one reader, and `FileLoader`'s reads nothing.
- `/health` shows each rename and each collision (Task 5); then the docs and the pinned count
  (Task 6).

**Tech Stack:** Python ≥3.11, PyYAML, pygit2, webdav4, kubed-mcp's plugin layer, pytest, the GitHub
wiki as the `wiki/` submodule.

**Spec:** [2026-12-19-renamed-skill-folders-design.md](2026-12-19-renamed-skill-folders-design.md)
(D1–D11). It changes these living spec rows:
- [skills.md](../specs/skills.md): SKL-6, SKL-66 and SKL-67, and the new SKL-68;
- [config-and-sources.md](../specs/config-and-sources.md): SRC-56, and the new SRC-57.

## Global Constraints

- **Upstream bytes never change.** Only kb's export is renamed or rewritten. A skill with nothing
  to correct, in a folder that keeps the rule, is served byte for byte.
- **`file://` is never touched**: no rename, no correction, no record read. `FileLoader.moves`
  returns `{}` without reading.
- **Names, exactly:**
  - `conform.REVISION = 2`;
  - the temporary sibling for a case-only rename starts `.mcp-kb-rename-`;
  - the collision reasons are D3's two strings;
  - the corrupt-record error is `the export's record of corrections does not read`, prefixed
    `f"{fetch.key}: "` in a fingerprint.
- **Layering.** `catalogue/conform.py` imports only `harvest`, `names`, `yaml` and the standard
  library (`tests/test_boundaries.py`). `catalogue/snapshot.py` may import `sources.export`, as it
  already does.
- **No cache path and no credential** in a `/health` row, a reason, a log line or an error
  (HTTP-11). Upstream strings pass through `config.scrub`.
- **Spec IDs.** SKL-68 and SRC-57 are the only new IDs. Each row's text is the design's
  "Requirement text", word for word. Spec files hold statements only: no dates, no issue numbers.
- **Wiki edits** go on the wiki submodule's `issue-167` branch, never `master`. Commit them there
  before the superproject records the pointer. Generated pages come only from
  `python scripts/generate_wiki.py`.
- **`CHANGELOG.md`:** `[Unreleased]` only, with exactly the design's one `### Fixed` line.
- **Commits** are signed (`git commit -S`) and name `#167`.
- **Live tests** wait for the pass in flight before an edit (`assert knowledge_base.snapshot.live.wait(5)`).
  An edit changes the file's length, because wsgidav's ETag is inode-mtime-size. A test building a
  `KnowledgeBase` over git or WebDAV puts its cache under `tmp_path`.
- **Checks.** Every task passes these, from the repository root with `wiki/` checked out
  (`git submodule update --init wiki`). They are `test.yml`'s lint and suite, plus the wiki drift
  check: `ruff check . && pytest && python scripts/generate_wiki.py --check`. Task 5 also runs
  `lint.yml`'s OpenAPI job:
  `python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`.
- **Failures.** Do not weaken an assertion to make it pass. A failure the design does not explain
  is a finding: stop, and report it with its output. In particular, stop if:
  - kubed-mcp refuses an address whose subdir holds a space (`//skills/MFA Deepdive`);
  - kubed-mcp refuses an entry whose `skills` lists a path that is not in the tree;
  - the plugin layer serves a renamed skill that kb's catalogue does not have, or the reverse
    (the parity guard logs it).

## Review Focus

1. **A `cache: live` edit to a renamed skill that also changes its `name` upstream.** It must
   stay at the served folder with the served name. No upstream-named folder may appear, and no
   unchanged file may be fetched again. Task 4
   (`test_a_live_edit_in_a_renamed_folder_is_served_where_it_is`).
2. **A plugin rooted at the renamed folder itself** (`//skills/MFA Deepdive`). kubed-mcp reaches
   it through `ServedTrees` and kb through `_harvest`, and both must translate. Task 3
   (`test_an_upstream_path_finds_the_folder_it_names_renamed`).
3. **A `plugin.json` that lists a renamed folder outside `skills/`.** kubed-mcp reads
   `plugin.json` off disk, so only the entry carries the served path. Task 3, the same test's
   `listed` plugin.
4. **A record a killed process or a full disk left unreadable.** The export must rebuild at the
   next pass, not serve unrenamed paths for ever. Task 2
   (`test_a_corrupt_record_is_rebuilt_by_the_next_pass`).
5. **A rule-breaking folder whose `SKILL.md` kb can't correct** (CRLF delimiters, a byte-order
   mark, an impossible date). It must not be renamed into a skill whose name then differs. Task 1
   (`test_a_folder_moves_only_when_its_skill_md_will_name_it`).

---

### Task 1: The folder rule and the rename (D1–D4, D11)

**Files:**
- Modify: `kubed/mcp_kb/catalogue/conform.py`:
  - `REVISION`;
  - `name_for`;
  - new `served_folder` and `_derive`;
  - `tree`;
  - the module docstring, whose third paragraph names #167 as the next step.
- Modify: `docs/superpowers/specs/skills.md` (SKL-6, SKL-66, the new SKL-68)
- Test: `tests/test_conform.py`, `tests/test_corrections.py`

**Seams:**
- `conform.correct(raw, folder)` catches the widened name rule and the byte-order-mark pin.
- `conform.served_folder(raw, folder)` catches every branch of the folder rule: derivation, the
  cut to 64, CJK, a non-string name, and the files `correct` cannot read.
- `conform.tree(root)` catches:
  - the rename on disk, case-only included;
  - the files moving with their folder;
  - both kinds of collision;
  - the record rows.
- A `KnowledgeBase` over a `git+file://` repository, read through `read_served` and `/health`,
  catches that a renamed skill serves through kubed-mcp, its files with it. It also catches the
  cross-directory clash going to SKL-6's existing skip.
- `REVISION` 2 rebuilding a revision-1 export is already covered by
  `tests/test_exports.py::test_an_export_of_another_revision_is_rebuilt_beside_it`
  (`REVISION - 1`). Add no test.

**Interfaces:**
- Produces, in `catalogue/conform.py`:
  - `REVISION = 2`;
  - `name_for(name: object, folder: str) -> str | None` (D1);
  - `served_folder(raw: bytes, folder: str) -> str | None` (D2);
  - `tree(root: Path) -> dict[str, Correction]` (D3), whose rows may now hold
    `"folder": {"from": str, "to": str}` (export-root-relative paths) or be exactly
    `{"skipped": str}`.

- [ ] **Step 1: Rework and extend the `correct` tests** in `tests/test_conform.py`
  - In `test_what_is_not_corrected_is_left_byte_for_byte`, remove the
    `name: other` / `"x"` case (# valid, not its folder). Keep the `MFA Deepdive` case:
    `correct` never derives.
  - Add a byte-order-mark case:
    `(b"\xef\xbb\xbf---\nname: Title Case\ndescription: D.\n---\nB\n", "title-case")`.

```python
def test_a_valid_name_that_differs_from_its_folder_becomes_the_folder():
    raw = b"---\nname: other\ndescription: D.\n---\nB\r\n"
    assert conform.correct(raw, "x") == (
        b"---\nname: x\ndescription: D.\n---\nB\r\n",
        {"name": {"from": "other", "to": "x"}},
    )
```

- [ ] **Step 2: Write the `served_folder` tests**

```python
def _skill(name_line: str) -> bytes:
    return f"---\n{name_line}description: D.\n---\nB\n".encode()


@pytest.mark.parametrize(
    ("raw", "folder", "served"),
    [
        (_skill("name: MFA Deepdive\n"), "MFA Deepdive", "mfa-deepdive"),
        (_skill("name: Anything\n"), "ok", "ok"),                         # folder keeps the rule
        (_skill(""), "Kerberoasting Triage", "kerberoasting-triage"),       # absent: the folder
        (_skill("name:\n"), "Kerberoasting Triage", None),                  # null: not a string
        (_skill("name: c2-beacon\n"), "C2 Beacon Investigation", "c2-beacon"),
        (_skill("name: '  Inbox  Rule--Abuse__Triage!! '\n"), "X Y", "inbox-rule-abuse-triage"),
        (_skill(f"name: {'A' * 63} Bee\n"), "X Y", "a" * 63),                # cut, no "-" last
        (_skill("name: 日本語\n"), "日本語", None),                           # nothing left
        (_skill("name: 日本語\n"), "Foo Bar", None),                          # from name, not folder
        (_skill("name: ''\n"), "Foo Bar", None),
        (_skill("name: 123\n"), "Foo Bar", None),                           # not a string
        (b"---\r\nname: MFA Deepdive\r\n---\r\nB\r\n", "MFA Deepdive", None),  # CRLF
        (b"\xef\xbb\xbf" + _skill("name: MFA Deepdive\n"), "MFA Deepdive", None),  # BOM
        (b"# Just a body\n", "Foo Bar", None),                              # no frontmatter
        (_skill("name: Foo\nverified: 2026-02-30\n"), "Foo Bar", None),   # would not carry it
    ],
)
def test_a_folder_moves_only_when_its_skill_md_will_name_it(raw, folder, served):
    assert conform.served_folder(raw, folder) == served
```

- [ ] **Step 3: Write the `tree` tests**

```python
DEEP = b"---\nname: MFA Deepdive\ndescription: D.\n---\n\nSee references/a.md\n"


def _write(root, files):
    for rel, raw in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(raw)


def test_a_tree_serves_a_folder_that_breaks_the_rule_under_the_name_it_derives(tmp_path):
    _write(tmp_path, {
        "skills/MFA Deepdive/SKILL.md": DEEP,
        "skills/MFA Deepdive/references/a.md": b"ref\n",
        "skills/Kerberoasting/SKILL.md": b"---\ndescription: D.\n---\n",   # case-only
        "skills/日本語/SKILL.md": "---\nname: 日本語\ndescription: D.\n---\n".encode(),
    })
    assert conform.tree(tmp_path) == {
        "skills/kerberoasting": {
            "folder": {"from": "skills/Kerberoasting", "to": "skills/kerberoasting"}
        },
        "skills/mfa-deepdive": {
            "folder": {"from": "skills/MFA Deepdive", "to": "skills/mfa-deepdive"},
            "name": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
        },
    }
    skills = tmp_path / "skills"
    assert sorted(p.name for p in skills.iterdir()) == ["kerberoasting", "mfa-deepdive", "日本語"]
    assert (skills / "mfa-deepdive/SKILL.md").read_bytes() == DEEP.replace(
        b"name: MFA Deepdive", b"name: mfa-deepdive"
    )
    assert (skills / "mfa-deepdive/references/a.md").read_bytes() == b"ref\n"
    assert (skills / "kerberoasting/SKILL.md").read_bytes() == b"---\ndescription: D.\n---\n"


def test_a_derived_folder_already_taken_in_its_directory_is_left_and_recorded(tmp_path):
    named = "---\nname: {}\ndescription: D.\n---\n"
    files = {
        "skills/mfa-deepdive/SKILL.md": named.format("mfa-deepdive").encode(),
        "skills/MFA Deepdive/SKILL.md": DEEP,
        "skills/A B/SKILL.md": named.format("Twin").encode(),
        "skills/C D/SKILL.md": named.format("twin").encode(),
        "skills/Notes/SKILL.md": named.format("notes").encode(),
        "skills/notes": b"a plain file\n",
    }
    _write(tmp_path, files)
    assert conform.tree(tmp_path) == {
        "skills/MFA Deepdive": {
            "skipped": "folder 'MFA Deepdive' corrects to 'mfa-deepdive', which is already there"
        },
        "skills/twin": {
            "folder": {"from": "skills/A B", "to": "skills/twin"},
            "name": {"from": "Twin", "to": "twin"},
        },
        "skills/C D": {
            "skipped": "folder 'C D' corrects to 'twin', which folder 'A B' corrects to"
        },
        "skills/Notes": {
            "skipped": "folder 'Notes' corrects to 'notes', which is already there"
        },
    }
    for rel in ("skills/mfa-deepdive/SKILL.md", "skills/MFA Deepdive/SKILL.md",
                "skills/C D/SKILL.md", "skills/Notes/SKILL.md", "skills/notes"):
        assert (tmp_path / rel).read_bytes() == files[rel], rel
```

- [ ] **Step 4: Rework the serving tests** in `tests/test_corrections.py`

Add to `TREE`:

```python
DEEP = b"---\nname: MFA Deepdive\ndescription: Deep.\n---\n\nSee references/notes.md\n"
# in TREE, replacing the old "skills/MFA Deepdive/SKILL.md" entry:
    "skills/MFA Deepdive/SKILL.md": DEEP,
    "skills/MFA Deepdive/references/notes.md": b"notes\n",
    "skills/O K/SKILL.md": b"---\nname: OK\ndescription: D.\n---\n",
    "skills/日本語/SKILL.md": "---\nname: 日本語\ndescription: D.\n---\n".encode(),
    "extra/mfa-deepdive/SKILL.md": b"---\nname: mfa-deepdive\ndescription: Another.\n---\n",
```

In `_kb`, the `triage` plugin gains `"skills": ["./extra"]`.

`test_a_git_skill_is_served_corrected_and_a_valid_one_byte_for_byte` changes in four ways:
- The None loop is over `("nan", "keyed", "both", "bad-date")`.
- `read_served(kb, "skill://triage/solo/SKILL.md")` and
  `read_served(kb, "skill://solo/solo/SKILL.md")` both start with `"---\nname: solo\n"`.
- The `skills/MFA Deepdive` and `skills/solo` skip assertions go.
- `"skills/bad-date" in skipped` stays.

New `test_a_folder_that_breaks_the_rule_is_served_under_the_name_it_derives`:
- `read_served(kb, "skill://triage/mfa-deepdive/SKILL.md") == DEEP.decode().replace("name: MFA Deepdive", "name: mfa-deepdive")`;
- `read_served(kb, "skill://triage/mfa-deepdive/references/notes.md") == "notes\n"`;
- with `tree = kb.served_tree(_key(kb))`: `not (tree / "skills/MFA Deepdive").exists()` and
  `(tree / "skills/O K/SKILL.md").is_file()`;
- `read_served(kb, "skill://triage/ok/SKILL.md") == VALID.decode()`: the entry already there
  keeps its name;
- `skipped = _skipped(await _health(kb), "triage")` has:
  - `"breaks the Agent Skills naming rule"` in `skipped["skills/日本語"]`;
  - `"skills/O K"` (its reason is Task 5's);
  - `skipped["extra/mfa-deepdive"] == "mfa-deepdive is already served by skills/mfa-deepdive"`:
    the cross-directory clash, as SKL-6 skips it today.

`test_health_lists_each_correction_of_a_served_skill` changes in two ways:
- The `triage` list gains, in path order,
  `{"path": "skills/mfa-deepdive", "name": {"from": "MFA Deepdive", "to": "mfa-deepdive"}}` and
  `{"path": "skills/solo", "name": {"from": "solo-skill", "to": "solo"}}`.
- `"corrected" not in health["plugins"]["solo"]` becomes
  `health["plugins"]["solo"]["corrected"] == [{"path": ".", "name": {"from": "solo-skill", "to": "solo"}}]`.

- [ ] **Step 5: Run them to verify they fail**

Run: `pytest tests/test_conform.py tests/test_corrections.py -v`
Expected: FAIL. `served_folder` does not exist, `name: other` is left as it is, and
`skill://triage/mfa-deepdive/SKILL.md` reads None.

- [ ] **Step 6: Implement**
  - `name_for`: D1.
  - `served_folder`: D2. Read the frontmatter as `correct` reads it, through one private helper
    both use. Check the last None case by calling `correct(raw, derived)`.
  - `_derive(text: str) -> str`: the four steps of D2.
  - `tree`: D3's steps in order.

  The rename never leaves `root`, and a target is compared against `iterdir()` names exactly.

- [ ] **Step 7: Write the spec rows**: SKL-6, SKL-66's first bullet and its byte-order-mark line,
  and SKL-68, from the design.

- [ ] **Step 8: Run the tests, then the checks, then commit**

Run: `pytest tests/test_conform.py tests/test_corrections.py tests/test_exports.py tests/test_boundaries.py -v`, then
`ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb/catalogue/conform.py docs/superpowers/specs/skills.md tests/test_conform.py tests/test_corrections.py
git commit -S -m "feat(conform): serve a skill whose folder breaks the naming rule from a derived folder (#167)"
```

---

### Task 2: One writer for the record, and a corrupt one rebuilds (D5)

**Files:**
- Modify: `kubed/mcp_kb/sources/export.py` (`read_record`, `write_record`, `corrections`,
  `record_correction`, `Exports.ensure`, `Exports.complete`)
- Modify: `kubed/mcp_kb/sources/git.py:98-99`, `kubed/mcp_kb/sources/webdav.py:176-177` (the
  fingerprints)
- Modify: `docs/superpowers/specs/config-and-sources.md` (SRC-56, replaced whole)
- Test: `tests/test_exports.py`, `tests/test_corrections.py`, `tests/test_webdav_source.py`

**Seams:**
- `Exports.ensure` / `Exports.complete` catch a corrupt record making the export incomplete and
  rebuilt beside it.
- `record_correction` on disk catches the merge that keeps a renamed folder, and the refusal of a
  corrupt record with the file untouched.
- `KnowledgeBase.refresh()` over git catches the fingerprint making a corrupt record "moved", the
  real upgrade-and-repair path.
- `fingerprint_webdav` catches its own refusal. It is a separate code path.

**Interfaces:**
- Produces, in `sources/export.py`:
  - `read_record(root: Path) -> dict[str, dict] | None`;
  - `write_record(root: Path, record: Mapping[str, dict]) -> None`;
  - `corrections(root) -> dict[str, Correction]`, unchanged in meaning;
  - `record_correction(root, folder, row) -> None`, which raises `SourceError` for a corrupt
    record;
  - `Exports.complete(dest, version)`, which also requires `read_record(dest) is not None`.

- [ ] **Step 1: Write the tests**

In `tests/test_exports.py`:

```python
def test_a_corrupt_corrections_record_makes_the_export_incomplete(tmp_path):
    exports = _exports(tmp_path)
    root = exports.ensure(V, _named("A B"))
    (root / CORRECTIONS_FILE).write_text("{not json")
    assert not exports.complete(root, V)
    assert exports.ensure(V, _named("A B")) == tmp_path / f"{V}.1"


def test_the_live_writer_keeps_a_renamed_folder_and_refuses_a_corrupt_record(tmp_path):
    root = _exports(tmp_path).ensure(V, _named("a-b"))
    moved = {"from": "s/A B", "to": "s/a-b"}
    write_record(root, {"s/a-b": {"folder": moved, "name": {"from": "A B", "to": "a-b"}}})

    record_correction(root, "s/a-b", None)
    assert read_record(root) == {"s/a-b": {"folder": moved}}
    record_correction(root, "s/a-b", {"name": {"from": "Edited", "to": "a-b"}})
    assert read_record(root) == {
        "s/a-b": {"folder": moved, "name": {"from": "Edited", "to": "a-b"}}
    }

    (root / CORRECTIONS_FILE).write_text("[]")
    with pytest.raises(SourceError, match="does not read"):
        record_correction(root, "s/a-b", None)
    assert (root / CORRECTIONS_FILE).read_text() == "[]"
```

In `tests/test_corrections.py`, `test_a_corrupt_record_is_rebuilt_by_the_next_pass`, shaped like
`test_an_export_from_before_the_corrector_is_rebuilt_by_the_first_pass`:
1. Build `kb`, and take `old = kb.served_tree(key)` and `commit` as that test does.
2. Write `old / CORRECTIONS_FILE` as `"{"`. The file count does not move.
3. Build a new `_kb` over the same cache, and assert `kb.served_tree(key) == old`: boot reuses the
   index's tree (SRC-37).
4. Call `kb.refresh()`. Its fingerprint of the fetch raises, so the fetch has moved.
5. Assert `kb.served_tree(key) == old.with_name(f"{commit}.1")`, that
   `read_record(kb.served_tree(key))` is not None, and that
   `read_served(kb, "skill://triage/mfa-deepdive/SKILL.md")` is not None.

In `tests/test_webdav_source.py`, `test_a_webdav_export_with_a_corrupt_record_cannot_be_fingerprinted`:
1. Upstream: `webdav.write("skills/a-b/SKILL.md", "---\nname: A B\ndescription: D.\n---\n")`.
2. After `materialise_webdav`, write `root / CORRECTIONS_FILE` as `"{"`.
3. `fingerprint_webdav(...)` raises `SourceError` matching `"does not read"`.

- [ ] **Step 2: Run them to verify they fail**

Run: `pytest tests/test_exports.py tests/test_corrections.py tests/test_webdav_source.py -k "corrupt or renamed_folder" -v`
Expected: FAIL. `read_record` is not importable, and a corrupt record is still complete.

- [ ] **Step 3: Implement.** Follow D5:
  - `ensure` writes through `write_record(tmp, record)`;
  - `record_correction` reads with `read_record` and writes with `write_record`;
  - each fingerprint raises right after its revision check.

- [ ] **Step 4: Write SRC-56** from the design, replacing the row whole.

- [ ] **Step 5: Run the tests, then the checks, then commit**

Run: `pytest tests/test_exports.py tests/test_corrections.py tests/test_webdav_source.py tests/test_git_source.py tests/test_live.py -v`, then
`ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb/sources docs/superpowers/specs/config-and-sources.md tests
git commit -S -m "feat(export): one writer for the corrections record, and an unreadable one rebuilds (#167)"
```

---

### Task 3: Upstream paths find a renamed folder (D6, D7, D9)

**Files:**
- Modify: `kubed/mcp_kb/sources/export.py` (`folder_map`, `served_path`)
- Modify: `kubed/mcp_kb/sources/__init__.py`:
  - `SourceLoader.moves`, and `FileLoader.moves`;
  - `materialise`;
  - `ServedTrees`;
  - `plugin_root`.
- Modify: `kubed/mcp_kb/server.py`:
  - `:242` and `:318` pass `moves`;
  - `_harvest` passes `moves` to `with_manifest`;
  - new `served_moves`.
- Modify: `kubed/mcp_kb/app.py:77-80` (`ServedTrees(..., knowledge_base.served_moves)`)
- Modify: `kubed/mcp_kb/plugins/__init__.py` (`Plugin.moved_skills: tuple[str, ...] = ()`)
- Modify: `kubed/mcp_kb/catalogue/snapshot.py` (`with_manifest`, and the new `_served_skill`)
- Modify: `kubed/mcp_kb/mcp/skills.py:669`, `:736` (pass `moves`), and `entry_for` (`:279-293`)
- Modify: `docs/superpowers/specs/config-and-sources.md` (the new SRC-57 after SRC-56)
- Test: `tests/test_exports.py`, `tests/test_corrections.py`, `tests/test_served_trees.py`

**Seams:**
- `served_path` and `folder_map` are pure. Their tests catch whole-segment matching and the
  shape guard.
- A `KnowledgeBase` over `git+file://`, read through `read_served` and `/health`, is the real
  path that both kb and kubed-mcp read. It catches each of `//subdir`, a `plugin.json` `skills`
  path and a config `skills:` path finding the renamed folder.
- The same seam over `file://` catches that an operator's record is never read for translation.
- `tests/test_served_trees.py`'s existing tests cover `plugin_root` and `ServedTrees` once their
  calls pass `moves` (`{}`, or `knowledge_base.served_moves`). Add no test there.

**Interfaces:**
- Consumes: Task 2's `read_record`.
- Produces:
  - `export.folder_map(root: Path) -> dict[str, str]`;
  - `export.served_path(moves: Mapping[str, str], rel: str) -> str`;
  - `SourceLoader.moves(self, fetch_root: Path) -> dict[str, str]`;
  - `plugin_root(fetch_root: Path, subdir: str, moves: Mapping[str, str]) -> Path | None`, its
    third argument required;
  - `ServedTrees(schemes, served, moves: Callable[[str], Mapping[str, str]])`;
  - `KnowledgeBase.served_moves(key: str) -> dict[str, str]`;
  - `with_manifest(plugin, root, moves: Mapping[str, str] | None = None)`;
  - `Plugin.moved_skills`.

- [ ] **Step 1: Write the translator tests** in `tests/test_exports.py`

```python
def test_a_served_path_is_translated_on_whole_segments():
    moves = {"skills/MFA Deepdive": "skills/mfa-deepdive"}
    assert served_path(moves, "skills/MFA Deepdive") == "skills/mfa-deepdive"
    assert served_path(moves, "skills/MFA Deepdive/references/a.md") == (
        "skills/mfa-deepdive/references/a.md"
    )
    assert served_path(moves, "skills/MFA Deepdive2/a.md") == "skills/MFA Deepdive2/a.md"
    assert served_path(moves, "skills") == "skills"
    assert served_path({}, "x/y") == "x/y"


def test_a_folder_map_keeps_only_a_rename_within_one_directory(tmp_path):
    root = _exports(tmp_path).ensure(V, _named("a-b"))
    write_record(root, {
        "s/a-b": {"folder": {"from": "s/A B", "to": "s/a-b"}},
        "x": {"folder": {"from": "../x", "to": "x"}},
        "y/z": {"folder": {"from": "w/Z", "to": "y/z"}},
        "q": {"folder": "q"},
    })
    assert folder_map(root) == {"s/A B": "s/a-b"}
```

- [ ] **Step 2: Write the serving tests** in `tests/test_corrections.py`

Add to `TREE`:

```python
    "pkg/.claude-plugin/plugin.json": b'{"name": "listed", "skills": ["./extra/C2 Beacon Investigation"]}',
    "pkg/extra/C2 Beacon Investigation/SKILL.md": b"---\nname: C2 Beacon Investigation\ndescription: D.\n---\n",
    "other/Lateral Movement Investigation/SKILL.md": b"---\nname: Lateral Movement Investigation\ndescription: D.\n---\n",
```

Add to `_kb`'s plugins, each the main plugin of a library of its name:
- `{"name": "deep", "source": f"lab://{repo.name}//skills/MFA Deepdive", "skills": ["."]}`;
- `{"name": "listed", "source": f"lab://{repo.name}//pkg"}`;
- `{"name": "picked", "source": f"lab://{repo.name}//other", "skills": ["./Lateral Movement Investigation"]}`.

`test_an_upstream_path_finds_the_folder_it_names_renamed`:
- `read_served(kb, "skill://deep/mfa-deepdive/SKILL.md")` starts with `"---\nname: mfa-deepdive\n"`,
  and `read_served(kb, "skill://deep/mfa-deepdive/references/notes.md") == "notes\n"`;
- `read_served(kb, "skill://listed/c2-beacon-investigation/SKILL.md")` starts with
  `"---\nname: c2-beacon-investigation\n"`;
- `read_served(kb, "skill://picked/lateral-movement-investigation/SKILL.md")` starts with
  `"---\nname: lateral-movement-investigation\n"`;
- with `health = await _health(kb)`, for each of `deep`, `listed` and `picked`:
  `health["plugins"][pid]["status"] == "ok"`, `health["plugins"][pid]["skills"] == 1`, and
  `"skipped" not in health["plugins"][pid]`.

Extend `test_a_file_folders_record_is_the_operators_and_never_read` with a second plugin:
- In the record, add `"skills/real": {"folder": {"from": "skills/Up", "to": "skills/real"}}`, and
  create `root / "skills/real/SKILL.md"` named `real`.
- Add a plugin `up` at `file://{root}//skills/Up`, in a library of its own.
- Assert `(await _health(kb))["plugins"]["up"]["status"] == "failed"`, and that its `error` starts
  with `"skills/Up is not a directory in"`.

- [ ] **Step 3: Run them to verify they fail**

Run: `pytest tests/test_exports.py tests/test_corrections.py -v`
Expected: FAIL. `served_path` is not importable, and `deep` fails with
`skills/MFA Deepdive is not a directory in …`.

- [ ] **Step 4: Implement.** Follow D6 and D7.
  - Update every `plugin_root` and `ServedTrees` call to pass `moves`, including those in
    `tests/test_served_trees.py`.
  - `_served_skill` sits beside `with_manifest`. `with_manifest` sets `moved_skills` on the
    completed plugin only when one changed.
  - `entry_for` appends each moved path once, and drops `strict` when it does.

- [ ] **Step 5: Write SRC-57** from the design.

- [ ] **Step 6: Run the tests, then the checks, then commit**

Run: `pytest tests/test_exports.py tests/test_corrections.py tests/test_served_trees.py tests/test_plugins.py tests/test_harvest.py tests/test_parity.py -v`, then
`ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb docs/superpowers/specs/config-and-sources.md tests
git commit -S -m "feat(sources): a //subdir or a declared skills path finds a renamed folder (#167)"
```

---

### Task 4: The live pass writes into the renamed folder (D8)

**Files:**
- Modify: `kubed/mcp_kb/sources/live.py` (`_Live.moves`, `Revalidator.__init__`, `_price:255-265`)
- Modify: `kubed/mcp_kb/sources/webdav.py:187-228` (`download`'s `to`)
- Modify: `tests/test_live.py:1012`, `:1065`: the patched `download` fakes accept `to`
- Test: `tests/test_live.py`

**Seams:**
- A live read through the app (`read_served`) after `landed()`. It catches the edit being served
  at the renamed address, with the name corrected to the served folder.
- The export on disk and `snapshot.stats(KEY)["fetched"]`. They catch that no upstream-named
  folder is created and no unchanged file is fetched again: the `_price` translation.
- The record on disk keeps the `folder` entry.

**Interfaces:**
- Consumes: Task 3's `folder_map` and `served_path`; Task 2's `record_correction`.
- Produces: `download(fetch: Fetch, root: Path, rel: str, fs: WebdavFileSystem, *, to: str | None = None) -> None`,
  where `to` defaults to `rel`.

- [ ] **Step 1: Write the live test** in `tests/test_live.py`, beside
  `test_a_live_edit_that_breaks_the_name_is_served_corrected`

```python
DEEP = "---\nname: MFA Deepdive\ndescription: Deep.\n---\n\nfirst\n"
RENAMED = "skill://notes/mfa-deepdive/SKILL.md"


def test_a_live_edit_in_a_renamed_folder_is_served_where_it_is(webdav, tmp_path):
    webdav.write("skills/MFA Deepdive/SKILL.md", DEEP)
    webdav.write("skills/MFA Deepdive/notes.md", "kept\n")
    knowledge_base = _knowledge_base(webdav, tmp_path)
    assert read_served(knowledge_base, RENAMED).startswith("---\nname: mfa-deepdive\n")
    assert knowledge_base.snapshot.live.wait(5)

    webdav.write(
        "skills/MFA Deepdive/SKILL.md",
        DEEP.replace("MFA Deepdive", "MFA Deep Dive").replace("first", "edited upstream, and longer"),
    )
    landed(knowledge_base)

    text = read_served(knowledge_base, RENAMED)
    assert text.startswith("---\nname: mfa-deepdive\n") and "edited upstream, and longer" in text
    tree = knowledge_base.served_tree(KEY)
    assert not (tree / "skills/MFA Deepdive").exists()
    assert knowledge_base.snapshot.stats(KEY)["fetched"] == 1, "nothing unchanged was fetched"
    assert json.loads((tree / CORRECTIONS_FILE).read_text())["skills/mfa-deepdive"] == {
        "folder": {"from": "skills/MFA Deepdive", "to": "skills/mfa-deepdive"},
        "name": {"from": "MFA Deep Dive", "to": "mfa-deepdive"},
    }
```

- [ ] **Step 2: Run it to verify it fails**

Run: `pytest tests/test_live.py -k renamed_folder -v`
Expected: FAIL. `skills/MFA Deepdive` is recreated, and `fetched` is above 1.

- [ ] **Step 3: Implement.** Follow D8. Update the two `download` fakes to take `to=None`.

- [ ] **Step 4: Run the live suite, then the checks, then commit**

Run: `pytest tests/test_live.py tests/test_webdav_source.py -v`, then
`ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass.

```bash
git add kubed/mcp_kb/sources tests/test_live.py
git commit -S -m "feat(live): revalidate a renamed skill folder where it is served (#167)"
```

---

### Task 5: `/health` shows each rename and each collision (D10)

**Files:**
- Modify: `kubed/mcp_kb/catalogue/snapshot.py`:
  - `build_snapshot`: read `records` before `admitted`, and pass `refused`;
  - `_admit(harvested, refused)`, and the new `_refused(record, root, fetch_root)`;
  - `_corrected`: add `folder`;
  - `_said`: the folder first.
- Modify: `kubed/mcp_kb/mcp/skills.py:842-849` (the tidy)
- Modify: `kubed/mcp_kb/spec/builder.py` (`CORRECTED` items gain `folder`, an object requiring the
  strings `from` and `to`)
- Modify: `docs/superpowers/specs/skills.md` (SKL-67)
- Modify: `wiki/Endpoints.md`, regenerated only
- Test: `tests/test_corrections.py`

**Seams:**
- `GET /health`'s `components.catalogue.plugins.<id>` through the ASGI app. It catches the
  `folder` names, `.` for a plugin rooted at the skill, and a collision's reason on its `skipped`
  row.
- The log, through `caplog`, catches the exact `INFO` line.
- `validate("Health", body)` catches a shape the schema does not describe.
- The tidy changes nothing visible. `test_health_lists_each_correction_of_a_served_skill` covers
  it.

**Interfaces:**
- Consumes: Task 2's `read_record` / `corrections`, and Task 1's record rows.
- Produces: `_refused(record: Mapping[str, dict], root: Path, fetch_root: Path) -> dict[str, str]`
  (plugin-relative folder → scrubbed reason), and `_admit(harvested: Harvest, refused: Mapping[str, str] | None = None) -> _Admitted`.

- [ ] **Step 1: Write the tests** in `tests/test_corrections.py`

In `test_health_lists_each_correction_of_a_served_skill`:
- The `skills/mfa-deepdive` row becomes:

```python
        {
            "path": "skills/mfa-deepdive",
            "folder": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
            "name": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
        },
```

- Add these assertions:

```python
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
```

In `test_a_correction_is_logged_once`, also assert:

```python
    renamed = (
        "plugin triage corrects 'skills/mfa-deepdive': folder 'MFA Deepdive' to "
        "'mfa-deepdive', name 'MFA Deepdive' to 'mfa-deepdive'"
    )
    assert caplog.text.count(renamed) == 1
```

- [ ] **Step 2: Run them to verify they fail**

Run: `pytest tests/test_corrections.py -v`
Expected: FAIL. The row has no `folder`, and `skills/O K`'s reason is the naming rule's.

- [ ] **Step 3: Implement.** Follow D10.
  - `_corrected` reads `folder` as the last segment of each of its record's `from` and `to`.
  - `_refused` keeps a record entry whose `skipped` is a `str`, keyed by its folder made relative
    to the plugin root, and only when that folder lies inside the plugin root.
  - `_admit` uses that reason in place of the one it would give.

- [ ] **Step 4: Write SKL-67** from the design, and regenerate the wiki's generated pages on the
  submodule's `issue-167` branch.

Run: `python scripts/generate_wiki.py`, then commit `wiki/Endpoints.md` in the submodule.
Expected: only `Endpoints.md` changes, with the `folder` property.

- [ ] **Step 5: Run the tests, the checks and the OpenAPI lint, then commit**

Run: `pytest tests/test_corrections.py tests/test_openapi.py tests/test_skipped.py -v`, then
`ruff check . && pytest && python scripts/generate_wiki.py --check`, then
`python scripts/generate_openapi.py && npx --yes @redocly/cli@2 lint openapi.yaml`
Expected: all pass, and redocly reports no errors.

```bash
git add kubed/mcp_kb docs/superpowers/specs/skills.md tests wiki
git commit -S -m "feat(health): a renamed folder and a collision's reason on /health (#167)"
```

---

### Task 6: The wiki, AGENTS.md, the changelog and the pinned count

**Files:**
- Modify: `wiki/Skills.md`:
  - `:122-129`: "a `name` that breaks the rule" becomes "a `name` or a folder that breaks the
    rule";
  - `### What kb corrects`, `:157-191`.
- Modify: `wiki/Operations.md` (the `corrected` bullet gains `folder`)
- Modify: `AGENTS.md`:
  - the `⤷ conform.py` layout row;
  - the "Correcting a third-party skill" bullet.
- Modify: `CHANGELOG.md` (`[Unreleased]` → `### Fixed`, the design's line)
- Modify: `tests/test_git_source.py:1014-1057` (`test_the_pinned_third_party_sources_serve_corrected`)

**Seams:** none new. `tests/test_wiki.py` (drift and shadowing) and the full suite cover this. The
pinned test is an integration test, skipped without `MCP_KB_NETWORK`.

- [ ] **Step 1: Rewrite `### What kb corrects`** in the page's own voice:
  - the first bullet: a `name` that differs from its folder becomes the folder's name, when that
    folder keeps the rule. Drop "A `name` that keeps the rule is never changed…";
  - a new bullet: a folder that breaks the rule is served renamed, derived from the `name`. Give
    Detection-Skills' `MFA Deepdive` → `mfa-deepdive` as the example. Its files move with it,
    so relative links hold;
  - still skipped:
    - a folder with nothing usable to derive;
    - one whose name another folder beside it already has, or derives first, with the reason;
    - a `SKILL.md` kb cannot correct (CRLF delimiters, a byte-order mark), so its folder is not
      renamed either;
  - **operators keep writing upstream paths.** A `//subdir`, a `skills:` list and a `plugin.json`
    still name `MFA Deepdive`, and kb finds it renamed. `files:`/`prompts:` globs and a cited path
    match the served name;
  - a renamed folder is listed with its `folder` under `corrected` in `/health`.

- [ ] **Step 2: Write `AGENTS.md`.**
  - The layout row: "— `name_for`, `served_folder`, `correct`, `tree`, `REVISION` —".
  - Append to the bullet: "A folder it renames (SKL-68) is recorded in the export's
    `.mcp-kb-corrections.json`, and an upstream path reaches the served tree only through
    `export.served_path`: in `plugin_root`, `with_manifest`'s declared skills and the live pass.
    `SourceLoader.moves` is the one reader of the record for it, and `FileLoader`'s reads nothing.
    kubed-mcp reads `plugin.json` itself, so a translated skills path reaches it through the entry
    (`Plugin.moved_skills`)."

- [ ] **Step 3: Write the changelog line**, exactly as the design gives it.

- [ ] **Step 4: Update the pinned test.**
  - `== 45` becomes `== 49`.
  - The comment says the four folders are now served renamed (SKL-68).
  - Add `assert sum("folder" in row for row in triaged["corrected"]) == 4`.

Run it once with `MCP_KB_NETWORK=1 pytest -m integration -k pinned -v`, and report the counts in
the PR. If they differ, report them rather than changing the numbers.

- [ ] **Step 5: Commit the wiki** on the submodule's `issue-167` branch, then run the checks

Run: `ruff check . && pytest && python scripts/generate_wiki.py --check`
Expected: all pass, with the integration test skipped.

```bash
git add AGENTS.md CHANGELOG.md wiki tests/test_git_source.py
git commit -S -m "docs: what kb renames in a third-party skill, and that upstream paths still find it (#167)"
```
