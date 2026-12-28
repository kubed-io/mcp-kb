"""The OpenAPI description of the HTTP surface.

The surface kb owns is one plain route outside the MCP protocol,
`POST /reindex`. `/health`, `/started` and `/ready` are kubed-mcp's, and only
its own document describes them, with `server.openapi` on; what kb adds to
`/health` is its catalogue report, the `Health` schema here, which `/reindex`
answers with too. There is no tool
schema to derive a request body from, the way the sibling `selenium-flow`
derives its browser actions'. What is
described here is entirely the response shape, kept level with `health.py`'s
`report()` and `snapshot.py`'s status entries by hand; `tests/test_openapi.py`
is what catches them drifting.

`title`/`description` come from the installed distribution's metadata rather
than a parse of `pyproject.toml`: this runs inside the deployed image too, at
server registration, where there is no `pyproject.toml` to open, and
`importlib.metadata` is what `setuptools_scm` already derives the real
version from.

The same version names the MCP server (`server.py`), so the document and the
handshake never disagree.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, metadata

DIST_NAME = "kubed-mcp-kb"

# The server's own name everywhere else -- the FastMCP instance, the console
# script, the image -- so the document calls itself that, not the distribution
# name a client never sees.
TITLE = "mcp-kb"

FALLBACK_DESCRIPTION = (
    "An MCP knowledge base: skills, prompts and agent material collected from "
    "git, WebDAV and folders into one catalogue, served as resources, or as "
    "tools for clients without them."
)

# What the committed openapi.yaml carries instead of a real version: required,
# but a real one would churn the file on every commit.
PLACEHOLDER_VERSION = "0.0.0"


def _info() -> tuple[str, str]:
    """(description, version), from the installed package when there is one."""
    try:
        found = metadata(DIST_NAME)
    except PackageNotFoundError:
        return FALLBACK_DESCRIPTION, PLACEHOLDER_VERSION
    return found["Summary"] or FALLBACK_DESCRIPTION, found["Version"]


def package_version() -> str:
    """kb's own version: the one the OpenAPI document and the MCP server share."""
    return _info()[1]


def _field(kind: str, desc: str, **extra) -> dict:
    return {"type": kind, "description": desc, **extra}


SKIPPED = {
    "type": "array",
    "description": (
        "Present when this plugin ships something the address space has no room "
        "for. Each entry is left out while the rest of the plugin serves: a "
        "library file whose address lies inside one of the plugin's own skills or"
        " is named `_index.md` or `_files.md`; a skill whose frontmatter `name` "
        "breaks the Agent Skills naming rule or differs from its directory, or "
        "that a skill before it already serves at that address; a skill folder "
        "the plugin layer does not load, with its reason (such as the Agent "
        "Skills limits); a prompt whose name a prompt before it already has, or "
        "whose file does not parse or cannot be read; an agent file the plugin "
        "layer refuses, with its reason (no frontmatter or none JSON can carry, "
        "an unusable name, a blank description, a name an earlier file of this "
        "plugin already serves, bytes that are not UTF-8), or that kb cannot "
        "read. One row per path; the server's own reason first. A clash with "
        "another plugin is not listed here but under the library: `renamed` or "
        "`unserved` for a prompt or an agent, `conflicts` for a skill or a file."
    ),
    "items": {
        "type": "object",
        "required": ["path", "reason"],
        "properties": {
            "path": _field(
                "string", "The file or skill directory, relative to the plugin root."
            ),
            "reason": _field("string", "Why it is not served."),
        },
    },
}

_FROM_TO = {
    "from": _field("string", "What upstream's `SKILL.md` has."),
    "to": _field("string", "What the server serves in its place."),
}

_FOLDER_FROM_TO = {
    "from": _field("string", "The folder's name upstream."),
    "to": _field("string", "The folder's name the server serves."),
}

CORRECTED = {
    "type": "array",
    "description": (
        "Present when not empty: each skill of this plugin served corrected, "
        "because its git or WebDAV export rewrote what the plugin layer would "
        "refuse in its `SKILL.md` frontmatter, and the plugin layer serves it. "
        "A skill corrected and then refused for another reason is under "
        "`skipped` instead. Read when the catalogue is built, so a live "
        "correction shows from the next refresh; each row is logged once, at "
        "`INFO`, when it first appears."
    ),
    "items": {
        "type": "object",
        "required": ["path"],
        "properties": {
            "path": _field(
                "string",
                "The skill directory, relative to the plugin root; `.` for a "
                "plugin that is the skill.",
            ),
            "folder": {
                "type": "object",
                "description": (
                    "Present when the skill's folder was renamed: its upstream "
                    "and its served name."
                ),
                "required": ["from", "to"],
                "properties": _FOLDER_FROM_TO,
            },
            "name": {
                "type": "object",
                "description": "Present when the skill's `name` was corrected.",
                "required": ["from", "to"],
                "properties": _FROM_TO,
            },
            "values": {
                "type": "array",
                "description": "Present when frontmatter values were converted.",
                "items": {
                    "type": "object",
                    "required": ["key", "from", "to"],
                    "properties": {
                        "key": _field(
                            "string",
                            "The dotted path to the value (`metadata.verified`, a "
                            "list item by its index).",
                        ),
                        **_FROM_TO,
                    },
                },
            },
        },
    },
}

# One entry per fetch: a tree materialised once, however many plugins read it.
FETCH_STATUS = {
    "type": "object",
    "description": (
        "One materialised tree, keyed under `fetches` by its fetch key -- the "
        "plugin address without its subdirectory. `built` and `fingerprint` "
        "describe the tree being served and are absent only when `status` is "
        "`failed`. `live`, `revalidated`, `fetched` and `cooling` appear only "
        "for a `cache: live` source -- one that revalidates files against a "
        "WebDAV server between harvests."
    ),
    "required": ["status"],
    "properties": {
        "status": {"type": "string", "enum": ["ok", "stale", "failed"]},
        "built": _field(
            "string",
            "When the tree served was materialised. Unchanged while `stale`: a "
            "failed refresh does not touch what is on disk.",
        ),
        "fingerprint": _field(
            "object",
            "A cheap summary of the tree, which a refresh re-takes and compares "
            "to decide whether to rebuild. Its keys are the backend's own and "
            "are not a contract: a `file://` fetch counts `files` and `bytes` "
            "and takes the `newest` mtime, git reports the exported `commit` "
            "with the `ref` it was resolved from and the `remote` tip that ref "
            "names now, WebDAV the `exported` and `remote` ETag digests with a "
            "file count for each.",
            additionalProperties=True,
        ),
        "live": _field(
            "boolean",
            "Present and true only for a `cache: live` source, whether or "
            "not a read has happened yet.",
        ),
        "error": _field(
            "string",
            "Present when `stale` (why the last refresh failed, while the "
            "previous good tree keeps serving) or `failed` (why nothing was "
            "ever materialised).",
        ),
        "revalidated": _field(
            "integer",
            "Live fetches only: files compared against the server's listing "
            "since this snapshot was built.",
        ),
        "fetched": _field(
            "integer",
            "Live fetches only: of those, the ones that had moved and were "
            "downloaded again.",
        ),
        "cooling": _field(
            "boolean",
            "Live fetches only: present and true while a failed "
            "revalidation has this fetch's background revalidation suspended.",
        ),
    },
}

# One entry per plugin, declared or read out of a marketplace.
PLUGIN_STATUS = {
    "type": "object",
    "description": (
        "One plugin, keyed under `plugins` by its id: its config name, or "
        "`<entry>@<marketplace>` for a marketplace entry. `skills`, `prompts`, "
        "`agents`, `rules`, `files` and `built` are the plugin's own, "
        "independent of which libraries serve it, and are absent when "
        "`status` is `failed` or `listed`; `root` is absent when it is "
        "`listed`: no library holds the plugin, so nothing of it was fetched."
    ),
    "required": [
        "status",
        "fetch",
        "category",
        "tags",
        "keywords",
        "libraries",
    ],
    # HTTP-52: a listed plugin was never fetched, so it has no root.
    "if": {"properties": {"status": {"const": "listed"}}},
    "else": {"required": ["root"]},
    "properties": {
        "status": {"type": "string", "enum": ["ok", "failed", "listed"]},
        "fetch": _field("string", "The key of the fetch this plugin is read from."),
        "root": _field(
            "string",
            "The plugin's directory inside its fetch; empty at the tree's root. "
            "Absent when `status` is `listed`.",
        ),
        "category": {
            "type": ["string", "null"],
            "description": "The plugin's category, or null when it declares none.",
        },
        "tags": {"type": "array", "items": {"type": "string"}},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "version": _field("string", "Present when the plugin declares one."),
        "libraries": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The libraries that hold this plugin, in config order. One whose "
                "`conflicts` names it leaves it out."
            ),
        },
        "skills": _field(
            "integer",
            "Skills the plugin layer serves for this plugin, from the first "
            "library that adds it; 0 when no library adds it.",
        ),
        "prompts": _field(
            "integer",
            "Prompts the plugin layer serves for this plugin, from the first "
            "library that adds it; 0 when no library adds it.",
        ),
        "files": _field("integer", "Library-level files this plugin yields."),
        "agents": _field(
            "integer",
            "Agents the plugin layer serves for this plugin, from the first "
            "library that adds it; 0 when no library adds it.",
        ),
        "rules": _field(
            "integer",
            "Rules the plugin layer serves for this plugin, from the first "
            "library that adds it; 0 when no library adds it.",
        ),
        "built": _field("string", "When this generation harvested the plugin."),
        "error": _field(
            "string",
            "Present when `failed`: its fetch failed, its directory is not in "
            "the tree, or its manifest does not parse.",
        ),
        "skipped": SKIPPED,
        "corrected": CORRECTED,
        "notes": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Present when not empty: what the server noticed in the "
                "plugin's own files without failing it -- its manifest's or "
                "marketplace entry's defects, such as a path without its `./` "
                "or a `commands` item that names no file, a default folder a "
                "replacing key leaves unread, and an `.mcp.json` or "
                "`mcpServers` file that does not parse."
            ),
        },
    },
}

# One entry per configured library.
LIBRARY_STATUS = {
    "type": "object",
    "description": (
        "One configured library, keyed under `libraries` by its name. The "
        "counts are what it serves right now, summed over its plugins."
    ),
    "required": [
        "description",
        "categories",
        "plugins",
        "skills",
        "prompts",
        "agents",
        "rules",
        "files",
    ],
    "properties": {
        "description": _field("string", "The library's description, from the config."),
        "plugins": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The plugin ids this library resolved to: its marketplace's "
                "entries, then its `plugins:`, then its selector's matches, then "
                "the plugins those depend on. One left out for a conflict is under "
                "`conflicts` instead."
            ),
        },
        "categories": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The categories this library lists in its config: a category "
                "scope selects the library by any of them."
            ),
        },
        "skills": _field("integer", "Skills served in this library."),
        "prompts": _field("integer", "Prompts served in this library."),
        "files": _field("integer", "Library-level files served in this library."),
        "agents": _field("integer", "Agents served in this library."),
        "rules": _field("integer", "Rules served in this library."),
        "error": _field(
            "string",
            "Present when part of the library could not be resolved: "
            "`marketplace <name> could not be read` when its marketplace's "
            "catalogue could not be read (the marketplace's own `error` says "
            "why), or a named plugin does not exist, joined by `; `. The rest "
            "of the library serves.",
        ),
        "conflicts": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": (
                "Present when a plugin of this library would serve a skill's or a "
                "file's address an earlier plugin of it already serves, or when "
                "the plugin layer refuses it. Keyed by plugin id; that plugin is "
                "not under `plugins`, is not served in this library, and serves "
                "normally in any other."
            ),
        },
        "dependencies": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
            "description": (
                "Present when not empty: each plugin this library pulled in as "
                "a dependency, mapped to the plugins that asked for it."
            ),
        },
        "unresolved": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["plugin", "dependency", "reason"],
                "properties": {
                    "plugin": {"type": "string"},
                    "dependency": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
            "description": (
                "Present when not empty: each dependency that names no plugin a "
                "declared marketplace or plugin answers to, or that crosses "
                "marketplaces without being allowed. The plugin that asked for it "
                "still serves."
            ),
        },
        "renamed": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": (
                "Present when a later plugin's agent or prompt took "
                "`<name>@<plugin>`: keyed by the served name for an agent and by "
                "`prompt:` and the served name for a prompt, the value says who "
                "has the short one."
            ),
        },
        "unserved": {
            "type": "array",
            "description": (
                "Present when not empty: agents and prompts this library does not "
                "serve, because their renamed name or their address is taken too."
            ),
            "items": {
                "type": "object",
                "required": ["plugin", "kind", "path", "reason"],
                "properties": {
                    "plugin": _field("string", "The plugin id."),
                    "kind": {
                        "type": "string",
                        "enum": ["agent", "prompt"],
                        "description": "What the file is.",
                    },
                    "path": _field("string", "The file, relative to the plugin root."),
                    "reason": _field("string", "Why it is not served."),
                },
            },
        },
    },
}

# One entry per configured marketplace.
MARKETPLACE_STATUS = {
    "type": "object",
    "description": (
        "One configured marketplace, keyed under `marketplaces` by its "
        "configured name, which is the one plugin ids and libraries use."
    ),
    "required": ["fetch", "plugins"],
    "properties": {
        "fetch": _field("string", "The key of the fetch its catalogue is read from."),
        "plugins": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The ids of the plugins its catalogue lists, in catalogue "
                "order; empty when the catalogue could not be read."
            ),
        },
        "skipped": {
            "type": "array",
            "description": (
                "Present when the catalogue lists entries this server does not "
                "install: `npm`, `archive` and `command` sources, and entries "
                "that are malformed."
            ),
            "items": {
                "type": "object",
                "required": ["plugin", "reason"],
                "properties": {
                    "plugin": _field("string", "The entry's name, or `?`."),
                    "reason": _field("string", "Why it is not installed."),
                },
            },
        },
        "error": _field(
            "string",
            "Present when the catalogue could not be read: the fetch has no "
            "tree, the marketplace's directory is not in it, no "
            "`marketplace.json` is there, or the file does not parse. Logged "
            "at `WARNING` when it appears or changes.",
        ),
        "name": _field(
            "string",
            "Present when the catalogue's own `name` differs from the configured one.",
        ),
    },
}

HEALTH = {
    "type": "object",
    "description": (
        "The catalogue report, `components.catalogue` of `/health`. Always 200: "
        "a fetch, a plugin or a marketplace that failed to load is reported "
        "inside `fetches`, `plugins` and `marketplaces`, never raised as a "
        "failed request."
    ),
    "required": [
        "status",
        "generation",
        "built",
        "skills",
        "prompts",
        "agents",
        "rules",
        "marketplaces",
        "libraries",
        "plugins",
        "fetches",
    ],
    "properties": {
        "status": {
            "type": "string",
            "enum": ["ok", "degraded"],
            "description": (
                "`degraded` when a library lacks a plugin it should serve: it has "
                "`conflicts` or an `error`, or a plugin of it is `failed`. The "
                "answer is 200 either way, and the rest serves."
            ),
        },
        "generation": _field(
            "integer", "Rebuilds served since the process started, from 0."
        ),
        "built": _field("string", "When the current snapshot was assembled."),
        "skills": _field("integer", "Skills in the current index."),
        "prompts": _field("integer", "Prompts currently served."),
        "agents": _field("integer", "Agents currently served, across libraries."),
        "rules": _field("integer", "Rules currently served, across libraries."),
        "marketplaces": {
            "type": "object",
            "additionalProperties": {"$ref": "#/components/schemas/MarketplaceStatus"},
            "description": "One entry per configured marketplace, keyed by name.",
        },
        "libraries": {
            "type": "object",
            "additionalProperties": {"$ref": "#/components/schemas/LibraryStatus"},
            "description": "One entry per configured library, keyed by name.",
        },
        "plugins": {
            "type": "object",
            "additionalProperties": {"$ref": "#/components/schemas/PluginStatus"},
            "description": (
                "One entry per plugin, declared or read out of a marketplace, "
                "keyed by id."
            ),
        },
        "fetches": {
            "type": "object",
            "additionalProperties": {"$ref": "#/components/schemas/FetchStatus"},
            "description": "One entry per materialised tree, keyed by fetch key.",
        },
    },
}

REINDEX = {
    "allOf": [
        {"$ref": "#/components/schemas/Health"},
        {
            "type": "object",
            "required": ["rebuilt"],
            "properties": {
                "rebuilt": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Fetch keys rebuilt this pass -- every fetch, since "
                        "this endpoint always forces one, whether or not its "
                        "content moved."
                    ),
                }
            },
        },
    ]
}

REINDEX_ERROR = {
    "type": "object",
    "required": ["status", "error"],
    "properties": {
        "status": {"type": "string", "const": "error"},
        "error": _field(
            "string",
            "A fixed message: a refresh raised outside build_fetch's own "
            "per-fetch failure handling -- the one case this manual "
            "recovery lever can still fail at. The exception itself, with "
            "its traceback, goes to the server log, never this body.",
        ),
    },
}


UNAUTHORIZED = {
    "type": "object",
    "required": ["error", "detail"],
    "properties": {
        "error": {
            "type": "string",
            "const": "unauthorized",
            "description": "Always `unauthorized`.",
        },
        "detail": {
            "type": ["string", "null"],
            "description": "Always null: the refusal says nothing of why.",
        },
    },
}

BEARER_SCHEME = {
    "type": "http",
    "scheme": "bearer",
    "description": (
        "The bearer `/mcp` takes: the `auth.token` the server was started with, "
        "or a JWT its `oidc` issuer signed."
    ),
}

UNAUTHORIZED_RESPONSE = {
    "description": "No bearer, or one the server does not accept.",
    "headers": {
        "WWW-Authenticate": {
            "description": "Always `Bearer`.",
            "schema": {"type": "string", "const": "Bearer"},
        }
    },
    "content": {
        "application/json": {"schema": {"$ref": "#/components/schemas/Unauthorized"}}
    },
}


def build_spec(sign_in: bool = False) -> dict:
    """Assemble the OpenAPI 3.1 document for `/reindex`.

    With ``sign_in`` the document also declares the bearer `/reindex` then asks
    for (HTTP-59); without it none of that exists (HTTP-21).

    3.1 for the same reason the sibling picks it: a strict superset of JSON
    Schema, so a future request schema drawn from a pydantic model never needs
    down-converting to fit.
    """
    description, version = _info()
    return {
        "openapi": "3.1.0",
        "info": {
            "title": TITLE,
            "version": version,
            "description": description,
            "license": {"name": "MIT", "identifier": "MIT"},
        },
        # One server, never none: redocly's recommended rules flag an empty
        # list. Never a deployment's address either (HTTP-50).
        "servers": [
            {
                "url": "http://localhost:8000",
                "description": "A local install: the Quick start's address.",
            },
        ],
        "tags": [{"name": "ops", "description": "Operational endpoints."}],
        # Explicit, not merely absent, and empty even with sign-in set: this
        # document and the probes answer without a bearer, and a linter that
        # flags an operation with no `security` key cannot tell "nobody
        # declared one" from "one was declared and it is none".
        "security": [],
        "paths": {
            "/reindex": {
                "post": {
                    "operationId": "reindex",
                    "summary": "Rebuild every fetch now.",
                    "description": (
                        "Re-reads exactly this generation's fetches: the "
                        "marketplaces' and those of the plugins a library holds. "
                        "That is what the background refresh loop "
                        "would do on its own; it returns the catalogue report plus "
                        "`rebuilt`. "
                        "Takes no input. With `auth.token` or `oidc` set it "
                        "takes the bearer `/mcp` takes; with neither it is open."
                    ),
                    "tags": ["ops"],
                    **({"security": [{"bearer": []}]} if sign_in else {}),
                    "responses": {
                        "200": {
                            "description": "The catalogue after the rebuild.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Reindex"}
                                }
                            },
                        },
                        **({"401": UNAUTHORIZED_RESPONSE} if sign_in else {}),
                        "500": {
                            "description": (
                                "The rebuild raised something no fetch's own "
                                "failure handling turned into a stale or "
                                "failed record."
                            ),
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "#/components/schemas/ReindexError"
                                    }
                                }
                            },
                        },
                    },
                }
            },
        },
        "components": {
            "schemas": {
                "Health": HEALTH,
                "Reindex": REINDEX,
                "ReindexError": REINDEX_ERROR,
                "MarketplaceStatus": MARKETPLACE_STATUS,
                "LibraryStatus": LIBRARY_STATUS,
                "PluginStatus": PLUGIN_STATUS,
                "FetchStatus": FETCH_STATUS,
                **({"Unauthorized": UNAUTHORIZED} if sign_in else {}),
            },
            **({"securitySchemes": {"bearer": BEARER_SCHEME}} if sign_in else {}),
        },
    }
