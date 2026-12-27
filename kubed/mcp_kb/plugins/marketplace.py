"""A ``marketplace.json``: somebody else's catalog, read as plugins of ours.

A declared marketplace's catalog is read once: every entry becomes a plugin,
with the entry's own category, tags and version (though a ``plugin.json``'s
version beats the entry's, PLG-17), and an id of ``<entry>@<marketplace>``, by
the marketplace's configured name, so two catalogs may publish the same name.
Nothing about an entry is editable here -- to change one you declare your own
plugin against the same repository, which costs no second clone because a
fetch is keyed by URL and ref.

An entry this server cannot install is *skipped*, never guessed at: ``npm``
and ``archive`` because nothing here unpacks a package, and ``command`` because
nothing fetched is ever executed. A skip carries its reason so ``/health`` can
say why a plugin an operator expected is not there, and one bad entry never
costs the rest of the catalog.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..catalogue.harvest import readable
from ..config import BUILTIN_SCHEMES, NAME
from . import Fetch, Globs, Plugin, fetch_for
from .address import Address, parse_address
from .manifest import Components, read_components

if TYPE_CHECKING:
    from ..config import Config, MarketplaceConfig, SourceConfig

MARKETPLACE_FILES = (
    ".claude-plugin/marketplace.json",
    ".github/plugin/marketplace.json",
    ".agents/plugins/marketplace.json",
)


@dataclass(frozen=True)
class Marketplace:
    """A catalog read as plugins: the ones installable here, and the skips.

    ``entries`` is how many entries the catalog publishes, installable or not:
    a library whose marketplace publishes exactly one makes that one its main
    plugin, and counting the skipped ones is what keeps a skip from moving an
    address. ``name`` is the catalog's own ``name``, or None when it has none:
    kb's name for the marketplace is the configured one (LIB-41).
    """

    name: str | None
    plugins: tuple[Plugin, ...]
    skipped: tuple[dict[str, str], ...]
    description: str = ""
    entries: int = 0


class _Skip(ValueError):
    """This entry is not installable here, and the message says why."""


def find_marketplace(root: Path) -> Path | None:
    """The catalog file in a tree, in the order the conventions are published.

    Through ``readable``, the guard every read shares: ``is_file()`` follows a
    symlink, so a tree whose ``.claude-plugin/marketplace.json`` points out of
    itself would have a foreign catalogue read as its own. A link *inside* the
    tree still resolves, which is what makes a ConfigMap mount servable.
    """
    for name in MARKETPLACE_FILES:
        path = readable(root, name)
        if path is not None:
            return path
    return None


def read_marketplace(
    root: Path,
    *,
    marketplace: MarketplaceConfig,
    fetch: Fetch,
    address: Address,
    config: Config,
) -> Marketplace:
    """The catalog at ``root``, as plugins of ``marketplace``.

    ``address`` travels with ``fetch`` because an entry's relative source is
    relative to the *marketplace's* own subdirectory, not to the tree root.
    """
    own = None if address.scheme in BUILTIN_SCHEMES else config.source(address.scheme)
    path = find_marketplace(root)
    if path is None:
        looked = ", ".join(MARKETPLACE_FILES)
        raise ValueError(f"no marketplace found under {root}: looked for {looked}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.name} is not readable JSON: {exc}") from exc
    except RecursionError:
        # Fetched content nested past the parser's stack: the library's failure,
        # not the server's, and nothing of the file is quoted back.
        raise ValueError(f"{path.name} is nested too deeply to read") from None
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        raise ValueError(f"{path.name} must be an object holding a plugins list")

    plugins: list[Plugin] = []
    skipped: list[dict[str, str]] = []
    for raw in data["plugins"]:
        try:
            plugins.append(
                _plugin(
                    raw,
                    marketplace=marketplace,
                    fetch=fetch,
                    address=address,
                    config=config,
                    own=own,
                )
            )
        except _Skip as skip:
            skipped.append({"plugin": _label(raw), "reason": str(skip)})

    metadata = data.get("metadata")
    described = (_text(data.get("description")) or "").strip() or (
        (_text(metadata.get("description")) or "").strip()
        if isinstance(metadata, dict)
        else None
    )
    return Marketplace(
        description=described or "",
        name=_text(data.get("name")) or None,
        plugins=tuple(plugins),
        skipped=tuple(skipped),
        entries=len(data["plugins"]),
    )


def _plugin(
    raw: object,
    *,
    marketplace: MarketplaceConfig,
    fetch: Fetch,
    address: Address,
    config: Config,
    own: SourceConfig | None,
) -> Plugin:
    if not isinstance(raw, dict):
        raise _Skip("an entry must be an object")
    name = raw.get("name")
    # `fullmatch`, not `match`: Python's `$` also matches before a final
    # newline, so `re.match` let "valid\n" through -- and that name becomes a
    # plugin id, a `/health` key, a `skill://` segment and a log line that
    # splits. (`config.py`'s pydantic `pattern=NAME` fields are not affected:
    # pydantic-core matches with the Rust engine, whose `$` is the end of the
    # string and nothing else. `tests/test_config.py` pins it.)
    if not isinstance(name, str) or not re.fullmatch(NAME, name):
        raise _Skip(f"{name!r} is not a plugin name")
    where, subdir = _where(
        raw.get("source"),
        fetch=fetch,
        address=address,
        config=config,
        own=own,
        market=marketplace.name,
    )
    entry = _components(raw)
    return Plugin(
        id=f"{name}@{marketplace.name}",
        name=name,
        description=_text(raw.get("description")) or "",
        category=_text(raw.get("category")),
        tags=_strings(raw.get("tags")),
        keywords=_strings(raw.get("keywords")),
        version=_text(raw.get("version")),
        fetch=where,
        subdir=subdir,
        globs=Globs(),
        marketplace=marketplace.name,
        entry=entry,
        dependencies=entry.dependencies,
        allows=tuple(marketplace.allow_cross_marketplace_dependencies_on),
        strict=raw.get("strict") is not False,
        manifest_entry={k: v for k, v in raw.items() if k != "source"},
    )


def _where(
    source: object,
    *,
    fetch: Fetch,
    address: Address,
    config: Config,
    own: SourceConfig | None,
    market: str,
) -> tuple[Fetch, str]:
    """The fetch and subdir one entry's ``source`` names.

    A relative path shares the marketplace's own fetch -- the common case, and
    what makes a seven-entry catalog one clone -- and is never checked (LIB-50).
    Every other form names a repository, which has to be one of *our* declared
    sources: a catalog does not get to introduce a host, because a host is
    where credentials and a refresh interval are configured. A source with
    ``auth`` serves the entry only when it lists ``market`` (SRC-58), and of the
    sources that fit and may be used, the marketplace's own is tried first
    (LIB-44), so a private marketplace's entries on its host go through the
    credential it was read with once that source lists it.
    """
    if isinstance(source, str):
        return fetch, _join(address.subdir, source)
    if not isinstance(source, dict) or not isinstance(source.get("source"), str):
        raise _Skip("an entry needs a source")

    kind = source["source"]
    ref = _pin(source)
    if kind == "github":
        repo = source.get("repo")
        if not isinstance(repo, str) or not repo:
            raise _Skip("a github entry needs a repo")
        fitting = _declared(config, "https://github.com", own)
        declared = _usable(fitting, "github.com", market)
        return _fetch(config, declared, repo, ref), ""
    if kind in ("url", "git-subdir"):
        url = source.get("url")
        if not isinstance(url, str) or not url:
            raise _Skip(f"a {kind} entry needs a url")
        under = _under(config, url, own)
        declared = _usable([s for s, _ in under], _host(url), market)
        path = next(path for source, path in under if source is declared)
        subdir = ""
        if kind == "git-subdir":
            path_in_repo = source.get("path")
            if not isinstance(path_in_repo, str) or not path_in_repo.strip():
                # Falling back to the repository root would serve the whole
                # thing as one plugin, which is a guess, not a default.
                raise _Skip("a git-subdir entry needs a path")
            subdir = _join("", path_in_repo)
        return _fetch(config, declared, path, ref), subdir
    raise _Skip(f"source type {kind} is not supported")


def _pin(source: dict) -> object:
    """The commit or ref an entry pins itself to: a ``sha`` first, then a ``ref``.

    Both are checked before either is chosen, and a non-string is a skip
    rather than a shrug: ``_fetch`` appends ``?ref=`` only for a string, so
    ``sha: 1234567`` -- which YAML and JSON both read as a number -- used to
    fall through to the default branch, serving a tree the publisher did not
    ask for and saying nothing about it. An empty string stays what it always
    was, the field unwritten.
    """
    for field in ("sha", "ref"):
        value = source.get(field)
        if value is not None and not isinstance(value, str):
            raise _Skip(f"{field} must be text naming a commit or a ref")
    return source.get("sha") or source.get("ref")


def _host(url: str) -> str:
    """The host an entry's ``url`` names, and nothing else of it.

    ``hostname`` rather than ``netloc``: a marketplace is somebody else's
    file, so an entry may carry ``https://user:token@example.org/repo``, and
    ``netloc`` keeps the userinfo -- into this library's ``skipped`` rows,
    which ``/health`` serves unauthenticated. The port goes with it; which
    port an undeclared host answers on is not what the message is about.
    """
    return urlsplit(url).hostname or "that url"


def _usable(fitting: list[SourceConfig], host: str, market: str) -> SourceConfig:
    """The first source that fits which ``market`` may use (SRC-58).

    Skipped with LIB-19's reason when none fits, and LIB-51's when none may
    be used: both name the host alone, never the repository or a source,
    because a catalogue is somebody else's file and ``/health`` is open.
    """
    if not fitting:
        raise _Skip(f"no source for {host} is declared")
    for source in fitting:
        if source.may_be_used_by(market):
            return source
    raise _Skip(f"no source for {host} may be used by this marketplace")


def _declared(config: Config, url: str, own: SourceConfig | None) -> list[SourceConfig]:
    """Every git source that *is* this host, e.g. github.com: the marketplace's
    own first when it does, then the declared ones in config order."""
    return [
        source
        for source in _candidates(config, own)
        if source.backend == "git" and _base(source) == url
    ]


def _under(
    config: Config, url: str, own: SourceConfig | None
) -> list[tuple[SourceConfig, str]]:
    """Every declared git source this URL sits under, with the path below it.

    A trailing ``.git`` goes: it is a spelling of the same repository, and the
    path is what the fetch key is built from -- so a catalogue writing
    ``https://github.com/o/r.git`` shares its clone with a plugin somebody
    declared as ``github://o/r``, instead of cloning it a second time and
    reporting a second fetch in ``/health``. The marketplace's own source
    comes before the rest.
    """
    found = []
    for source in _candidates(config, own):
        base = _base(source)
        if source.backend == "git" and url.startswith(f"{base}/"):
            found.append((source, url[len(base) + 1 :].removesuffix(".git")))
    return found


def _candidates(config: Config, own: SourceConfig | None) -> list[SourceConfig]:
    """The sources an entry may go through, in LIB-44's order: the
    marketplace's own, then config order. Who may use one is ``_usable``'s."""
    return [own, *config.sources] if own is not None else list(config.sources)


def _base(source: SourceConfig) -> str:
    return source.url.removeprefix("git+").rstrip("/")


def _fetch(config: Config, source: SourceConfig, path: str, ref: object) -> Fetch:
    """The fetch for a repository under a declared source, through the grammar.

    Spelled as an address and parsed rather than built, so a path out of a
    fetched catalog meets the same refusals a configured one does -- and so it
    keys identically to a plugin somebody declared against the same repo.
    """
    text = f"{source.name}://{path}"
    if isinstance(ref, str) and ref:
        text += f"?ref={ref}"
    try:
        return fetch_for(config, parse_address(text))
    except ValueError as exc:
        raise _Skip(str(exc)) from exc


def _join(subdir: str, relative: str) -> str:
    """``relative`` resolved under the marketplace's own subdirectory."""
    if relative.startswith("/"):
        raise _Skip(f"source {relative!r} is not a relative path")
    base = [p for p in PurePosixPath(subdir).parts if p != "."]
    parts = list(base)
    for part in PurePosixPath(relative.strip()).parts:
        if part == "..":
            if len(parts) <= len(base):
                raise _Skip(f"source {relative!r} escapes the marketplace")
            parts.pop()
        elif part != ".":
            parts.append(part)
    return "/".join(parts)


def _components(raw: dict) -> Components:
    """The components an entry lists itself, and None for the ones it does not.

    Grafana's entries are what this is for: one repository, seven plugins, each
    naming its own skills -- which is how its root ``template`` skill stays out
    of the catalogue without a hand-written glob here.
    """
    try:
        return read_components(raw)
    except ValueError as exc:
        raise _Skip(str(exc)) from exc


def _label(raw: object) -> str:
    name = raw.get("name") if isinstance(raw, dict) else None
    return name if isinstance(name, str) and name else "?"


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(item for item in value if isinstance(item, str))
    return ()
