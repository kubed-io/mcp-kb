# Sign in through quick-mcp, and a cleanup round: epic plan

> **History.** Proposed for the epic #186, on its branch `issue-186`, read against `main` after
> #172 merged (PR #188) and against kubed-mcp 0.17.0, which shipped quick-mcp's sign-in
> (kubed-io/quick-mcp#261). The design is the epic's and its sub-issues' (#183, #184, #185, #182),
> as Dr K wrote them. It changes an earlier decision: mcp-kb had no sign-in by design, and Dr K
> asked on 2026-12-26 for selenium-flow, Hotline and mcp-kb to sign in the same way. Each
> sub-issue writes its own step plan; this one holds the decisions and the order. Nothing here is
> built yet.

**Goal:** mcp-kb can ask callers to sign in, with the same settings as selenium-flow and Hotline,
and stays open unless somebody sets them. A known bug, a missing count and the formatting go
along.

**Spec:** the *(proposed)* rows in [config-and-sources.md](../specs/config-and-sources.md)
(CFG-22 to CFG-24), [http-and-tools.md](../specs/http-and-tools.md) (HTTP-23 reworded, HTTP-54 to
HTTP-57) and [skills.md](../specs/skills.md) (SKL-69, SKL-45 reworded), listed per sub-issue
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
- **D5. `/reindex` (open).** What it asks of a caller once sign-in is set is Dr K's call
  (`reindex-signin`). HTTP-24 and HTTP-21 hold until then.
- **D6. A token only works when the gateway passes it on (Dr K).** agentgateway strips the bearer
  once it has checked it, unless the route's policy has `backend.auth.passthrough`. The wiki's
  Agentgateway and Deployment pages say so; it is operating advice, not a requirement.
- **D7. N15 (open).** Under a gateway prefix, kb's indexes and hints name only what reads there
  (SKL-69). How kb learns which skills a prefix stops from building is Dr K's call (`n15-fix`).
  My recommendation: kb checks each skill's prefixed description against SKL-45's 1,024
  characters itself, through the facade's `gateway.prefixed`. The other way is a public read of a
  request's build from kubed-mcp, which needs a quick-mcp change and release first. Either way the
  `xfail` mark on `test_a_skill_one_prefix_cannot_build_is_named_nowhere_under_it` goes. kb's
  rewritten names under that prefix may still name the skill (SKL-45).
- **D8. Rules are counted like agents (#185).** A top-level `rules` and one for each library, one
  for each `rule://` address, skipped rules counted out, and the existing fields unchanged
  (HTTP-57). Whether each plugin gets `rules` too is Dr K's call (`rules-per-plugin`).
- **D9. Formatting last (Dr K).** #182 formats every file once, so it comes after everything else
  here and after #191 is in `main` and merged into `issue-186`. Before that it would put #191 in
  conflict.

## Waves

Each sub-issue leaves `issue-186` working, with its own tests, spec rows, wiki pages and changelog
lines.

### Wave 1, side by side: #183, #184 and #185

They change different files, except `spec/builder.py` (#183 the document's `security`, #185 the
`Health` and `LibraryStatus` counts) and `AGENTS.md` (#183 the house rule, #184 the N15 line),
whose lines are apart.

**#183, Add quick-mcp's sign-in, off by default.** Makes true: CFG-22, CFG-23, CFG-24, HTTP-23,
HTTP-54, HTTP-55, HTTP-56, and HTTP-24 and HTTP-21 as `reindex-signin` settles them.

- `pyproject.toml`: the kubed-mcp floor (D1).
- `config.py`: `TokenAuth()` and `OidcAuth()` in `load()`'s components, their sections in
  `schema()`; `app.py`: the same components in the load it makes and on the `QuickMCP`.
  `config.schema.json` and the generated wiki pages regenerated.
- `routes.py` and `spec/builder.py`: the comments and docstrings that say there is no auth, and
  what `/reindex` and the document declare under `reindex-signin`.
- Tests over a real HTTP server (as `tests/test_header_scope.py` runs one): nothing set lets in a
  request with no bearer; a token or a whole `oidc` refuses one, and the probes and
  `/openapi.yaml` still answer; a half-set `oidc` stops the start; no token in a log line.
- Docs: `AGENTS.md`'s "No auth on this server, by design" rewritten to D1 to D4, and the layout
  rows for `config.py` and `routes.py`; the wiki's `notes/Endpoints.notes.md` or the generator
  for the "Nothing here is authenticated" text, Deployment (its "the server has no auth" line) and
  Agentgateway (D6); a changelog line under Added.
- Overtakes no other open issue.

**#184, An index names a skill that can't be read under a gateway prefix.** Makes true: SKL-69,
and SKL-45 as reworded. Waits for `n15-fix`.

- `mcp/resources.py` (the indexes and hints) and, by the answer, `mcp/skills.py`.
- The `xfail` mark goes from `tests/test_skills_extension.py`; `AGENTS.md`'s N15 sentence says
  what is left (rewritten names).
- Internal: no changelog line, unless the fix shows in a served index, which it does: a Fixed line.
- Overtakes no other open issue.

**#185, Count the rules on /health.** Makes true: HTTP-8's `rules` row and HTTP-57, and HTTP-9 by
`rules-per-plugin`.

- `health.py` (the top-level count), `mcp/skills.py` (each library's, and each plugin's by the
  answer), `spec/builder.py` (`Health`, `LibraryStatus`, perhaps `PluginStatus`); the generated
  Endpoints page if it carries the schema.
- `AGENTS.md`'s `/health` paragraph names the rule count; a changelog line under Added.
- #191 adds `marketplaces` beside `agents` in `health.py` and in HTTP-8's table: whichever merges
  second takes both lines.
- Overtakes no other open issue.

### Wave 2: #182, format the code and check it in CI

Starts once wave 1 has merged into `issue-186`, #191 is in `main`, and `main` is merged into
`issue-186`.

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
checked against D1 to D9 and the epic's done-when: nothing set is as open as before; a token or an
issuer refuses a stranger on `/mcp`; no test carries an `xfail` mark; CI checks the formatting.
#172, the fifth part, merged into `main` by itself and is not on this branch.
