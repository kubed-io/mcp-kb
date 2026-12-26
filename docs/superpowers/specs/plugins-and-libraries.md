# Plugins and libraries

A **plugin** is a folder of skills, prompts and library files at an address under a source. A
**marketplace** lists plugins, and a **library** picks the ones it serves: every entry of one
marketplace, by id, or by query, and what those depend on. This file covers how plugins and
marketplaces are declared, how a `plugin.json` and a `marketplace.json` are read, how libraries
resolve, what is fetched, and what happens when plugins collide. Sources and fetching are in
[config-and-sources.md](config-and-sources.md); what a skill is, and the harvest conventions, are in
[skills.md](skills.md); prompt dialects are in [prompts.md](prompts.md).

## Declaring a plugin

**PLG-1.** A plugin is an entry under `plugins:` with these keys. Any other key fails the config.

| Key | Type | Default |
|---|---|---|
| `name` | string, `^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$`, unique among plugins | required |
| `source` | an address (PLG-3) | required |
| `description` | string | `""` |
| `category` | string | none |
| `tags`, `keywords` | list of strings | `[]` |
| `version` | string | none |
| `skills`, `prompts`, `files` | list of glob patterns (PLG-9) | absent |
| `dialect` | `auto`, `mcp-kb`, `claude` or `copilot` | `auto` |

**PLG-2.** A declared plugin's id is its name. Its **labels** are its `tags` and `keywords`
together, and selectors (LIB-9) and tag scopes match labels, never the two fields apart.

## The address

**PLG-3.** An address is `<scheme>://<path>[//<subdir>][?ref=<ref>]`. The scheme is the name of a
declared source, or `file`, which needs no source entry and takes an absolute path
(`file:///srv/prompts`).

**PLG-4.** The first `//` after the scheme separates the path from the subdir. Trailing `/` is
stripped from the path; leading and trailing `/` from the subdir.

**PLG-5.** An address is refused when it has no path, has a `..` segment in its path or subdir, is a
`file://` address whose path is not absolute, is a source address whose path starts with `/`,
carries any query key other than `ref`, or has `?ref=` with no value.

**PLG-6.** Loading the config refuses an address whose scheme names no declared source (the message
lists the declared ones), and an address with `?ref=` whose source is not git.

**PLG-7.** A fetch is identified by `<scheme>://<path>[?ref=<ref>]`, without the subdir. Plugins
whose addresses share that key share one fetch: one materialisation, however many plugins and
libraries read it.

**PLG-8.** The **plugin root** is the fetch's tree joined with the subdir. When that is not a
directory, or resolves outside the tree through a symlink, the plugin fails with
`<subdir> is not a directory in <fetch key>`, or with SRC-14's message when the subdir is in a git
submodule.

## What a plugin serves

**PLG-9.** `prompts` and `files` are glob patterns relative to the plugin root. `skills` is a list
of folders relative to the plugin root, each a skill or holding skills one level down (SKL-1), and
never a glob: loading the config refuses an item holding `*`, `?` or `[` (CFG-14). Loading the
config refuses an empty item of any of the three, an absolute one, and one with a `..` segment.

| The key | `prompts`, `files` | `skills` |
|---|---|---|
| absent | the conventions, the manifest and the entry, merged per kind (PLG-17) | `skills/`, then the manifest's and the entry's folders (PLG-17) |
| a list | exactly these patterns, replacing the conventions | these folders as well, after the manifest's and the entry's (LIB-33) |
| `[]` | serve nothing of this kind | serve no skill, and no agent, prompt or rule either (LIB-33) |

**PLG-10.** `files` has no convention. A plugin serves library files only when a `files` list
names them.

**PLG-11.** A `prompts` or `files` pattern whose last component is `**` is read as `**/*`, so it
matches files on every Python version.

**PLG-12.** A `dialect` other than `auto` reads every prompt file of the plugin in that dialect. With `auto`, a file
ending `.prompt.md` is left to detection; a file under `commands/` or `.claude/commands/` (relative
to the plugin root), or one matched by a `commands` declaration from a manifest or a marketplace
entry, is read as `claude`; every other file is left to detection. A config's own `prompts:` list is
not a `commands` declaration. Dialects are in [prompts.md](prompts.md).

## The plugin manifest

**PLG-13.** A plugin's manifest is the first of `.claude-plugin/plugin.json` and `plugin.json`
under its root. A manifest that is a symlink resolving outside the root is not read.

**PLG-14.** *(proposed)* Eight fields are read: `description`, `version`, `keywords`, `skills`,
`commands`, `agents`, `mcpServers` and `dependencies` (PLG-28). Every other field, `name` included,
is ignored.
Mismatch: the code reads seven, and ignores `dependencies`.

**PLG-15.** A manifest that is not readable JSON, or not a JSON object, fails the plugin.
`keywords`, `skills` and `agents` each take one string or a list of strings, and `commands` takes
one string, a list of strings or an object map, which PLG-21 serves as nothing; any other type fails the plugin, naming
the field. A non-string `description` or `version` is ignored.

**PLG-16.** A component path (`skills`, `commands`, `agents`, `mcpServers`) loses a leading `./`,
and `.` and `./` name the plugin root. A path that is empty, absolute or holds a `..` segment is
dropped with a note (PLG-26) and the rest are kept. A `commands` path ending `.md` names that file;
any other names a directory, read recursively for `*.md` (PLG-25). Either is a path, not a glob
(PLG-21).

**PLG-28.** *(proposed)* A `dependencies` list, in a manifest or a marketplace entry, holds items
that are each a string, `<name>` or `<name>@<marketplace>`, or an object with a string `name` and
an optional string `marketplace` and `version`. Any other item is dropped with a note (PLG-26). A
value that is not a list fails the plugin when a manifest holds it (PLG-15), and skips the entry
when an entry holds it (LIB-19). `version` is ignored, and no note says so. A plugin's
dependencies are its manifest's items, then its entry's, each once.

**PLG-17.** The manifest and the marketplace entry complete the plugin, for declared plugins and
marketplace entries alike. The manifest's `description` is used only when the plugin's own is
empty. Its `version` overrides a marketplace entry's, as in Claude Code, while a declared plugin's
own `version:` overrides the manifest's; either side fills in when the other has none. Its
`keywords` are appended to the plugin's labels once the plugin is fetched, duplicates dropped.
*(proposed)* A selector never reads them (LIB-43).
Mismatch: the code's selectors match the labels the manifest's `keywords` completed.
Unsettled: whether the manifest's `keywords` should stop joining the labels altogether, so that a
tag scope (SCP-14) and `/health` read the same labels a selector does.
Each kind of component is decided by the first rule that applies:

| Kind | Rule |
|---|---|
| skills | a declared plugin's own `skills: []` serves none (LIB-33); otherwise `skills/`, then the folders the manifest lists (PLG-20), then the entry's (LIB-30), then a declared plugin's own `skills:` (LIB-33), the first claim winning (SKL-1) |
| prompts | a declared plugin's own `prompts:` is exactly what it serves (LIB-33); a manifest or an entry that sets `commands` serves the manifest's then the entry's, without the conventions (PLG-21, LIB-30); otherwise the conventions |
| agents | a plugin with neither a manifest nor an entry has none (AGT-4); a manifest or an entry that sets `agents` names the manifest's then the entry's (PLG-22, LIB-30); otherwise the `agents/` folder |

`files` never comes from a manifest or an entry. The manifest of a fetched plugin is read on every
assembly.

## Inside one plugin

**PLG-18.** What a plugin's harvest finds is admitted per plugin, the same way in every library. A
thing left out is a row `{path, reason}` under the plugin's `skipped` in `/health`; the rest of the
plugin serves.

| Left out | When |
|---|---|
| a skill | its `name` breaks the naming rule in [skills.md](skills.md) |
| a skill | its `name` differs from its directory's name, unless the skill is the plugin root |
| a skill | an earlier skill of the plugin has its address |
| a skill | the plugin layer does not load its folder; the plugin layer's row, with its reason |
| a library file | its name is `_index.md`, `_index.json` or `_files.md` |
| a library file | its address is a served skill's, lies inside one, or contains one |
| a prompt | the name its path builds is not a usable name (PLG-25); the plugin layer's row |
| a prompt | an earlier prompt of the plugin has its name (PLG-25); the plugin layer's row |
| a prompt | kb's command reader cannot parse it (PRM-4) |
| an agent | the name its folders and frontmatter `name` build is not a usable name (AGT-5) |

**PLG-19.** A plugin **fails** when its fetch has no servable tree, its root is refused (PLG-8), its
manifest is refused (PLG-15), its entry conflicts with its manifest (LIB-31), or reading its files
errors. A failed plugin serves nothing in any library and carries `status: failed` and an `error` in
`/health`. No other plugin or library is affected.

## Libraries

**LIB-1.** A library is an entry under `libraries:` with these keys. Any other key fails the config.

| Key | Type | Default |
|---|---|---|
| `name` | string, same pattern as a plugin name, unique among libraries, and not `mcp-kb` (the server's own name, whose prompts the plugin layer would not prefix) | required |
| `description` | string | `""` |
| `notes` | string | `""` |
| `listSkills` | boolean | `true` |
| `source` *(to go)* | an address (PLG-3) | none |
| `marketplace` *(proposed)* | the name of a marketplace (LIB-39) | none |
| `plugins` | list of plugin ids | `[]` |
| `pluginSelector` | `{categories: [..], tags: [..]}` | none |
| `categories` | list of strings | `[]` |
| `resolveDependencies` *(proposed)* | boolean | `true` |

Mismatch: the code has neither `marketplace` nor `resolveDependencies`.

**LIB-2.** *(proposed)* A library's plugins are the union of three ways to pick them: `marketplace`
(every entry of that marketplace), `plugins` (by id) and `pluginSelector` (by query), and then the
plugins those depend on (LIB-34).
Mismatch: the code's first way is `source`, the entries of the marketplace at that address, and it
follows no dependency.

**LIB-3.** *(proposed)* Loading the config refuses a library with none of the three, one with both
`marketplace` and `pluginSelector`, a `marketplace` that names no declared marketplace, a `plugins`
item without `@` that names no declared plugin, and an item `<entry>@<marketplace>` whose
`<marketplace>` names no declared marketplace. Whether that marketplace lists the entry is known
only once it is read (LIB-6). A library holding `source` is refused with
`source is no longer a library key: declare the marketplace under marketplaces`.
Mismatch: the code takes `source`, and checks no item with `@` at load.

**LIB-4.** *(proposed)* Libraries resolve in phases. First every marketplace's catalogue is read,
and its entries join the declared plugins in one list. Then each library picks from that list: the
entries of its `marketplace` in catalogue order, then its `plugins` in listed order, then its
selector's matches. Duplicates keep their first place. Each plugin picked is then fetched and
completed by its manifest (LIB-42), and the plugins it depends on are appended (LIB-34), each
fetched and completed in turn.
Mismatch: the code fetches every plugin and completes it by its manifest before any library picks,
and appends no dependency.

**LIB-5.** *(proposed)* The selector runs over declared plugins in config order, then every
marketplace's entries in `marketplaces:` order, so a selector can gather entries from any
marketplace.
Mismatch: the code takes the marketplaces in library order.

**LIB-6.** *(proposed)* A `plugins` item `<entry>@<marketplace>` that matches no plugin is an `error`
on the library, `no plugin named '<id>'; <marketplace> publishes: <names>` (the list is left off
when that marketplace publishes nothing). The rest of the library serves.
Mismatch: the code reads the name after `@` as a library's.

## The selector

**LIB-7.** `categories` is any of: a plugin matches when its `category` is one of them. A plugin
with no category matches no non-empty list. A comma inside a category is refused at load.

**LIB-8.** Each `tags` item is a group, and a comma inside an item means all of: `["ui,tokens",
penpot]` is (ui and tokens) or penpot. Blank pieces are dropped.

**LIB-9.** *(proposed)* A plugin matches when its category matches and some tag group is a subset
of its labels as they are known before a fetch (LIB-43). An empty field constrains nothing, so `pluginSelector: {}` selects every plugin. A
selector never reads a library's `categories`.
Mismatch: the code matches the labels the manifest's `keywords` completed.

**LIB-43.** *(proposed)* A selector reads only what is known before a fetch: a declared plugin's
`category`, `tags` and `keywords`, and an entry's (LIB-13). A plugin's manifest never changes what a
selector matches (PLG-17).
Mismatch: the code matches labels that the manifest's `keywords` completed.

## Marketplaces

**LIB-39.** *(proposed)* A marketplace is an entry under the top-level `marketplaces:` list with
these keys. Any other key fails the config.

| Key | Type | Default |
|---|---|---|
| `name` | string, same pattern as a plugin name, unique among marketplaces | required |
| `source` | an address (PLG-3) | required |
| `library` | boolean (LIB-40) | `false` |

Mismatch: the code has no `marketplaces:` list, and reads a marketplace from a library's `source`.

**LIB-10.** *(proposed)* A marketplace's root is its fetch's tree joined with its address's
subdir.
Mismatch: the code calls a library with a `source` a marketplace library, and takes the root from
that `source`.

**LIB-40.** *(proposed)* A marketplace with `library: true` is also a library of its name, as if
`libraries:` held `{name: <marketplace>, marketplace: <marketplace>}` with every other key at its
default, so its description is the marketplace's (LIB-23). A library that needs a `description`,
`notes`, `categories`, `listSkills: false` or `resolveDependencies: false` is written out under
`libraries:` with `marketplace: <marketplace>` instead. Loading the config refuses `library: true`
on a marketplace named `mcp-kb`, and a `libraries:` entry named like a marketplace with
`library: true`. These libraries come after the `libraries:` list, in `marketplaces:` order.

**LIB-41.** *(proposed)* A marketplace's configured `name` is the one kb uses: in ids (LIB-13), in a
library's `marketplace` and `plugins`, and in `/health`. When its catalogue's own `name` differs,
`/health` shows that one under the marketplace (HTTP-51), and a dependency may name the marketplace
by either (LIB-35). A name that is one marketplace's configured `name` never resolves to another, and
of two marketplaces whose catalogues share a `name`, the first in `marketplaces:` order answers to
it.
Unsettled: whether a catalogue `name` that differs from the configured one should be refused
instead.

**LIB-11.** The catalogue is the first of `.claude-plugin/marketplace.json`,
`.github/plugin/marketplace.json` and `.agents/plugins/marketplace.json` under that root. A file
that is a symlink resolving outside the root is not read.

**LIB-12.** *(proposed)* When the catalogue cannot be read, the marketplace lists no plugin and
carries an `error` in `/health` (HTTP-51). A library whose `marketplace` it is carries the `error`
`marketplace <name> could not be read`, and a library still serves the rest of what it holds.

| Case | `error` |
|---|---|
| the fetch has no servable tree | the fetch's error, else `the marketplace could not be fetched` |
| the subdir is not a directory in the tree | `<subdir> is not a directory in <fetch key>` |
| the subdir is in a git submodule | SRC-14's message |
| none of the three files exists | `no marketplace.json under <subdir, or />` |
| the file is not readable JSON | `<file> is not readable JSON: …` |
| the JSON is nested too deeply to parse | `<file> is nested too deeply to read` |
| the JSON is not an object with a `plugins` list | `<file> must be an object holding a plugins list` |

Mismatch: the code puts the error on the library whose `source` it is.

**LIB-13.** *(proposed)* Each entry becomes a plugin with id `<entry name>@<marketplace>`, the
marketplace's configured `name` (LIB-41), and with the entry's `name`, `description` (`""` unless a
string), `category` (a string or none), `tags` and `keywords` (lists; non-string items dropped, any
other type read as empty) and `version`, which the plugin's own `plugin.json` overrides when it sets
one (PLG-17). Other entry fields are ignored, except as LIB-14, LIB-31 and PLG-28 say.
Mismatch: the code's id names the library whose `source` the marketplace is, and it ignores an
entry's `dependencies`.

**LIB-14.** An entry's `skills`, `commands`, `agents` and `mcpServers` are read as a manifest's are
(PLG-15, PLG-16), except that a wrong type skips the entry (LIB-19) rather than failing it, and its
`commands` count as a `commands` declaration (PLG-12). Its lists append to the manifest's (LIB-30),
and a kind it does not list is left to the manifest and the conventions (PLG-17). An entry never
sets `files`.

**LIB-15.** An entry's `source` takes these forms:

| Form | Read as |
|---|---|
| a string (`"./"`, `"./plugins/x"`) | a subdir under the marketplace's own subdir, in the marketplace's own fetch |
| `{source: github, repo, sha\|ref}` | `repo` under a declared git source whose URL is `https://github.com`, chosen by LIB-44 |
| `{source: url, url, sha\|ref}` | the repository below a declared git source whose URL prefixes `url`, chosen by LIB-44 |
| `{source: git-subdir, url, path, sha\|ref}` | as `url`, with `path` as the subdir |

**LIB-44.** *(proposed)* For a `github`, `url` or `git-subdir` entry, the declared git source is the
marketplace's own one, the source its address's scheme names, when that one fits (its URL is
`https://github.com`, or prefixes `url`), and otherwise the first declared source that fits, in
config order. So a private marketplace read through a source with `auth` fetches its entries on
that host through the same source.
Mismatch: the code takes the first declared source that fits, whichever marketplace asks.

**LIB-16.** A string source drops `.` segments. Its `..` segments may climb back only through what
it added, never above the marketplace's subdir.

**LIB-17.** For `url` and `git-subdir`, a source's URL prefixes `url` when `url` starts with that
URL (less `git+` and any trailing `/`) followed by `/`. A trailing `.git` is removed from the path
below it.

**LIB-18.** The pin is `sha` when set, else `ref`. An empty string counts as unset. The repository
is spelled `<source name>://<path>[?ref=<pin>]` and parsed as an address (PLG-5), so an entry on the
same repository and pin as a declared plugin shares its fetch (PLG-7).

**LIB-19.** An entry that cannot be served is **skipped**, never guessed at, and nothing an entry
names is executed or unpacked:

| Entry | Reason given |
|---|---|
| not an object | `an entry must be an object` |
| `name` missing or not a valid plugin name | `<name> is not a plugin name` |
| `source` missing or not a string/object with a string `source` | `an entry needs a source` |
| a string source that is absolute, or climbs out | `… is not a relative path`, `… escapes the marketplace` |
| `github` without `repo`; no `https://github.com` git source | `a github entry needs a repo`; `no source for github.com is declared` |
| `url`/`git-subdir` without `url`; no source prefixes it | `a <kind> entry needs a url`; `no source for <host> is declared` |
| `git-subdir` with a blank `path` | `a git-subdir entry needs a path` |
| `sha` or `ref` that is not a string | `<field> must be text naming a commit or a ref` |
| `skills` or `agents` that is not a string or a list of strings, or `commands` that is none of those nor an object | `<field> must be a string or a list of strings` |
| `dependencies` that is not a list *(proposed)* | `dependencies must be a list` |
| any other `source` type (`npm`, `archive`, `command`, …) | `source type <kind> is not supported` |
| an address the parse refuses | the parse's message |

**LIB-20.** *(proposed)* Each skip is a row `{plugin, reason}` under the marketplace's `skipped` in
`/health` (HTTP-51), with `plugin` set to `?` for a nameless entry. A skip never costs the other entries. A reason names a
host, never a URL, and URL userinfo in any row is masked.
Mismatch: the code puts the rows under the library whose `source` the marketplace is.

**LIB-21.** The catalogue is re-read from its tree on every assembly, cold start and refresh alike,
so a refreshed marketplace serves the entries it holds at that refresh.

**LIB-22.** No config key overrides a marketplace entry's fields. A plugin declared against the
same address serves beside it, with its own metadata and globs, from the same fetch.

## What is fetched

**LIB-42.** *(proposed)* A library **holds** the plugins it picks (LIB-4) and the plugins it pulls
in (LIB-34). Reading the marketplaces costs their own fetches alone. kb builds a plugin's fetch only
once a library holds the plugin, and harvests only the plugins some library holds. A plugin, listed
or declared, that no library holds is never fetched or harvested, so nothing about its fetch or its
root is known: `/health` reports it with `status: listed` (HTTP-52), never `failed`. A refresh at
which a library starts holding a plugin builds its fetch then, and a fetch that no marketplace and
no held plugin needs any more leaves the generation, `index.json` and `/health`'s `fetches`.
Mismatch: the code fetches and harvests every declared plugin and every entry of every marketplace.

## What a library says

**LIB-23.** *(proposed)* A library's **resolved description** is the first non-blank of: its
configured `description`; the top-level `description` of the marketplace its `marketplace` key
names, else that catalogue's `metadata.description` (non-strings ignored); its plugins'
descriptions, each trimmed, blanks and duplicates dropped, one per line in the library's plugin
order; else `""`. URL userinfo in the second and third is masked.
Mismatch: the code takes the second from the marketplace at the library's `source`.

**LIB-24.** `notes` follows the resolved description, whichever tier it came from.

**LIB-25.** The resolved description and the notes open the library's section of the server
instructions ([scoping-and-instructions.md](scoping-and-instructions.md)) and its `_index.md`
([skills.md](skills.md)). `/health` reports the resolved description under the library.

**LIB-26.** `listSkills: false` keeps the library's skill names out of the server instructions.
When `true`, whether names are listed is decided as in
[scoping-and-instructions.md](scoping-and-instructions.md).

**LIB-27.** `categories` items are trimmed, blanks and duplicates dropped, and an item with a comma
is refused at load. They label the library for a category scope
([scoping-and-instructions.md](scoping-and-instructions.md)) and nothing else: no plugin's
`category` changes. `/health` reports them under the library.

## Between plugins in one library

**LIB-28.** A library walks its plugins in order, and each plugin claims what it serves there. A
later plugin **conflicts** with the claims when:

- one of its skill URIs is, lies inside, or contains a claimed skill URI or library file URI;
- one of its library file URIs (`skill://<library>/<path>`) is, lies inside, or contains a claimed
  library file URI or skill URI;
- one of its prompt names is a claimed prompt name. That one is the plugin layer's refusal
  (LIB-29), not kb's claim.

**LIB-29.** A conflicting plugin serves nothing in that library. The earlier plugin keeps serving,
and the library's `conflicts` in `/health` maps the later plugin's id to
`conflict: <uri or prompt name> is already served by plugin '<owner>'`. The same plugin serves
normally in every other library. A failed plugin (PLG-19) claims nothing. A plugin that kubed-mcp's
plugin layer refuses to add (SKL-58), such as one whose namespace lies inside another plugin's
skill, or one whose files make a file and a folder at one address (`conflict: folder
prompt://lib/x.md is a file of plugin lib`), is reported the same way, as `conflict: <reason>`, the
reason naming no cache path and no credential. A prompt name a plugin earlier in the library serves
is one such refusal: `conflict: prompt <name> is already served by plugin <owner>`. Its skills,
agents and prompts then read as absent in that library, and the library's `skills`, `agents` and
`prompts` counts leave them out; its library files still serve.

## Dependencies

**LIB-34.** *(proposed)* With `resolveDependencies` on, a library appends the dependencies (PLG-28)
of its plugins after its own picks (LIB-4), transitively and in the order found, each once, so a
cycle ends. A plugin the library holds already keeps its earlier place. So the library's own picks
win a conflict (LIB-28, LIB-29) and the listing cap (SKL-64). Dependencies are read before any
conflict is decided, so a plugin that conflicts still brings its own. A plugin that fails (PLG-19)
brings its entry's alone, since its manifest was not read.

**LIB-35.** *(proposed)* A dependency `<name>` names the entry `<name>` of the declaring plugin's
own marketplace, or, for a plugin declared under `plugins:`, the declared plugin `<name>`. A
dependency `<name>@<m>`, or an object with `marketplace: <m>`, names the entry `<name>` of the
marketplace whose configured `name` is `<m>`, else of the one whose catalogue `name` is `<m>`
(LIB-41).

**LIB-36.** *(proposed)* kb never declares, fetches or reads a marketplace for a dependency. A
dependency naming a marketplace the config does not declare, or an entry its marketplace does not
list, is **unresolved**: a row `{plugin, dependency, reason}` under the library's `unresolved` in
`/health`. The plugin that needs it serves. A dependency that fails (PLG-19) is still placed, and
claims nothing.

**LIB-37.** *(proposed)* A plugin pulled in is never the library's main plugin (SKL-59). The
library's `dependencies` in `/health` maps each plugin pulled in to the ids of the plugins that
asked for it, in the order found. A plugin the library picked itself is not listed there.

**LIB-38.** *(proposed)* With `resolveDependencies: false`, dependencies change nothing but the
notes PLG-28 writes.

## Reading a plugin the way Claude Code does

These requirements make one `plugin.json` mean the same in kb as in Claude Code, for the kinds kb
serves.

**PLG-20.** A manifest `skills` list **adds** folders to the scan of `skills/`, each read as
SKL-1 reads a declared folder. `"."` and `"./"` name the plugin root.

**PLG-21.** A manifest `commands` **replaces** the default prompt scan, across all of kb's prompt
conventions. It may be a path or a list of paths. An **object map** serves nothing: it still
replaces the conventions, as any declared `commands` does, and the plugin notes
`commands object map is not served` (PLG-26).
A path in a `commands` list, from a manifest or an entry, is a path and not a glob, as in Claude
Code: `./cmds/[draft].md` is that file and never `cmds/d.md`, `./stars/*.md` names no file, and
`./v[1]` is that folder and not `v1/`. A listed file is served in a dot folder too
(`./.private/x.md`); one that names no file in the plugin, or resolves outside it, serves nothing
and is noted `commands entry '<path>' is not in the plugin` (PLG-26). A listed folder is read
without any hidden folder (SKL-3) on its path from the plugin root, its own included, so a listed
`./.private/cmds` serves nothing and neither does `more/.h/x.md` under a listed `./more`. Claude
Code reads both; this is a known difference. Every file a `commands` list selects is read in the
`claude` dialect. A declared plugin's own `prompts:` is a glob (LIB-33).

**PLG-22.** A manifest `agents` list of `.md` files **replaces** the default `agents/` scan (see
[agents.md](agents.md)). An item that does not name a `.md` file is dropped with a note (PLG-26).

**PLG-23.** When `commands` or `agents` is set and the plugin root has the folder of that name, the
folder is read only for what the key names. When no path the key declares names the folder, a
path inside it or the plugin root, the plugin notes
`Default <folder>/ folder is ignored because the manifest sets "<key>"`, whether the manifest or
the entry set it. As in Claude Code, `"agents": ["./agents/reviewer.md"]`, `"commands": "./commands/"`
and `"commands": "./"` earn no note.

**PLG-24.** A component path that doesn't start with `./` is still served, and the plugin notes it.
This is a deliberate deviation: `claude plugin validate` refuses such a path, and kb serves rather
than validates.

**PLG-25.** A prompt's name below its library is decided where it was found:

| Found | Name |
|---|---|
| under `commands/` or `.claude/commands/`, or under a directory a `commands` declaration names | each folder between that directory and the file, then the file stem, joined with `_`: `commands/db/migrate.md` is `<library>_db_migrate` |
| anywhere else | the file stem (PRM-42) |

The `commands/` convention reads its subfolders (`commands/**/*.md`), and so does a directory
named in a `commands` list. Files come in path order. A name built from a
path, the folders and the stem together, MUST be a usable name: no whitespace, control or other
invisible character, `/` or `@`. A file
whose name is not, `commands/my db/x.md` or `prompts/a b.md`, is skipped with
`prompt name <name> is not a usable name`, the full name `<library>_<name>` quoted escaped, and
never claims the name. A later prompt of the plugin with an earlier one's name is skipped with
`prompt <name> is already served by <path>`, quoting the full name. kubed-mcp's plugin layer reads
the files and claims the names: kb hands it its selection as the entry's `commands`, each file
under a command directory through that directory and every other file as itself, in path order.

**PLG-26.** A plugin's `notes` in `/health` lists what its manifest, its entry and its `.mcp.json`
got wrong without failing it:

- a component path dropped for leaving the plugin root (PLG-16), and one served without `./`
  (PLG-24);
- a `commands` object map, `commands object map is not served` (PLG-21), an `agents` item
  dropped (PLG-22), and an `agents` item that names no file in the plugin,
  `agents entry '<path>' is not in the plugin` (AGT-5);
- a listed `commands` file that names no file in the plugin,
  `commands entry '<path>' is not in the plugin` (PLG-21);
- a default folder ignored (PLG-23);
- an `mcpServers` that is neither an object nor a path, a file it names that is not in the plugin,
  and a root `.mcp.json` or named file that is not a JSON object (PLG-27).

Each note is listed once, with no cache path, and is present only when not empty. A note never
fails the plugin. kb logs a new note once, at `WARNING`.

**PLG-27.** The MCP servers a plugin declares are the names in its root `.mcp.json` (the keys of its
`mcpServers` object, else its top-level keys), in its manifest's `mcpServers` (an object's keys, or
the file a string names, read the same way), and, only when it has no `plugin.json`, in its
entry's `mcpServers`: beside a `plugin.json`, an entry's `mcpServers` don't apply, as in Claude
Code. Only the names are kept, sorted and deduplicated. AGT-9 serves them as an agent definition's `_meta…servers`, and kb
never connects to, starts or forwards a server.

**LIB-30.** A marketplace entry beside a `plugin.json` with `strict` absent or true **appends** its
`skills`, `commands` and `agents` to the manifest's. Its `mcpServers` don't apply beside a
`plugin.json` (PLG-27).

**LIB-31.** Without a `plugin.json`, the entry is the manifest, whatever `strict` says. Beside a
`plugin.json`, an entry with `strict: false` that names any of `skills`, `commands`, `agents`,
`hooks`, `outputStyles` or `themes` is a conflict: the plugin fails (PLG-19) with the error
`conflicting manifests`. An entry with `strict: false` that names none of them is ordinary.

**LIB-33.** A declared plugin's own `skills:` folders **add** to `skills/` and to its manifest's
folders, after them, as an entry's do. `skills: []` serves no skill: the plugin is never added to
the plugin layer, so none of its agents, prompts or rules is served either, and kb logs that
once. `/health` counts it `0` skills, prompts and agents. Its own `prompts:` overrides its manifest
and the conventions completely.
