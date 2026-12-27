"""The config: sources, plugins and libraries, validated before anything is read.

One composed config, loaded once by kubed-mcp's ``load_config``. Its root is
this module's ``Config``; its sections are kubed-mcp's ``server``,
``telemetry`` and ``delivery``, the first two as ``Server`` and ``Telemetry``
with kb's defaults and kb's guard. Every item is set from the YAML file named
by ``CONFIG_FILE`` or ``--config-file``, from its environment variable or with
its flag; a flag beats the variable, which beats the file, which beats the
default. A typo'd key is an error rather than silently ignored, because a
config that serves nothing is the worst failure a config file has. The
composition is also the published schema: ``config.schema.json`` is
``schema()`` and a test fails when the two drift.

============================  ====================  ======================  =====================
Item                          Env                   Flag                    Default
============================  ====================  ======================  =====================
the file                      ``CONFIG_FILE``       ``--config-file``       none
``sources``                   ``KB_SOURCES``        ``--sources``           ``[]``
``marketplaces``              ``KB_MARKETPLACES``   ``--marketplaces``      ``[]``
``plugins``                   ``KB_PLUGINS``        ``--plugins``           ``[]``
``libraries``                 ``KB_LIBRARIES``      ``--libraries``         ``[]``
``cache_dir``                 ``CACHE_DIR``         ``--cache-dir``         ``/var/cache/mcp-kb``
``transport``                 ``TRANSPORT``         ``--transport``         ``stdio``
``server.host``               ``HOST``              ``--host``              ``0.0.0.0``
``server.port``               ``PORT``              ``--port``              ``8000``
``logging.level``             ``LOG_LEVEL``         ``--log-level``         ``INFO``
``server.graceful_timeout``   ``GRACEFUL_TIMEOUT``  ``--graceful-timeout``  ``15``
``server.openapi``            ``OPENAPI``           ``--openapi``           ``false``
``telemetry.*``               ``TELEMETRY_*``       ``--telemetry-*``       kubed-mcp's
``delivery.*``                ``DELIVERY_*``        ``--delivery-*``        none
============================  ====================  ======================  =====================

A list read from an env var or a flag is JSON, and replaces the file's list
whole. The image names its file with ``CONFIG_FILE=/etc/mcp-kb/config.yaml``;
outside it, no file is read unless one is named.

Four lists and two sections of kb's own, each answering one question:

- a **source** is a backend, named once: where bytes come from and how to log
  in. A plugin never carries a credential, so a token is declared in exactly
  one place however many plugins read through it.
- a **marketplace** is somebody else's catalogue of plugins, named once at an
  address under a source: what a library can pick by entry, and with
  ``library: true`` a library of its own name.
- a **plugin** is a folder of skills and prompts -- a path under a source,
  written as ``<source>://<path>[//<subdir>][?ref=…]``, carrying Claude's
  marketplace-entry metadata (``category``, ``tags``, ``keywords``,
  ``version``) so a plugin declared here and one read out of a marketplace are
  the same kind of thing.
- a **library** is a saved query over plugins, and the first segment of every
  URI served: a marketplace's entries, a list of plugin ids, or a
  ``pluginSelector``.
- the **server** section is kubed-mcp's ``ServerSettings``, binding ``0.0.0.0``
  by default, with its ``openapi`` item off by default, because kb serves its
  own ``/openapi.yaml``. ``transport`` is kubed-mcp's own top-level item, default
  ``stdio``. The published schema lists its four values, and ``load`` refuses
  ``sse`` and ``streamable-http``.
- the **telemetry** section is kubed-mcp's ``TelemetrySettings`` with one guard
  of kb's: what the process reports, never what it serves. A setting for it is
  added upstream, never here.

The shape of a source follows PEP 610's direct-URL data structure: a URL and a
credential that is one of kubed-mcp's *references* (``env://NAME``,
``file://PATH``) rather than a value, so the file is safe to commit and to
publish as a ConfigMap. The ref moves onto the plugin's address, beside
go-getter's ``//`` for a subdirectory, because the identity of a fetch is the
URL *and* the ref while the credential is the source's.
"""  # noqa: E501 -- the table above is as wide as its widest row

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

from kubed.mcp import (
    Component,
    LoadedConfig,
    ServerSettings,
    TelemetrySettings,
    config,
    config_schema,
    load_config,
)
from kubed.mcp import ConfigError as ReadFailed
from kubed.mcp import Field as Item
from kubed.mcp.auth import OidcAuth, TokenAuth
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from .health import CatalogueHealth

if TYPE_CHECKING:  # the one direction that would be a cycle at runtime
    from .plugins.address import Address

SERVER_NAME = "mcp-kb"
"""The MCP server's own name, which ``create_app`` hands to ``QuickMCP``."""

NAME = r"^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$"

BACKENDS: dict[str, str] = {  # source url scheme -> the backend that reads it
    "git+https": "git",
    "git+http": "git",
    "git+file": "git",
    "webdav+https": "webdav",
    "webdav+http": "webdav",
    "file": "file",
}

# Plugin address schemes that need no source entry: a local directory carries
# no credential and nothing to configure, so declaring one would be ceremony.
BUILTIN_SCHEMES = ("file",)

REFRESH = r"^[1-9]\d*[smh]$"

# The userinfo slot of a URL, which is where a token gets smuggled in. A source
# URL is refused for carrying one -- but pydantic quotes the offending value
# back in its error, so the refusal has to be scrubbed before it is reported.
# Greedy up to the last '@' before the path, because a password may contain an
# unencoded one and half a password echoed is a password echoed.
USERINFO = re.compile(r"(?<=://)[^/\s'\"]+@")


def scrub(text: str) -> str:
    """``text`` with any URL userinfo masked, for something about to be published.

    ``redact`` is this plus the config's own resolved secrets, which is what a
    log line or a traceback needs. This half is for what ``/health`` serves,
    where the hazard is a credential that arrived in *fetched* content -- a
    marketplace entry whose ``url`` carries ``user:token@`` -- rather than one
    of ours. The guard is deliberately not the only line of defence: a message
    is built from the host and not the URL where it can be.
    """
    return USERINFO.sub("***@", text)


def redact(text: str, secrets: list[str]) -> str:
    """``text`` with URL userinfo and every value in ``secrets`` masked."""
    text = scrub(text)
    for secret in sorted(set(secrets), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


CREDENTIAL_REFUSAL = "telemetry.profiles must not embed a credential"
ENV_FORM_REFUSAL = "{env: NAME} is no longer read: write env://NAME"
PASSWORD_REFUSAL = "password must be a reference: write env://NAME or file://PATH"


class ConfigError(ValueError):
    """The config did not load: a file that cannot be read, or an invalid item."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _not_the_env_form(value: object) -> object:
    # CFG-28. A PydanticCustomError, because a ValueError's text reaches the
    # load's line behind "Value error, ".
    if isinstance(value, Mapping) and "env" in value:
        raise PydanticCustomError("env_form", ENV_FORM_REFUSAL)
    return value


class BasicAuth(Strict):
    """Credentials for a remote that requires them: a git host, a WebDAV server.

    The password is a reference, ``env://NAME`` or ``file://PATH``, read again
    at each connect, so the file never holds the secret and a rotated one needs
    no restart. The username is usually text -- GitHub wants
    ``x-access-token`` -- so it takes text. But a service account's name
    arrives in the same secret as its password, and writing it out here as
    well is how the two drift apart the day the account is recreated, so it
    takes a reference too.
    """

    # CFG-25. The load hands a reference over as a secret that reads its env
    # var or file again at each get_secret_value(), and "optional" holds one
    # that finds nothing for that read (CFG-27). So nothing here reads one: a
    # read inside a validator would fail the load.
    username: str | SecretStr = Item(references="optional")
    password: SecretStr = Item(references="optional")

    @field_validator("username", mode="before")
    @classmethod
    def _username(cls, value: object) -> object:
        return _not_the_env_form(value)

    @field_validator("password", mode="before")
    @classmethod
    def _password(cls, value: object) -> object:
        # A reference arrives as a secret; a plain str is a value written in
        # place (CFG-25). A secret given in code passes.
        if type(value) is str:
            raise PydanticCustomError("password_in_place", PASSWORD_REFUSAL)
        return _not_the_env_form(value)

    def pair(self) -> tuple[str, str]:
        """Both halves, read now, for a client that wants the pair.

        One call because either half may be a reference that finds nothing: a
        backend turning that into a failure of its own source needs one guard
        around the read, not two, and it catches kb's ``ConfigError``, never
        kubed-mcp's (CFG-27).
        """
        try:
            username = self.username
            if isinstance(username, SecretStr):
                username = username.get_secret_value()
            return username, self.password.get_secret_value()
        except ReadFailed as exc:
            raise ConfigError(str(exc)) from None


class SourceConfig(Strict):
    """A named backend: where bytes come from and how to log in, declared once."""

    name: str = Field(pattern=NAME)
    url: str
    auth: BasicAuth | None = None
    cache: Literal["snapshot", "live"] = "snapshot"
    refresh: str | None = Field(default=None, pattern=REFRESH)
    # Left out of a dump when empty: the key is refused wherever it is written
    # on a source it means nothing on, so a dump that wrote [] would not load.
    allow_marketplaces: list[str] = Field(
        default_factory=list,
        alias="allowMarketplaces",
        exclude_if=lambda allowed: not allowed,
        description=(
            "On a git source with auth: the marketplaces, by their configured"
            " name, whose entries may fetch through it. A marketplace not listed"
            " here has its entries fetch through another source, or not at all."
        ),
    )

    @field_validator("name")
    @classmethod
    def _not_a_builtin_scheme(cls, name: str) -> str:
        # file:// resolves to a path, never to a source entry, so a source of
        # that name could never be addressed by a plugin.
        if name in BUILTIN_SCHEMES:
            msg = f"a source may not be named {name!r}: {name}:// is built in"
            raise ValueError(msg)
        return name

    @field_validator("url")
    @classmethod
    def _well_formed(cls, url: str) -> str:
        # A URL is handed to a client and interpolated into the errors /health
        # publishes, and git saves it verbatim into the clone's config. Whatever
        # the backend, a credential belongs in `auth`, where it stays a
        # reference rather than a value on disk.
        parts = urlsplit(url)
        if parts.username or parts.password:
            msg = "a source URL must not embed a credential; use auth instead"
            raise ValueError(msg)
        if parts.scheme not in BACKENDS:
            known = ", ".join(f"{scheme}://" for scheme in BACKENDS)
            msg = f"unknown source scheme {parts.scheme!r}; source schemes: {known}"
            raise ValueError(msg)
        # A netloc means the "//host" slot was filled -- file://relative/path
        # parses to netloc="relative", path="/path", which looks absolute by
        # path alone. Only file:///path (no host) is a local absolute path.
        if parts.scheme == "file" and (parts.netloc or not parts.path.startswith("/")):
            raise ValueError("a file:// URL must be absolute: file:///path")
        return url

    @model_validator(mode="after")
    def _webdav_is_authenticated(self) -> SourceConfig:
        # WebDAV has no useful anonymous mode -- Nextcloud's is a share link,
        # which is a different URL -- so an omitted credential is a typo rather
        # than a choice, and one that only shows up as a 401 at cold start.
        if self.backend == "webdav" and self.auth is None:
            msg = "a webdav source needs auth: there is no anonymous WebDAV here"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _live_is_webdavs_alone(self) -> SourceConfig:
        # Revalidation is per-file and ETag-driven; on git or a local directory
        # it would be a dial that silently does nothing.
        if self.cache == "live" and self.backend != "webdav":
            msg = f"cache: live needs a webdav source, not {self.backend}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _allowance_needs_a_credential(self) -> SourceConfig:
        # SRC-3: refused whenever it is written, [] included, so the key has
        # one meaning: who may fetch with this source's credential (SRC-58).
        if "allow_marketplaces" in self.model_fields_set and (
            self.backend != "git" or self.auth is None
        ):
            raise ValueError("allowMarketplaces needs a git source with auth")
        return self

    def may_be_used_by(self, marketplace: str) -> bool:
        """Whether a marketplace, by its configured name, may use this source
        (SRC-58)."""
        return self.auth is None or marketplace in self.allow_marketplaces

    @property
    def backend(self) -> str:
        """Which backend reads this source: ``git``, ``webdav`` or ``file``."""
        return BACKENDS[urlsplit(self.url).scheme]

    @property
    def refresh_seconds(self) -> int | None:
        if self.refresh is None:
            return None
        seconds_per_unit = {"s": 1, "m": 60, "h": 3600}
        return int(self.refresh[:-1]) * seconds_per_unit[self.refresh[-1]]


class Selector(Strict):
    """A query over plugins: categories narrow first, then tag groups.

    Across the two fields it is AND, as in every faceted search. Within
    ``categories`` it can only be OR -- a plugin has exactly one category --
    and within ``tags`` a comma means *all of* while separate items mean *any
    of*, which is the same comma rule a request's ``?tag=`` carries.
    """

    categories: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @field_validator("categories")
    @classmethod
    def _one_category_each(cls, categories: list[str]) -> list[str]:
        for category in categories:
            if "," in category:
                msg = "a plugin has one category; list several to mean any of them"
                raise ValueError(msg)
        return categories

    @property
    def category_set(self) -> frozenset[str]:
        return frozenset(c.strip() for c in self.categories if c.strip())

    @property
    def tag_groups(self) -> frozenset[frozenset[str]]:
        return _groups(self.tags)


# What makes a string a glob to ``Path.glob``: refused in a skills folder.
GLOB_CHARS = frozenset("*?[")

# The marketplaces a plugin's dependencies may come from (LIB-45), on a
# marketplace for its entries and on a declared plugin for itself.
ALLOWANCE = "allowCrossMarketplaceDependenciesOn"
ALLOWANCE_HELP = (
    "The other marketplaces, by their configured name, whose plugins a"
    " dependency may name. A dependency on another marketplace not listed here"
    " is not served."
)


class PluginConfig(Strict):
    """A folder of skills and prompts: a path under a source, plus its metadata.

    The metadata fields are Claude's marketplace-entry fields, so a plugin
    declared here and one read out of a ``marketplace.json`` carry the same
    shape and a selector cannot tell them apart. ``prompts`` and ``files``
    are this server's own glob lists: omitted, a kind is the conventions and
    the plugin's own ``plugin.json`` and entry, merged per kind as Claude Code
    merges them. ``skills`` lists folders, added to ``skills/`` as Claude
    Code adds a manifest's.
    """

    name: str = Field(pattern=NAME)
    description: str = ""
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    version: str | None = None
    source: str
    skills: list[str] | None = Field(
        default=None,
        description=(
            "Folders, not globs: each is a skill, or holds skills one level down,"
            " and adds to the skills/ folder every plugin is read from. [] serves"
            " no skill."
        ),
    )
    prompts: list[str] | None = None
    files: list[str] | None = None
    dialect: Literal["auto", "mcp-kb", "claude", "copilot"] = "auto"
    allow_cross_marketplace_dependencies_on: list[str] = Field(
        default_factory=list, alias=ALLOWANCE, description=ALLOWANCE_HELP
    )

    @field_validator("source")
    @classmethod
    def _an_address(cls, source: str) -> str:
        _address(source)  # its ValueError is the message
        return source

    @field_validator("skills", "prompts", "files")
    @classmethod
    def _relative(cls, patterns: list[str] | None) -> list[str] | None:
        # harvest.py's glob() would otherwise hand an absolute pattern straight
        # to Path.glob(), which raises NotImplementedError rather than failing
        # the config -- and a ".." pattern is the same escape harvest.files()
        # already guards against, caught here instead so it never reaches glob.
        for pattern in patterns or []:
            if (
                not pattern
                or pattern.startswith("/")
                or ".." in PurePosixPath(pattern).parts
            ):
                msg = f"pattern {pattern!r} must be a relative path without '..'"
                raise ValueError(msg)
        return patterns

    @field_validator("skills")
    @classmethod
    def _folders(cls, folders: list[str] | None) -> list[str] | None:
        # A skills item is a folder, as Claude Code and kubed-mcp read one: a
        # glob is a config written for the old reading, and served nothing now.
        for folder in folders or []:
            if any(c in folder for c in GLOB_CHARS):
                msg = f"skills item {folder!r} is a folder, not a glob"
                raise ValueError(msg)
        return folders

    @property
    def address(self) -> Address:
        return _address(self.source)


class MarketplaceConfig(Strict):
    """A catalogue of plugins somebody else publishes, at an address of ours.

    Declared once, by a name of its own, so every library that picks from it
    names it rather than repeating its address, and an entry's id reads
    ``<entry>@<name>`` whatever the catalogue calls itself. ``library: true``
    makes it a library of its name as well, for the common case of serving a
    catalogue whole; a library that needs anything more is written out.
    """

    name: str = Field(pattern=NAME)
    source: str
    library: bool = False
    allow_cross_marketplace_dependencies_on: list[str] = Field(
        default_factory=list, alias=ALLOWANCE, description=ALLOWANCE_HELP
    )

    @field_validator("source")
    @classmethod
    def _an_address(cls, source: str) -> str:
        _address(source)  # its ValueError is the message
        return source

    @property
    def address(self) -> Address:
        return _address(self.source)


class LibraryConfig(Strict):
    """A library: a marketplace, plugins by name, or a query -- and their union.

    A library carries no tags. Tagging is what a plugin does, so ``?tag=``
    reaches a library only through what its plugins say, and the selector gets
    an unambiguous name of its own after Kubernetes' ``selector``. Its
    ``categories`` label it for a category scope alone: they are not any
    plugin's category, so a ``pluginSelector`` never reads them.
    """

    name: str = Field(pattern=NAME)
    description: str = ""
    notes: str = ""
    list_skills: bool = Field(True, alias="listSkills")
    resolve_dependencies: bool = Field(
        True,
        alias="resolveDependencies",
        description="Serve the plugins this library's plugins depend on, as well.",
    )
    marketplace: str | None = None
    plugins: list[str] = Field(default_factory=list)
    plugin_selector: Selector | None = Field(default=None, alias="pluginSelector")
    categories: list[str] = Field(
        default_factory=list,
        description=(
            "The library's categories: a category scope selects every library that"
            " lists one."
        ),
    )

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _no_source(cls, data: object) -> object:
        # Before `extra="forbid"`, whose "extra inputs" would not say where
        # the key went.
        if isinstance(data, Mapping) and "source" in data:
            raise ValueError(
                "source is no longer a library key: declare the marketplace "
                "under marketplaces"
            )
        return data

    @field_validator("name")
    @classmethod
    def _not_the_servers_name(cls, name: str) -> str:
        if name == SERVER_NAME:
            msg = (
                f"library name {name!r} is the server's own name, whose prompts "
                "the plugin layer would not prefix"
            )
            raise ValueError(msg)
        return name

    @field_validator("categories")
    @classmethod
    def _no_comma_in_category(cls, categories: list[str]) -> list[str]:
        categories = [c.strip() for c in categories if c.strip()]
        for category in categories:
            if "," in category:
                raise ValueError("a category has no comma; list several instead")
        return list(dict.fromkeys(categories))

    @model_validator(mode="after")
    def _selects_something_and_only_one_way(self) -> LibraryConfig:
        # `is not None`, not truth: a blank marketplace is a name, refused as
        # undeclared by Config, never a key that silently does nothing.
        if self.marketplace is not None and self.plugin_selector is not None:
            msg = (
                f"library {self.name}: a library with a marketplace takes its shape "
                "from the marketplace; use plugins: to add beside it"
            )
            raise ValueError(msg)
        if self.marketplace is None and not (self.plugins or self.plugin_selector):
            raise ValueError(f"library {self.name} selects nothing")
        return self


@config()
class Config(Strict):
    """The config's root: the sources, the marketplaces and plugins under them,
    the libraries, and where a fetched source is kept."""

    sources: list[SourceConfig] = Item(
        default_factory=list,
        doc="Backends, named once: where bytes come from and how to log in.",
        env="KB_SOURCES",
        arg="--sources",
    )
    marketplaces: list[MarketplaceConfig] = Item(
        default_factory=list,
        doc=(
            "Catalogues of plugins, read at start: each lists the plugins a library"
            " can pick."
        ),
        env="KB_MARKETPLACES",
        arg="--marketplaces",
    )
    plugins: list[PluginConfig] = Item(
        default_factory=list,
        doc="Folders of skills, agents and prompts under a source.",
        env="KB_PLUGINS",
        arg="--plugins",
    )
    libraries: list[LibraryConfig] = Item(
        default_factory=list,
        doc="Saved queries over plugins: the first segment of every address served.",
        env="KB_LIBRARIES",
        arg="--libraries",
    )
    cache_dir: Path = Item(
        Path("/var/cache/mcp-kb"),
        doc="Where a non-file:// source materialises, and where index.json lives.",
        env="CACHE_DIR",
        arg="--cache-dir",
    )

    @model_validator(mode="after")
    def _names_are_unique(self) -> Config:
        _unique("source", [s.name for s in self.sources])
        _unique("marketplace", [m.name for m in self.marketplaces])
        _unique("plugin", [p.name for p in self.plugins])
        _unique("library", [lib.name for lib in self.libraries])
        return self

    @model_validator(mode="after")
    def _library_true_is_a_library(self) -> Config:
        """A ``library: true`` marketplace can be the library it adds (LIB-40).

        Before any reader of ``served_libraries``, which would build a library
        named ``mcp-kb`` and fail it with a message about a library nobody
        wrote.
        """
        written = {library.name for library in self.libraries}
        for market in self.marketplaces:
            if not market.library:
                continue
            if market.name == SERVER_NAME:
                msg = (
                    f"marketplace {market.name} cannot be library: true: "
                    f"{SERVER_NAME} is the server's own name"
                )
                raise ValueError(msg)
            if market.name in written:
                msg = (
                    f"library {market.name} is also marketplace {market.name}'s "
                    "library: true; drop library: true, or name the library apart"
                )
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _addresses_resolve(self) -> Config:
        """Every address names a declared source, and only git takes a ref.

        Checked here rather than at the first fetch because a typo'd scheme is
        a config error whose blast radius is a whole library, and the message
        can only list the declared sources from up here.
        """
        for market in self.marketplaces:
            self._check(f"marketplace {market.name}", market.address)
        for plugin in self.plugins:
            self._check(f"plugin {plugin.name}", plugin.address)
        return self

    @model_validator(mode="after")
    def _named_plugins_exist(self) -> Config:
        """Every name a library holds is declared (LIB-3).

        A bare plugin name is ours, and a typo in one is silence -- a library
        that quietly serves less. An ``<entry>@<marketplace>`` item lives in a
        catalogue not read yet, so only its marketplace is checked here; the
        entry is resolved at assembly time.
        """
        declared = {plugin.name for plugin in self.plugins}
        markets = [market.name for market in self.marketplaces]
        names = ", ".join(markets) or "none"
        for library in self.served_libraries:
            if library.marketplace is not None and library.marketplace not in markets:
                msg = (
                    f"library {library.name}: no marketplace named "
                    f"{library.marketplace!r} is declared; "
                    f"declared marketplaces: {names}"
                )
                raise ValueError(msg)
            for plugin in library.plugins:
                _, at, market = plugin.partition("@")
                if not at and plugin not in declared:
                    msg = (
                        f"library {library.name}: "
                        f"no plugin named {plugin!r} is declared"
                    )
                    raise ValueError(msg)
                if at and market not in markets:
                    msg = (
                        f"library {library.name}: plugin {plugin!r} names "
                        f"marketplace {market!r}, which is not declared; "
                        f"declared marketplaces: {names}"
                    )
                    raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _allowances_name_marketplaces(self) -> Config:
        """Every allowance names a declared marketplace (LIB-49, SRC-3), as
        LIB-3 checks a library's: a typo in one is a marketplace quietly
        refused."""
        markets = [market.name for market in self.marketplaces]
        names = ", ".join(markets) or "none"
        allowing = [
            *(
                ("marketplace", m, m.allow_cross_marketplace_dependencies_on)
                for m in self.marketplaces
            ),
            *(
                ("plugin", p, p.allow_cross_marketplace_dependencies_on)
                for p in self.plugins
            ),
            *(("source", s, s.allow_marketplaces) for s in self.sources),
        ]
        for kind, holder, allowance in allowing:
            for allowed in allowance:
                if allowed not in markets:
                    msg = (
                        f"{kind} {holder.name}: no marketplace named "
                        f"{allowed!r} is declared; declared marketplaces: {names}"
                    )
                    raise ValueError(msg)
        return self

    @property
    def served_libraries(self) -> tuple[LibraryConfig, ...]:
        """The libraries served: ``libraries``, then one per ``library: true``
        marketplace, in ``marketplaces:`` order (LIB-40).

        Never written into ``libraries``, so ``config_hash``, the schema and
        ``--help`` read what the operator wrote, and every reader of the
        resolved libraries reads this instead.
        """
        added = tuple(
            LibraryConfig(name=market.name, marketplace=market.name)
            for market in self.marketplaces
            if market.library
        )
        return (*self.libraries, *added)

    def _check(self, where: str, address: Address) -> None:
        if address.scheme in BUILTIN_SCHEMES:
            backend = BACKENDS[address.scheme]
        else:
            try:
                backend = self.source(address.scheme).backend
            except KeyError:
                names = ", ".join(s.name for s in self.sources) or "none"
                msg = (
                    f"{where}: no source named {address.scheme!r} is declared; "
                    f"declared sources: {names}"
                )
                raise ValueError(msg) from None
        if address.ref and backend != "git":
            msg = f"{where}: ?ref= needs a git source; {address.scheme}:// is {backend}"
            raise ValueError(msg)

    def source(self, name: str) -> SourceConfig:
        """The declared source of that name.

        Raises ``KeyError`` for an undeclared one: validation has already
        proved every address names one, so a caller never has to ask twice.
        """
        for source in self.sources:
            if source.name == name:
                return source
        raise KeyError(name)

    def library(self, name: str) -> LibraryConfig | None:
        """The served library of that name, or None -- a library is declared,
        under ``libraries:`` or by a ``library: true`` marketplace, or it does
        not exist."""
        for library in self.served_libraries:
            if library.name == name:
                return library
        return None

    def marketplace(self, name: str) -> MarketplaceConfig | None:
        """The declared marketplace of that name, or None."""
        for market in self.marketplaces:
            if market.name == name:
                return market
        return None

    def secrets(self) -> list[str]:
        """Every credential value the config resolves, for redacting logs.

        A reference that finds nothing contributes nothing: there is no value
        it could leak. A username written as text is not a secret.
        """
        found: list[str] = []
        for source in self.sources:
            if source.auth is None:
                continue
            for secret in (source.auth.username, source.auth.password):
                if not isinstance(secret, SecretStr):
                    continue
                try:
                    found.append(secret.get_secret_value())
                except ReadFailed:
                    continue
        return [value for value in found if value]

    @property
    def min_refresh_seconds(self) -> int | None:
        """The smallest refresh interval any source declares, or None."""
        seconds = [
            s.refresh_seconds for s in self.sources if s.refresh_seconds is not None
        ]
        return min(seconds) if seconds else None


def _unique(kind: str, names: list[str]) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise ValueError(f"duplicate {kind} name: {name}")
        seen.add(name)


def _address(text: str) -> Address:
    """``plugins.address.parse_address``, imported at call time.

    ``plugins/`` is built on these models, so the dependency runs one way and
    a module-level import here would close the loop.
    """
    from .plugins.address import parse_address

    return parse_address(text)


def _groups(items: list[str]) -> frozenset[frozenset[str]]:
    """``plugins.select.parse_groups``, imported at call time -- see ``_address``."""
    from .plugins.select import parse_groups

    return parse_groups(items)


@config("server")
class Server(ServerSettings):
    """How kb serves: kubed-mcp's ``server`` section, binding every address by
    default, as a container does, and with kubed-mcp's OpenAPI document off by
    default. kb serves its own hand-built document at ``/openapi.yaml``
    (``routes.py``), which describes ``/reindex``; with ``openapi`` on, kb
    registers none of its own, because kubed-mcp refuses to start beside a
    second route on its document's paths, and kubed-mcp's serves
    ``/openapi.yaml``, ``/openapi.json`` and ``/config.schema.json``. ``port``
    and ``graceful_timeout`` are kubed-mcp's as they are. The transport is
    kubed-mcp's top-level ``transport``, which ``load`` narrows."""

    host: str = Item(
        "0.0.0.0",
        doc="The address the http transport binds.",
        env="HOST",
        arg="--host",
    )
    openapi: bool = Item(
        False,
        doc=(
            "Whether kubed-mcp serves its own OpenAPI document and config schema, at"
            " /openapi.yaml, /openapi.json and /config.schema.json, in place of kb's"
            " /openapi.yaml."
        ),
        env="OPENAPI",
        arg="--openapi",
    )


@config("telemetry")
class Telemetry(TelemetrySettings):
    """What the process reports: kubed-mcp's ``telemetry`` section, profiles,
    traces and metrics, with kb's one guard on the profiles address. Absent,
    every signal is off."""

    @field_validator("profiles")
    @classmethod
    def _profiles_carry_no_credential(
        cls, profiles: SecretStr | None
    ) -> SecretStr | None:
        """The profiles address is published, so it may not carry a login.

        The message does not quote the address back: it is the credential. One
        urlsplit cannot parse (an unclosed or misplaced bracket) is refused the
        same way when it holds an ``@``, or its error would quote it instead.
        """
        address = "" if profiles is None else profiles.get_secret_value()
        try:
            parts = urlsplit(address)
        except ValueError:
            if "@" in address:
                raise ValueError(CREDENTIAL_REFUSAL) from None
            raise
        if parts.username or parts.password:
            raise ValueError(CREDENTIAL_REFUSAL)
        return profiles


SECTIONS: tuple[type[BaseModel], ...] = (Config, Server, Telemetry)
"""kb's sections, composed after kubed-mcp's built-ins: the root, then the
built-ins kb changes. ``delivery`` is kubed-mcp's as it is."""


def components() -> tuple[Component, ...]:
    """The components of one load: kubed-mcp's two sign-ins, then kb's health.

    A fresh set on every call, because kubed-mcp refuses one component twice
    (AUTH-2): a load takes one set, and a server is built over one load. The
    sign-ins bring their own `auth` and `oidc` sections, which is why
    ``SECTIONS`` does not list them.
    """
    return (TokenAuth(), OidcAuth(), CatalogueHealth())


KB_TRANSPORTS: tuple[str, ...] = ("stdio", "http")
"""The transports kb serves, of kubed-mcp's four."""

TRANSPORT_REFUSAL = "kb serves stdio or http"


def load(argv: Sequence[str], environ: Mapping[str, str] | None = None) -> LoadedConfig:
    """The config, loaded once from the file, ``environ`` and ``argv``.

    ``environ`` is ``os.environ`` when None. kubed-mcp's error names each item
    and where its value came from, and never the value; ``scrub`` is a belt for
    a message of kb's own that quotes an address.

    Raises:
        ConfigError: the config did not load.
    """
    try:
        loaded = load_config(
            sections=SECTIONS,
            components=components(),
            argv=list(argv),
            environ=environ,
        )
    except ValueError as exc:
        message = scrub(str(exc))
    else:
        if loaded.config.transport in KB_TRANSPORTS:
            return loaded
        source = loaded.sources.get("transport", "default")
        message = (
            f"the config did not load:\n  transport ({source}): {TRANSPORT_REFUSAL}"
        )
    raise ConfigError(message)


def schema() -> dict:
    """The composed config's JSON Schema, with each item's env var and flag."""
    return config_schema(
        *SECTIONS, *(c.section for c in components() if c.section is not None)
    )
