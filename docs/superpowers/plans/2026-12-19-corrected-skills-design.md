# Corrected third-party skills: design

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

## What fails today

Two pinned, vetted sources serve no skills:

- CDESpace/Detection-Skills `skills/triage`@`790ebc6`: every `name:` is Title Case
  (`name: Cloud Stolen Credential First Use` in `cloud-stolen-credential-first-use/`). kb's
  `_admit` (`catalogue/snapshot.py:1052`) skips each one with "breaks the Agent Skills naming
  rule".
- trilwu/secskills `secskills-defense/skills`@`ca53957`: every skill has `verified: 2026-07-26`,
  which YAML reads as a date. kubed-mcp parses each `SKILL.md` through FastMCP's `Skill` model when
  kb adds the plugin (`mcp/skills.py:577`) and refuses it: "frontmatter must contain only finite
  JSON values".

kubed-mcp reads the file off disk at add, before kb's rewriter (`SkillServing.rewrite`) runs. So
the bytes on disk must already be valid, and the correction belongs to the copy kb exports.
quick-mcp and FastMCP stay strict and unchanged.

## Decisions

**D1. Scope.** This change takes the issue's rule 1 (a `name` that keeps the rule is served as is),
rule 2 (a `name` that breaks the character rule is served under its folder's name, when the folder
keeps it), the date conversions, `/health` and the wiki. Folder renames, rule 3 (derive from
`name`), rule 4 (skip when nothing is usable) and collisions are #167's. After this change,
Detection-Skills `skills/triage` serves 6 of its 10 skills, and #167 serves the other 4. secskills
serves all 5.

**D2. Where.** The correction is applied to the copy kb serves, in two places:
- `Exports.ensure` (`sources/export.py:108`) corrects the tree after `build(tmp)` and before the
  stamp, inside the same `try`. That covers both git and WebDAV, so #159's walk stays hook-free.
- WebDAV's `download` (`sources/webdav.py:181`) corrects a staged `SKILL.md` before it replaces
  the local copy. Only the single-flight revalidation pass calls it.
- `file://` is never corrected. It is served in place (SRC-20), and kb never writes into an
  operator's folder. A bad skill there is skipped as it is today.

**D3. The name rule.** `conform.name_for(name, folder) -> str | None` is the one function #167
extends:
- It returns `folder` when `name` is a `str` that breaks the character rule (`naming_problem(name)`
  is not None) and `folder` keeps it.
- In every other case it returns None:
  - an absent `name` (SKL-5 already falls back to the folder);
  - a `name` that is not a string;
  - a valid `name`, even one that differs from its folder. Dr K's done-when keeps a valid skill
    byte for byte. Such a skill is served under its `name` at a plugin root and skipped below one,
    both as today.
  - a folder whose name breaks the rule (#167).
- An empty string breaks the rule, so it is corrected.
- A corrected name always equals its folder, so no new collision can arise.

**D4. Values.** Every `datetime.date` and `datetime.datetime` anywhere in the frontmatter, through
mappings and lists, becomes `.isoformat()`. Each conversion is recorded as
`{"key": <dotted path>, "from": str(value), "to": <iso>}`:
- `key` joins mapping keys and list indexes with `.`: `verified`, `metadata.seen.0`.
- `from` is Python's `str()` of the parsed value (`2026-07-26 10:00:00` for a datetime), because
  the original spelling is not kept.
- The values are converted first, then `name_for` runs, so `name: 2026-01-01` becomes the string
  `2026-01-01`, which keeps the rule.
- NaN, infinity, `!!binary` and `!!set` are left as they are, so FastMCP still refuses them.

**D5. Which files.** `conform.applies(root, rel)` is true for a regular, non-symlink file named
`SKILL.md` when:
- its folder is not the tree's root. An export-root `SKILL.md` has no folder name of its own, and
  `_admit`'s at-root exemption stays;
- `rel` is not hidden by `harvest.hidden` (SKL-3);
- no folder strictly between the tree's root and the file's folder holds a `SKILL.md`.

The last condition is new to the notes. A `SKILL.md` inside another skill's folder is one of that
skill's files (SKL-1), such as a template in a skill-writing skill. Correcting it would change a
valid skill's bytes and break the done-when. The cost is that a declared skill nested inside
another skill is not corrected. No pinned source has one.

**D6. Rewriting.** `conform.correct(raw: bytes, folder: str) -> tuple[bytes, Correction | None]`:
- It returns `(raw, None)` unchanged when:
  - the bytes are not UTF-8;
  - `names.split_frontmatter` finds no `---` block;
  - the block does not parse with `yaml.safe_load` (`YAMLError`, `RecursionError`);
  - the block is not a mapping;
  - any mapping in it has a key that is not a `str` (python-frontmatter cannot read it either,
    SKL-5);
  - nothing needs correcting.
- Otherwise only the block is written again:
  `"---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=float("inf")) + "---\n"`.
  The body bytes after the closing delimiter line are kept exactly, CRLF included.
- A rewritten block is plain YAML: an alias is expanded and a duplicate key keeps its last value.
  That is a side effect of a correction made for D3 or D4. It is not recorded.

**D7. The record.**
- `sources/export.py` gains `CORRECTIONS_FILE = RESERVED + "corrections.json"`. Both backends
  already leave every upstream `.mcp-kb-` name out (git.py:352, webdav.py:138), so no upstream file
  can pose as it.
- `conform.tree(root) -> dict[str, Correction]` corrects every file `applies` admits and returns
  the rows, keyed by the corrected file's folder relative to `root` (posix). It returns `{}` when
  `root` is not a directory.
- `ensure` writes the record as sorted JSON at the tree root only when the rows are not empty. The
  record counts towards `Exports.count`, as `.mcp-kb-etags.json` does.
- A live download replaces its folder's row, or drops it when nothing is corrected any more, and
  deletes the record once it is empty. It writes through a temporary file in `.work/` and a
  replace.
- A record created or deleted by a live download moves the export's file count. That only happens
  after an upstream ETag moved, which already moves the fingerprint, so it changes no refresh
  decision.

**D8. The revision.**
- `conform.REVISION = 1`; #167 bumps it.
- The stamp becomes `f"{version}\n{count}\n{REVISION}\n"`. `exported()` parses it with
  `splitlines()` and keeps returning `(version, count)`, so git's and WebDAV's fingerprint readers
  are unchanged. A new `Exports.revision(dest) -> int | None` reads the third line.
- `complete()` also requires `revision == REVISION`. An export written by v0.1.x, or under an older
  revision, at the same commit or ETag set, is therefore rebuilt at `<version>.1` through the
  existing repair, and `collect` retires the old one.
- New to the notes: `ensure` alone does not reach that repair after an upgrade. Boot reuses
  `index.json`'s records without fingerprinting (SRC-38), and the first pass's `moved()` compares
  fingerprints that a same-commit export does not move. So `fingerprint_git` and
  `fingerprint_webdav` raise `SourceError(f"{fetch.key}: the export predates this server's
  corrections")` when `exports.revision(root) != REVISION`. `moved()` reads a fingerprint it
  cannot take as moved (SRC-31), so the first pass after an upgrade rebuilds. Until that pass, the
  old tree serves as it did before the upgrade.

**D9. `/health`.**
- `build_snapshot` reads each servable fetch's record once (`export.corrections(Path(record.root))`)
  and keeps, by plugin id, a row for each skill kb admitted whose folder, relative to the fetch
  root, is in the record. The row is
  `{"path": <folder relative to the plugin root, "." at root>, **row}`, its strings passed through
  `scrub`. The rows are stored as `Snapshot.corrections`, not in `status`.
- New to the notes: `SkillServing._narrowed` writes each `ok` plugin's `corrected`. It keeps only
  the rows whose `path` is the folder (`_folders`) of a skill that both kb and the layer serve,
  taken from the first library that adds the plugin. The key is absent when empty. Narrowing at
  publish is what keeps a skill corrected and then refused (NaN beside a date) off the list, and
  out of the boot log.
- `log_changes` logs each new row once at `INFO`:
  `plugin <id> corrects '<path>': name '<from>' to '<to>', <key> '<from>' to '<to>'`. A row is new
  when it is not equal to a row the plugin had before.
- The rows are read per generation. A live correction is in the record at once and on `/health`
  from the next refresh.
- `spec/builder.py` gains the `CORRECTED` schema beside `SKIPPED`.

**D10. The naming rule moves.** `NAME`, `NAME_MAX` and `naming_problem` move verbatim from
`catalogue/skills.py` into `catalogue/conform.py`:
- `skills.py` imports them back, so `tests/test_skipped.py`'s `skills.naming_problem` still
  resolves.
- `snapshot.py` imports `naming_problem` from `.conform`.
- `conform` imports only `harvest`, `names`, `yaml` and the standard library. `sources/export.py`
  importing it pulls in no `mcp.scope`. `tests/test_boundaries.py` walks the new module by itself.

**D11. Docs.**
- The spec rows are below.
- `wiki/Skills.md` gets a `### What kb corrects` under "What makes a skill", and
  `wiki/Operations.md` gets one bullet for `corrected`.
- `AGENTS.md` gets a layout row and a "Where code goes" bullet.
- `CHANGELOG.md` gets one `### Fixed` line.

## Requirement text

These go into `specs/` word for word.

**skills.md, SKL-6**: append this sentence, and keep the rest of the row:

> A `SKILL.md` exported from a git or WebDAV source is first corrected as SKL-66 says.

**skills.md, new SKL-66**, after SKL-6:

> **SKL-66.** kb corrects the `SKILL.md` it exports from a git or WebDAV source (SRC-56), and
> serves the corrected file:
> - A frontmatter `name` that is a string breaking the naming rule (SKL-6) becomes the name of the
>   folder holding the `SKILL.md`, when that folder's name keeps the rule. A `name` that keeps the
>   rule is never changed, even when it differs from its folder. An absent `name` is SKL-5's, and a
>   folder whose name breaks the rule is not corrected.
> - A YAML date or date-time anywhere in the frontmatter, in a mapping or a list, becomes its
>   ISO 8601 string (`2026-07-26`, `2026-07-26T10:00:00`).
> - Nothing else is corrected. NaN, infinity, `!!binary` and `!!set` values are served as written,
>   and refused as before.
> - A file with nothing to correct is served byte for byte. A corrected file has its frontmatter
>   written again as plain YAML, its keys in their order, and its body byte for byte.
> - Some files are never corrected:
>   - a `SKILL.md` at the root of the fetch's tree;
>   - one under a hidden path (SKL-3);
>   - one below a folder, other than the tree's root, that holds a `SKILL.md` of its own;
>   - one that is not UTF-8;
>   - one whose frontmatter does not parse, is not a mapping, or has a key that is not a string;
>   - every file of a `file://` fetch, which is served in place (SRC-20).

**skills.md, new SKL-67**, after SKL-66:

> **SKL-67.** Each skill SKL-66 corrected that the plugin layer serves is a row under its
> plugin's `corrected` in `/health`. Its `path` is the skill's folder relative to the plugin root,
> `.` for a plugin that is the skill. It has `name: {from, to}` when its name was corrected, and
> `values: [{key, from, to}]` for its converted values, `key` being the dotted path to the value
> (`metadata.verified`, a list item by its index). `corrected` is absent when empty. Rows are read
> when the catalogue is built, so a live correction (SRC-56) shows from the next refresh. Each row
> is logged once, at `INFO`, when it first appears:
> `plugin <id> corrects '<path>': name '<from>' to '<to>', <key> '<from>' to '<to>'`.

**skills.md, SKL-37**: append this sentence:

> A `SKILL.md` a revalidation downloads is corrected first (SRC-56).

**config-and-sources.md, new SRC-56**, after SRC-29:

> **SRC-56.** A git or WebDAV export is corrected (SKL-66) after it is built and before its stamp
> is written. What was corrected is recorded at the export's root in `.mcp-kb-corrections.json`,
> keyed by each corrected `SKILL.md`'s folder relative to the export root. The record is written
> only when something was corrected, and it counts towards the export's files (SRC-32). An upstream
> file or folder of that name is left out, as SRC-14 and SRC-16 say. The stamp also holds the
> corrector's revision. An export whose revision is not the running server's is incomplete
> (SRC-28), and its fingerprint cannot be taken, so it has moved (SRC-31). The first background
> pass after an upgrade rebuilds it at `<version>.1`.

The live part of SRC-56 is appended by the live task:

> A `SKILL.md` a live revalidation downloads (SRC-21) is corrected the same way before it replaces
> the local copy, and its row in the record is replaced, or dropped when nothing is corrected any
> more. The record is deleted once it is empty.

**http-and-tools.md, HTTP-9**: after "Its `built` is when this generation harvested it.", add:

> Its `corrected` is SKL-67's.

**Changelog** (`[Unreleased]` → `### Fixed`, one line):

> - A git or WebDAV skill whose `name` breaks the Agent Skills naming rule, or whose frontmatter holds a YAML date, is now served corrected instead of skipped.
