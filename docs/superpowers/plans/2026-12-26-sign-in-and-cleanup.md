# Sign in through quick-mcp, and a cleanup round: epic plan

> **History.** Proposed for the epic #186, on its branch `issue-186`, read against `main` after
> #172 merged (PR #188) and against kubed-mcp 0.17.0, which shipped quick-mcp's sign-in
> (kubed-io/quick-mcp#261). The design is the epic's and its sub-issues' (#183, #184, #185, #182),
> as Dr K wrote them, and his answers to this plan's four questions (D5, D7, D8, D10). It changes
> an earlier decision: mcp-kb had no sign-in by design, and Dr K asked on 2026-12-26 for
> selenium-flow, Hotline and mcp-kb to sign in the same way. Each sub-issue writes its own step
> plan; this one holds the decisions and the order. `main` was merged in after #191 (the epic
> #190) landed there on 2026-12-26; its rows sit beside these. **Shipped** on `issue-186`: #185 in
> PR #200 ([plan](2026-12-26-count-rules-on-health.md)), #184 in PR #199
> ([plan](2026-12-26-prefixed-descriptions.md)), #183 in PR #198 ([plan](2026-12-26-sign-in.md))
> and #182 in PR #201 ([plan](2026-12-26-ruff-format.md)), with Dr K's `Format` step in
> `test.yml` (b2c9d14). Every row this plan proposed is true of the code, and the spec carries no
> *(proposed)* mark.

**Goal:** mcp-kb can ask callers to sign in, with the same settings as selenium-flow and Hotline,
and stays open unless somebody sets them. A known bug, a missing count and the formatting go
along.

**Spec:** the *(proposed)* rows in [config-and-sources.md](../specs/config-and-sources.md)
(CFG-22 to CFG-24), [http-and-tools.md](../specs/http-and-tools.md) (HTTP-21, HTTP-23 and
HTTP-24 reworded, HTTP-54 to HTTP-59) and [skills.md](../specs/skills.md) (SKL-69, SKL-45 reworded), listed per sub-issue
below. The HTTP numbers start at 54 because the epic #190 (PR #191) takes the three after HTTP-50.

## Decisions

- **D1. quick-mcp's sign-in, as it is (Dr K, #183).** kb adds kubed-mcp's `TokenAuth()` and
  `OidcAuth()` to its server and to its config load, and takes their `auth` and `oidc` sections
  unchanged (CFG-22, CFG-23). kb writes no check of its own, reads no header, claim or token, and
  subclasses neither section. The kubed-mcp floor moves to 0.17.0 (`>=0.17.0,<0.18`).
- **D2. Off by default (Dr K).** With nothing set, mcp-kb is as open as before, and on stdio
  nothing is checked whatever is set (HTTP-23). With `auth.token`, `oidc` or both, `/mcp`
  refuses a request whose bearer does not get in (HTTP-54).
- **D3. Everybody who gets in sees the same (Dr K).** Who the caller is changes no scope, library,
  body or instructions (HTTP-55). Showing different people different libraries is out of scope.
- **D4. The probes stay open (Dr K, #183).** `/health`, `/started` and `/ready` answer without a
  bearer. My call: so does `/openapi.yaml`, which describes the surface and nothing in the
  catalogue (HTTP-56). Both of kb's routes are FastMCP `custom_route`s today, which kubed-mcp's
  AUTH-13 never checks, so a route kb wants checked has to move to `mcp.route` or check
  `principal()` itself.
- **D5. `/reindex` asks for the bearer `/mcp` asks for (Dr K).** With sign-in set, only a caller
  who could read can force a refetch (HTTP-58), and kb's document declares a bearer scheme on
  `/reindex` (HTTP-59). With nothing set it is open, as now (HTTP-24, HTTP-21). How it is checked
  is #183's to choose: `mcp.route` with `include_in_schema=False`, so kubed-mcp's own document
  still leaves it out (HTTP-18), or the `custom_route` it is now, refusing when kubed-mcp's
  `principal()` is None. Either way the `401`, its header and its body are kubed-mcp's AUTH-13
  refusal. My call: kb's document declares one `http` `bearer` scheme whether the token, `oidc` or
  both are set, since a caller sends either as a bearer; the lint copy and the wiki's Endpoints
  page show the document with sign-in set, and the page says those parts apply only then
  (HTTP-22). #183 took the `mcp.route` way.
- **D6. A token only works when the gateway passes it on (Dr K).** agentgateway strips the bearer
  once it has checked it, unless the route's policy has `backend.auth.passthrough`. The wiki's
  Agentgateway and Deployment pages say so; it is operating advice, not a requirement.
- **D7. kb checks the prefixed description itself (Dr K).** Under a prefix, kb leaves out of its
  indexes and hints a skill whose description, prefixed through the facade's `gateway.prefixed`,
  is longer than SKL-45's 1,024 characters (SKL-69). It asks kubed-mcp nothing, so no quick-mcp
  change is needed. That is the one way a prefix breaks a skill that anyone has seen; a skill a
  prefix breaks some other way, and kb's rewritten names under a prefix, are still named (SKL-45).
  The `xfail` mark on `test_a_skill_one_prefix_cannot_build_is_named_nowhere_under_it` goes.
  My calls: the description measured is the one served, the frontmatter as written (SKL-60); no
  check runs without a prefix; and under that prefix the skill is absent to kb's indexes and hints
  alike, left out of every index's skill count, and a read of its directory fails as an absent
  skill's does (SKL-35); the instructions' skill names (INS-12) leave it out too, through the
  same check, since kb lists them from the same catalogue; and a live edit to a description
  reaches the check at the next rebuild, as it reaches a listing (SRC-24).
- **D8. Rules are counted like agents (#185, Dr K).** A top-level `rules`, one for each library and
  one for each plugin, one for each `rule://` address, skipped rules counted out, and the existing
  fields unchanged (HTTP-57). My call: the `library <name> is serving …` line names rules as it
  names agents, so an operator sees a rule stop being served in the log too.
- **D9. Formatting last (Dr K).** #182 formats every file once, so it comes after everything else
  here. #191, which it would have put in conflict, is in `main` and merged into `issue-186`.
- **D10. `/health` shows its whole report to anybody (Dr K).** A stranger reads library, plugin
  and fetch names, never a file's contents (HTTP-56). kb's `CatalogueHealth` reads no caller.
- **D11. The wiki pointer (my call).** Each sub-issue commits its wiki edits on a wiki branch of
  its own and points `wiki` at it. When a pull request into `issue-186` finds the pointer moved
  by a sibling, its agent merges the commit `issue-186` points at into its own wiki branch, inside
  `wiki/`, and points `wiki` at that merge, so the pointer holds both.

## Waves

Each sub-issue leaves `issue-186` working, with its own tests, spec rows, wiki pages and changelog
lines.

### Wave 1, side by side: #183, #184 and #185

They change different files, except `spec/builder.py` (#183 the document's `security` and
`/reindex`, #185 the `Health`, `LibraryStatus` and `PluginStatus` counts) and `AGENTS.md` (#183
the house rule, #184 the N15 line, #185 the `/health` paragraph), whose lines are apart.

**#183, Add quick-mcp's sign-in, off by default.** Makes true: CFG-22, CFG-23, CFG-24, HTTP-21,
HTTP-23, HTTP-24, HTTP-54, HTTP-55, HTTP-56, HTTP-58 and HTTP-59.

- `pyproject.toml`: the kubed-mcp floor (D1).
- `config.py`: `TokenAuth()` and `OidcAuth()` in `load()`'s components, their sections in
  `schema()`; `app.py`: the same components in the load it makes and on the `QuickMCP`.
  `config.schema.json` and the generated wiki pages regenerated.
- `routes.py`: `/reindex` checked as D5 says; its comments and docstrings, and `/openapi.yaml`'s,
  no longer say there is no auth. `spec/builder.py`: the bearer scheme and `/reindex`'s `401`
  while sign-in is set (HTTP-59), so `build_spec` learns whether it is; `security: []` otherwise.
- Tests over a real HTTP server (as `tests/test_header_scope.py` runs one): nothing set lets in a
  request with no bearer on `/mcp` and `/reindex`; a token, a whole `oidc` and both refuse one on
  each with `401`, rebuild nothing on a refused `/reindex`, and let a good bearer in; the probes,
  `/health`'s whole body and `/openapi.yaml` still answer without one; with `server.openapi` on,
  kubed-mcp's document still has no `/reindex`; a half-set `oidc` stops the start; no token in a
  log line or a `/health` body.
- Docs: `AGENTS.md`'s "No auth on this server, by design" rewritten to D1 to D5 and D10, and the layout
  rows for `config.py` and `routes.py`; the wiki's `notes/Endpoints.notes.md` or the generator
  for the "Nothing here is authenticated" text, Deployment (its "the server has no auth" line) and
  Agentgateway (D6); a changelog line under Added.
- Overtakes no other open issue.

**#184, An index names a skill that can't be read under a gateway prefix.** Makes true: SKL-69,
SKL-45 as reworded, and INS-12's sentence on a prefix.

- `mcp/resources.py`, where the indexes and hints already read the request's prefix, and
  `mcp/instructions.py`, from the prefix the hook is handed in `Resolved.prefix`: the skills D7
  leaves out under it. Any pure part that goes in `catalogue/` takes the prefixed text, or a
  function that makes it, and imports nothing of kubed-mcp's (`tests/test_boundaries.py`).
- The `xfail` mark goes from `tests/test_skills_extension.py`, and a test holds the other half:
  the same skill is named and reads with no prefix and under a prefix short enough. `AGENTS.md`'s
  N15 sentence says what is left: another cause of a prefix-only failure, and rewritten names.
- A changelog line under Fixed: an index under a gateway prefix no longer names a skill that
  cannot be read there.
- Overtakes no other open issue.

**#185, Count the rules on /health.** Makes true: HTTP-8's `rules` row and HTTP-57, its log line
included.

- `health.py` (the top-level count), `mcp/skills.py` (each library's and each plugin's, beside
  `agents`), `spec/builder.py` (`Health`, `LibraryStatus`, `PluginStatus`); the generated
  Endpoints page if it carries the schema. A test serves a plugin in two libraries and one with a
  rule file the plugin layer skips.
- `catalogue/snapshot.py`: the counts seeded from the harvest, and `log_changes`, whose
  `library <name> is serving …` line names rules as it names agents.
- `AGENTS.md`'s `/health` paragraph names the rule count; a changelog line under Added.
- `rules` goes beside `agents`, before the `marketplaces` that #191 added in `health.py`, as in
  HTTP-8's table. A `listed` plugin (HTTP-52) has no `rules`, as it has no other count, so
  `PluginStatus` does not require it there.
- Overtakes no other open issue.

### Wave 2: #182, format the code and check it in CI

Starts once wave 1 has merged into `issue-186`. #191 is already in `main` and merged here; merge
`main` again first if it has moved.

- `pyproject.toml`: a ruff floor and `[tool.ruff.format]` that keeps ruff away from Markdown, as
  Hotline has it.
- One commit of `ruff format .` alone, listed by its full hash in `.git-blame-ignore-revs`;
  `CONTRIBUTING.md` says how to run the check. No changelog line (`no changelog`).
- **A step for Dr K:** no agent can commit under `.github/`. After the formatting commit and
  before the review, he adds to `.github/workflows/test.yml`, right after the `Lint` step:

  ```yaml
      - name: Format
        run: ruff format --check .
  ```

- Overtakes no other open issue.

## When it is done

The epic's pull request is marked ready once all four have ended, #182 included. Then it is
checked against D1 to D11 and the epic's done-when: nothing set is as open as before; a token or an
issuer refuses a stranger on `/mcp`; no test carries an `xfail` mark; CI checks the formatting.
#172, the fifth part, merged into `main` by itself before this branch began, so nothing of it is built here.
