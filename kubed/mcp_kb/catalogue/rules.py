"""What kubed-mcp's plugin layer serves of one rule file.

A rule is a markdown file below a plugin's ``rules/`` folder. kubed-mcp's plugin
layer is the one reader of a rule (SKL-65): kb's harvest records each rule
file's path and nothing else, kb neither parses nor rewrites one, and kb
records only what the layer serves.

``ServedRule`` is one rule the plugin layer serves, as kb records it: its
``rule://`` URI as the layer reports it, admitted by a ``Scope`` exactly as a
skill, a prompt or an agent of the same plugin is. No FastMCP here.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..mcp.scope import Scope


@dataclass(frozen=True)
class ServedRule:
    """One rule the plugin layer serves: the address it reports.

    ``uri`` is the layer's (``Served.rules``), and ``plugin`` kb's plugin id.
    ``category``, ``tags`` and ``library_categories`` are that plugin's, in
    ``library``: what a scope admits it on.
    """

    uri: str
    library: str
    plugin: str
    category: str | None
    tags: frozenset[str]
    library_categories: frozenset[str] = frozenset()

    def admitted(self, scope: Scope) -> bool:
        return scope.admits(
            self.library,
            self.category,
            self.tags,
            library_categories=self.library_categories,
        )
