# Renamed skill folders: design

Builds on [corrected skills](2026-12-19-corrected-skills-design.md) (#160). This design replaces the
draft spec in #167's notes. It keeps that draft's rules, with three changes. The first two are
points the draft had wrong once checked against the code; the third narrows a rule:

- kubed-mcp reads a plugin's `plugin.json` off disk itself. So translating declared skill paths
  before kb's `skill_dirs` is not enough, and D7 hands the plugin layer the served paths too.
- The draft's two-way translate had no caller for the served-to-upstream direction, so only
  `served_path` is built (D6).
- A folder moves only when the `SKILL.md` it then serves names it (D2). So a bad folder whose
  `SKILL.md` kb cannot correct (CRLF delimiters, a byte-order mark), or whose `name` is null, is
  left and skipped as today. Renaming it would only swap one skip reason for another.

## What fails today

kb corrects a third-party skill's `name` only when its folder keeps the Agent Skills naming rule
(SKL-66). A skill whose **folder** breaks the rule is skipped (SKL-6). At
CDESpace/Detection-Skills@`790ebc6`, eleven skills are lost this way: four in `skills/triage`
(`Inbox Rule Abuse Triage`, `Kerberoasting Triage`, `MFA Fatigue Baseline`,
`Suspicious MFA Enrollment Triage`) and seven in `skills/investigation`.

kubed-mcp names a skill by its folder, and kb's finder skips a symlinked folder, so a link cannot
stand in. The folder has to be renamed on disk, in the copy kb exports.

## Decisions

**D1. The name rule, widened.** `conform.name_for(name, folder)` returns `folder` when `name` is a
`str` that differs from `folder` and `folder` keeps the rule, whether `name` keeps the rule or not.
This is Dr K's rule 2 in full, approved at 07:49. #160 measured that kubed-mcp already skips a
valid mismatched name even at a plugin root, so no served address moves. Otherwise `name_for`
returns None:
- an absent name, which is SKL-5's;
- a name that is not a string;
- a folder that breaks the rule. That case is D2's, and `correct` never derives a name itself.

**D2. The folder rule.** `conform.served_folder(raw, folder) -> str | None` is the folder name a
skill is served from:
- `folder` itself, when it keeps the rule.
- Otherwise `D`, derived from the frontmatter `name` when it is a `str`, or from `folder` when
  `name` is absent. To derive: lower-case; each run of characters outside `a-z0-9`
  becomes one `-`; trim `-` at both ends; cut to 64; strip any `-` left last.
- None, so the folder stays and SKL-6 skips the skill with today's reason, when any of these
  holds:
  - `D` is empty (a CJK-only name);
  - `name` is present and not a `str`. A null `name` counts here: `correct` leaves it as it is, so
    the renamed file would carry no name kb can vouch for;
  - `raw` is a file `correct` cannot read: not UTF-8, no LF `---` block (CRLF delimiters, a UTF-8
    byte-order mark, no frontmatter at all), YAML that does not parse, not a mapping, or a key that
    is not a `str`;
  - `correct(raw, D)` would not leave the file's `name` equal to `D`. That is an impossible date,
    or nesting that overflows, beside a name to correct.

  The rule is that a folder moves only when the `SKILL.md` it then serves names it.
- An empty-string `name` derives nothing, so it is None.
- The rule is pure, and `tree` alone calls it. A live download never renames (D8).

**D3. The rename** (`conform.tree(root)`):
1. List every applying `SKILL.md` first (the `rglob` materialised and sorted). Skills don't nest
   (`applies`), so one rename never moves another.
2. Compute each one's `served_folder`.
3. Work through the moves in path order, per parent directory. A target is a **collision** when:
   - the parent already has an entry of that exact name (a skill, a folder or a file), from
     `iterdir` names, its own name apart; or
   - an earlier renamed sibling took it.

   The entry already there keeps its name, and so does the first sibling. The loser is not
   renamed, its file is not touched, and its record row is keyed by its upstream folder:
   - `{"skipped": "folder '<F>' corrects to '<D>', which is already there"}`;
   - `{"skipped": "folder '<F>' corrects to '<D>', which folder '<W>' corrects to"}`.
4. Rename with `Path.rename`, inside the unpublished `tmp`. A case-only rename (`Foo` → `foo`)
   goes through a temporary sibling named `.mcp-kb-rename-<n>`, so it holds on a case-insensitive
   filesystem. That prefix is `export.RESERVED`, written out because `conform` imports nothing from
   `sources/`.
5. Correct the moved `SKILL.md` with `correct(raw, D)`. Its row gains
   `"folder": {"from": "<parent>/<F>", "to": "<parent>/<D>"}`, both relative to the export root,
   and the row is keyed by the served folder.

Files move one for one, so the stamp's `count` (taken after `tree`) stays true. A same-name clash
between two directories of one plugin is not a collision here. SKL-1's claim order settles it as
it does today: `_admit` skips the later one with `<name> is already served by <first path>`, and
kubed-mcp agrees (parity).

**D4. Revision.** `conform.REVISION = 2`. An export of revision 1 is rebuilt at `<version>.1` by
the existing path (SRC-56): `complete()` is false, and the fingerprints raise. No new mechanism.

**D5. The record: one writer, and a corrupt one rebuilds.**
- `export.read_record(root) -> dict[str, dict] | None` returns `{}` when the file is absent and
  None when it is present but not a JSON object. `corrections(root)` stays `read_record(root) or {}`.
- `export.write_record(root, record) -> None` writes the whole record through `tempfile.mkstemp`
  in `workspace(root.parent)` and a `replace`, and unlinks the file when `record` is empty.
  `ensure` and `record_correction` both use it.
- `record_correction(root, folder, row)` merges: an existing entry's `folder` is kept, with `row`
  beside it, or alone when `row` is None. An entry without a `folder` is replaced or popped as
  today. A record that `read_record` returns None for raises
  `SourceError("the export's record of corrections does not read")`, and nothing is written.
- **A corrupt record means the export needs a rebuild, because it cannot be rebuilt from the
  tree.** The tree holds the corrected bytes, so upstream's name and folder are gone, and without
  the folder map the paths no longer translate. So:
  - `Exports.complete()` also requires `read_record(dest) is not None`;
  - `fingerprint_git` and `fingerprint_webdav` raise
    `SourceError(f"{fetch.key}: the export's record of corrections does not read")`, so the tree
    has moved (SRC-31);
  - the snapshot shows no rows for it until that pass.

**D6. The translation.** These live in `sources/export.py`, beside the record:
- `folder_map(root) -> dict[str, str]` is `{upstream: served}` from each entry's `folder`, relative
  to the export root. An entry is kept only when both paths are relative, hold no `..`, and share a
  parent.
- `served_path(moves, rel) -> str` replaces the longest upstream prefix of `rel` on whole segments.
  `rel` is returned unchanged when none matches.

`SourceLoader.moves(fetch_root) -> dict[str, str]` is the one reader for translation: it returns
`folder_map(fetch_root)`, and `FileLoader.moves` returns `{}` and reads nothing. So a `file://`
tree's record is never read (AGENTS.md).

**D7. Where upstream paths are translated.**
- **`//subdir`.** `plugin_root(fetch_root, subdir, moves)` takes `moves` as a required argument and
  joins `served_path(moves, subdir)`. Its callers pass:
  - `SourceLoader.materialise` passes `self.moves(tree)`;
  - `ServedTrees(schemes, served, moves)` passes `moves(parsed.key)`, and `app.py` hands it
    `knowledge_base.served_moves`;
  - `server.py:242`, `server.py:318` pass `self._loader(fetch).moves(root)`;
  - `mcp/skills.py:669`, `mcp/skills.py:736` pass `served_moves(plugin.fetch.key)`.

  `KnowledgeBase.served_moves(key)` is `{}` when nothing is served, and otherwise the key's loader's
  `moves(served_tree(key))`. It takes no lock, as `served_tree` takes none. `not_in` keeps quoting
  the operator's upstream `subdir`.
- **Declared skill folders.** `with_manifest(plugin, root, moves=None)` translates each path of the
  merged `skills` (manifest, entry, config) through a private `_served_skill(path, plugin.subdir,
  moves)`:
  1. Normalise `./` and the trailing `/`.
  2. Join the subdir, translate, then take the path relative to the translated subdir again.
  3. A path that holds `..` or does not change comes back exactly as written.

  `Globs.skills` holds the translated paths, for kb's harvest. The completed plugin gets
  `moved_skills`: the translated paths that changed, `./`-prefixed.
- **The plugin layer.** kubed-mcp reads `plugin.json` off disk, so `entry_for` appends
  `plugin.moved_skills` to the entry's `skills` (turning a string `skills` into a list) and drops
  `strict`, as it already does when it hands `commands`. LIB-31 already failed any `strict: false`
  entry naming components beside a `plugin.json`, so dropping it changes nothing else. The
  upstream path stays in the list and names no folder in the served tree.
- **Live.** See D8.

**D8. Live WebDAV.**
- `_Live` gains `moves = folder_map(root)`.
- `_price` checks `(live.root / served_path(live.moves, rel)).is_file()` and calls
  `download(fetch, root, rel, fs, to=served)`.
- `download` GETs the upstream `rel` and writes `_inside(fetch, root, to)`. It runs `applies`,
  `correct` (with the served folder's name, so a changed upstream `name` is corrected to the served
  folder) and `record_correction` against `to`. Its error text keeps `rel`.
- `live.etags` stays keyed by upstream `rel`, and `_owner` is unchanged: its one caller uses only
  the fetch.
- A live download never renames. A file or skill folder added upstream waits for a rebuild, as
  SRC-24 says, and the rebuild derives every folder again, so an address moves only when upstream's
  `name` or folder does.

**D9. Not translated.**
- `files:` and `prompts:` globs, and the plugin-root fallback (SKL-30), match the served tree.
- A path naming a renamed folder by its upstream name finds nothing there, with the ordinary miss.

**D10. `/health` and the log.**
- A renamed skill's `corrected` row gains `folder: {from, to}`: the folder's upstream and served
  **names** (last segments), so it reads right even for a plugin rooted at the skill (`path: "."`).
- `_said` says `folder '<from>' to '<to>'` first, then the name, then the values.
- A record entry with `skipped` sets the reason of the plugin's `skipped` row at that folder.
  `_admit(harvested, refused)` takes `{plugin-relative folder: reason}`, from a new
  `_refused(record, root, fetch_root)`, so kb's row, which `_narrowed` lists first, carries the
  collision reason.
- `spec/builder.py`'s `CORRECTED` items gain `folder`.
- The tidy at `mcp/skills.py:842`: `if plugin.id not in plugin_corrected:` replaces the
  `setdefault` that built its list every time.

**D11. BOM.** It stays uncorrected (Dr K, 07:49). `split_frontmatter` needs the first line to
fullmatch `-{3,}[ \t]*` (`names.py:53`), and `﻿---` does not, so `head` is empty and
`correct` returns `(raw, None)`. For every other file, `head` is a prefix of the decoded text, so
`raw[len(head.encode()):]` is the body exactly. Both are pinned.

## Requirement text

These go into `specs/` word for word.

**skills.md, SKL-6**: replace its last sentence ("A `SKILL.md` exported … SKL-66 says.") with:

> A skill exported from a git or WebDAV source is first corrected as SKL-66 says and served from a
> renamed folder as SKL-68 says, so what is skipped there is what neither could correct.

**skills.md, SKL-66**: replace its first bullet with:

> - A frontmatter `name` that is a string and differs from the name of the folder holding the
>   `SKILL.md` becomes that folder's name, when the folder's name keeps the rule, whether the
>   `name` kept the rule or not. An absent `name` is SKL-5's. A folder whose name breaks the rule
>   is SKL-68's.

and add, under "Some files are never corrected", after the CRLF line:

> - one that starts with a UTF-8 byte-order mark;

**skills.md, new SKL-68**, after SKL-67:

> **SKL-68.** A skill exported from a git or WebDAV source whose folder's name breaks the naming
> rule is served from that folder renamed in kb's copy (SRC-56), and its `name` becomes the new
> folder's name:
> - The new name is derived from the frontmatter `name` when it is a string, else from the
>   folder's name when `name` is absent: lower-cased, each run of characters other than
>   `a`-`z` and `0`-`9` made one `-`, `-` trimmed from both ends, and cut to 64 characters with no
>   `-` left last. `name: MFA Deepdive` in `MFA Deepdive/` is served from `mfa-deepdive/`.
> - The folder is not renamed when nothing is left (a name of CJK characters alone), when `name`
>   is there and is not a string (null included), when the `SKILL.md` is one SKL-66 never corrects or has no
>   frontmatter, or when the file corrected under the new name would not carry it. The skill is
>   then skipped as SKL-6 says.
> - Only the skill's own folder is renamed, never a folder above it. Its files move with it, so a
>   relative link inside it still resolves.
> - A new name that an entry in the same directory already has, a skill, a folder or a file, is a
>   collision, and so is one that two renamed folders of one directory both derive. The entry
>   already there keeps its name, and among renamed folders the first in path order does. The
>   other folder is not renamed, and its skill is skipped with
>   `folder '<folder>' corrects to '<name>', which is already there` or
>   `folder '<folder>' corrects to '<name>', which folder '<first>' corrects to`.
> - A renamed skill whose name a skill in another directory of its plugin already has is skipped
>   as SKL-6 says: the first claimed (SKL-1) serves.
> - The folder is derived again each time the export is built, so a skill's address moves only
>   when its upstream `name` or folder does. A live download (SRC-21) renames nothing: it corrects
>   the `SKILL.md` under the folder it is served from, so a `name` edited upstream becomes that
>   folder's name until the next build.
> - A `file://` fetch is never renamed (SKL-66).

**skills.md, SKL-67**: after "It has `name: {from, to}` when its name was corrected,", insert:

> `folder: {from, to}`, the folder's upstream and served names, when SKL-68 renamed it,

and the log line becomes:

> `plugin <id> corrects '<path>': folder '<from>' to '<to>', name '<from>' to '<to>', <key> '<from>' to '<to>'`.

**config-and-sources.md, SRC-56**: replace the whole row with:

> **SRC-56.** A git or WebDAV export is corrected (SKL-66, SKL-68) after it is built and before
> its stamp is written. What was corrected is recorded at the export's root in
> `.mcp-kb-corrections.json`, keyed by each corrected `SKILL.md`'s served folder relative to the
> export root. A renamed folder's entry holds its upstream and served paths. A folder SKL-68 left
> for a collision is keyed by its upstream path and holds the reason. The record is written only
> when it holds an entry, and it counts towards the export's files (SRC-32). It has one writer, at
> an export's build and at a live download alike: the whole record, through a temporary file and
> a rename, deleted once it is empty. An upstream file or folder of that name is left out, as
> SRC-14 and SRC-16 say. The stamp also holds the corrector's revision. An export whose revision is
> not the running server's, or whose record is there but does not read as a JSON object, is
> incomplete (SRC-28), and its fingerprint cannot be taken, so it has moved (SRC-31). The next
> background pass rebuilds it at `<version>.1`.
> A `SKILL.md` a live revalidation downloads (SRC-21) is corrected the same way before it replaces
> the local copy. Its entry in the record is replaced, or dropped when nothing is corrected any
> more, but a renamed folder's two paths stay. A live download that finds the record unreadable
> fails as SRC-23 says, and writes nothing.

**config-and-sources.md, new SRC-57**, after SRC-56:

> **SRC-57.** Every path an operator or a publisher writes names the upstream tree, whatever
> SKL-68 renamed: a `//subdir`, the `skills` folders of a manifest, a marketplace entry or a
> declared plugin, and a live fetch's ETag record. kb translates each to the served tree through
> the record's paths (SRC-56), segment by segment, in four places:
> - a `//subdir` that names a renamed folder or passes through one;
> - a declared `skills` folder, which kb then also hands the plugin layer in its served form;
> - the file a live revalidation downloads;
> - the local copy that revalidation checks for.
>
> An error naming a `//subdir` quotes it as written. A `file://` fetch is never translated, and its
> `.mcp-kb-corrections.json` is never read. `files:` and `prompts:` globs, and the plugin-root
> fallback (SKL-30), match the served tree as it is: a path naming a renamed folder by its upstream
> name finds nothing.

**Changelog** (`[Unreleased]` → `### Fixed`, one line):

> - A git or WebDAV skill whose folder name breaks the Agent Skills naming rule is now served from a corrected folder instead of skipped.
