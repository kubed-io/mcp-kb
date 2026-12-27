"""Which plugins a library pulls in through its plugins' dependencies.

With ``resolveDependencies`` on, a library appends the dependencies (PLG-28) of
its plugins after its own picks, transitively, in the order found and each once,
so a cycle ends and a plugin the library holds already keeps its place
(LIB-34). A dependency is resolved to a plugin id off the index alone, before
anything is fetched (LIB-35); one that names no plugin is a row in
``Pick.unresolved`` with a reason that names a marketplace or an entry, never a
URL (LIB-36). Every plugin pulled in maps to the ids that asked for it, and a
pick's own plugin is never listed there (LIB-37). A library with the switch off
is returned as it came (LIB-38). A dependency names a marketplace as LIB-41
says: by its configured name, else its catalogue's.

A dependency on another marketplace's entry crosses, and is walked only when
the plugin that declares it allows that marketplace (LIB-45, LIB-46): checked
before the marketplace's catalogue is looked at, so a refusal never says what
it lists (LIB-47). A refused edge is kept until the walk ends, and is no row
when the library holds its target anyway (LIB-48).

``main`` is never changed, so a pulled-in plugin is never a library's main
plugin. Pure: no FastMCP, no fetch.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from ..config import scrub
from ..plugins import Plugin
from ..plugins.manifest import Dependency
from .snapshot import MarketplaceState, Pick, marketplace_named


def pull_dependencies(
    picks: Sequence[Pick],
    plugins: Mapping[str, Plugin],
    marketplaces: Sequence[MarketplaceState],
) -> list[Pick]:
    """Each pick with its library's dependencies pulled in, in the same order."""
    return [_pull(pick, plugins, marketplaces) for pick in picks]


def _pull(
    pick: Pick, plugins: Mapping[str, Plugin], marketplaces: Sequence[MarketplaceState]
) -> Pick:
    if not pick.library.resolve_dependencies:
        return pick
    walked = list(pick.plugins)
    seen = set(walked)
    pulled: dict[str, list[str]] = {}
    # Each row with the target a refused crossing would have brought, which
    # meets it if the walk holds that target once it is done (LIB-48).
    unresolved: list[tuple[dict[str, str], str | None]] = []
    for asker in walked:  # grows while walked: breadth first
        plugin = plugins.get(asker)
        if plugin is None:
            continue
        for dependency in plugin.dependencies:
            target, reason, refused = _resolve(
                dependency, plugin, plugins, marketplaces
            )
            if target is None or refused:
                row = {
                    "plugin": scrub(asker),
                    "dependency": scrub(str(dependency)),
                    "reason": scrub(reason),
                }
                unresolved.append((row, target))
            elif target == asker:  # a plugin pulled in may depend on itself
                continue
            elif target in pulled:
                if asker not in pulled[target]:
                    pulled[target].append(asker)
            elif target not in seen:
                walked.append(target)
                seen.add(target)
                pulled[target] = [asker]
    return replace(
        pick,
        plugins=tuple(walked),
        dependencies={target: tuple(askers) for target, askers in pulled.items()},
        unresolved=tuple(row for row, met in unresolved if met not in seen),
    )


def _resolve(
    dependency: Dependency,
    asker: Plugin,
    plugins: Mapping[str, Plugin],
    marketplaces: Sequence[MarketplaceState],
) -> tuple[str | None, str, bool]:
    """The id ``dependency`` names, or None and why not (LIB-35, LIB-36); or,
    refused (the last item), the id a crossing not allowed would have named
    and why (LIB-47). A refused id is never walked."""
    name = dependency.name
    if dependency.marketplace is None:
        if asker.marketplace is None:
            declared = plugins.get(name)
            if declared is not None and declared.marketplace is None:
                return name, "", False
            return None, f"no plugin named {name} is declared", False
        owner = asker.marketplace
    else:
        state = marketplace_named(dependency.marketplace, marketplaces)
        if state is None:
            reason = f"no marketplace named {dependency.marketplace} is declared"
            return None, reason, False
        owner = state.name
        if owner != asker.marketplace and owner not in asker.allows:
            who = (
                f"plugin {asker.id}"
                if asker.marketplace is None
                else f"marketplace {asker.marketplace}"
            )
            reason = f"{who} does not allow dependencies on {owner}"
            return f"{name}@{owner}", reason, True
        if state.error:
            return None, f"marketplace {owner} could not be read", False
    target = f"{name}@{owner}"
    if target not in plugins:
        return None, f"{owner} lists no plugin {name}", False
    return target, "", False
