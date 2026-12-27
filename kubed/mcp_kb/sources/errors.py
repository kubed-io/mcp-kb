"""``SourceError`` lives on its own so ``file.py`` need not import the package
``__init__`` that imports ``file.py`` -- a straight import, not a circular one
resolved by deferring it to call time.
"""

from __future__ import annotations

from pathlib import Path


class SourceError(ValueError):
    """A source could not be materialised.

    A ``ValueError`` because that is a failure kubed-mcp's ``add_plugin`` reports
    for a loader. Its ``PluginError`` is one too, but importing it would bring
    FastMCP into ``catalogue/`` (``tests/test_boundaries.py``).
    """


class CacheUnwritable(Exception):
    """The cache folder a git or WebDAV source is fetched into cannot be written.

    Not a ``SourceError``: it is not one source failing but every fetch of the
    config, and a server that only logged it would start and serve nothing.
    """

    def __init__(self, folder: Path, reason: str):
        super().__init__(
            f"the cache folder {folder} cannot be written ({reason}): "
            "set CACHE_DIR or --cache-dir to a folder kb can write"
        )


class AccessRefused(SourceError):
    """The server answered, and refused the credentials the operator configured
    on this source.

    A git remote asking a source without ``auth`` for credentials is not one:
    that is a plain ``SourceError`` (SRC-59).

    Told apart from every other failure because it is the one a wait does not
    fix and a person does: an unreachable remote comes back by itself, a
    rejected password or an account not yet let in does not.
    """
