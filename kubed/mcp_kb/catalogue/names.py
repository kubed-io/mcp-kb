"""Plugin-qualified names, and the address each one stands for.

In Claude Code a plugin's skill is ``<plugin>:<skill>``, and a slash invokes
it: ``/<plugin>:<skill>``. A plugin's command is named the same way. Over MCP
that name points at nothing -- a client cannot register this server's skills
with its Skill tool -- so text that cites one sends a reader to a call that
fails. This module finds such names and rewrites each to the address that does
resolve: a skill's ``skill://`` or a prompt's ``prompt://``.

What a name is (SKL-54). ``<plugin>`` matches PLG-1's name pattern and
``<skill>`` is a lowercase letter or digit followed by lowercase letters,
digits and ``-``. A name stands alone or it is not one: before it (before its
``/`` when it has one) there is no letter, digit or any of
``_ . / : @ + ~ % - { $ #``, and after it there is no letter, digit or any of
``_ : / ~ % + @ -``, nor a ``.`` followed by one of those.
``https://kit:writing``, ``a/kit:writing``, ``kit:writing.md`` and
``kit:writing:x`` are not names, nor are the
``${input:topic}`` and ``#tool:x`` placeholders of a client or a dialect; a
sentence ending ``kit:writing.`` holds one.

A deep name is ``<plugin>:<skill>/<path>``, never preceded by ``/``: a name
followed by one or more ``/<segment>``. A segment is letters, digits and
``_ ~ % + @ -``, and a ``.`` inside it is followed by one of those, so no
segment starts with ``.`` and a sentence's closing ``.`` is not part of it. The
rule for what follows applies after the path. ``kit:writing/references/a.md``
is a deep name and ``kit:writing/references/a.md.`` holds one;
``/kit:writing/x``, ``kit:writing/.env``, ``kit:writing/references/`` and
``kit:writing/x:y`` are not names.

How it resolves (SKL-55). The candidates are the plugins of the text's own
library whose name equals ``<plugin>``: the text's own plugin first, then the
rest in library order. The first candidate that serves an in-scope skill of
that name answers, with that skill's ``SKILL.md`` address and without the
``/``. A candidate that serves two such skills, in different folders, is
ambiguous and the name stays as written; kb never guesses. The table is built
from what the caller's scope admits and from nothing else, so an out-of-scope
target stays as written exactly as an absent one does. A deep name finds its
skill the same way, then reads as ``<that skill's directory>/<path>`` when the
table's ``has_file`` says the path is one of the skill's files; a folder, an
index, the ``_manifest`` or a missing file leaves it as written. An agent's
``skills:`` entry that is a deep name never resolves.

A name no candidate serves a skill of may be a prompt's. The candidates are
then walked again in the same order, and the first one that serves a prompt
whose file has that stem answers with the prompt's address. One that serves two
of that stem, in different folders, is ambiguous and the name stays as written.
So a skill ranks before a prompt across all the plugins of one name, not in
each one alone: the skill of a later plugin answers before the prompt of an
earlier one, and a skill's name that is ambiguous is never read as a prompt. A
name reads as the same skill whatever prompts are served beside it. The table
holds what the caller's scope admits and the plugin layer serves, at the
address it serves it at, so a prompt served as ``<name>@<plugin>`` is found by
its file's stem like any other. Neither a deep name nor an agent's ``skills:``
entry is ever a prompt's.

Why an address and never another name: a client's own MCP-skills support would
choose its own per-server names, and any name kb picked could be wrong for it.
An address is the one thing every client can read.

Why the rest is left alone. ``/<plugin>:<command>`` is what a person types, not
a file to read, so with its ``/`` a prompt's name stays as written, and so does
``/<plugin>:a:b``. A bare word such as ``penpot-build-screen`` is too ambiguous
in prose to touch; the only place a bare name resolves is
:meth:`QualifiedNames.preload`, for an agent's ``skills:`` entries, where it
means the agent's own plugin's skill.

The pattern runs over the whole body, fenced code included, as the placeholder
rewrite does. A match that resolves to nothing is put back exactly as matched,
so a false match costs nothing.

Pure and stdlib-only: this package imports no FastMCP.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cached_property

_DELIMITER = re.compile(r"-{3,}[ \t]*")

QUALIFIED = re.compile(
    r"(?<![\w./:@+~%{$#-])"
    r"(?P<slash>/)?"
    r"(?P<plugin>[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?)"
    r":"
    r"(?P<skill>[a-z0-9][a-z0-9-]*)"
    r"(?P<path>(?:/[\w~%+@-]+(?:\.[\w~%+@-]+)*)+)?"
    r"(?![\w~%+@:/-])(?!\.[\w~%+@:/-])"
)


def _no_file(uri: str, path: str) -> bool:
    """The default file check: no skill has a file, so no deep name resolves."""
    return False


@dataclass(frozen=True)
class QualifiedNames:
    """Plugin name -> skill name -> that skill's unprefixed ``SKILL.md`` URIs.

    ``plugins[0]`` is the text's own plugin, then the rest in library order.
    ``has_file(uri, path)`` says whether ``path``, with no leading ``/``, is
    one of the files of the skill whose ``SKILL.md`` is ``uri``; it decides a
    deep name. ``prompts`` holds the same plugins' prompts in the same order:
    plugin name -> file stem -> their unprefixed ``prompt://`` addresses, for
    ``rewrite`` alone. The default, empty table rewrites nothing.
    """

    plugins: tuple[tuple[str, Mapping[str, tuple[str, ...]]], ...] = ()
    prompts: tuple[tuple[str, Mapping[str, tuple[str, ...]]], ...] = ()
    has_file: Callable[[str, str], bool] = field(default=_no_file, compare=False)

    @cached_property
    def _needles(self) -> tuple[str, ...]:
        """What a text must hold for a name to resolve: a plugin's name, then ``:``."""
        return tuple({f"{name}:" for name, _ in (*self.plugins, *self.prompts)})

    def address(self, plugin: str, skill: str, path: str = "") -> str | None:
        """SKL-55: the first plugin of that name serving the skill answers.

        With a ``path``, the answer is that file of the skill's, or None when
        the skill has no such file.
        """
        for name, skills in self.plugins:
            if name != plugin or skill not in skills:
                continue
            uris = skills[skill]
            if len(uris) != 1:
                return None
            if not path:
                return uris[0]
            if not self.has_file(uris[0], path):
                return None
            return uris[0].removesuffix("/SKILL.md") + "/" + path
        return None

    def prompt(self, plugin: str, stem: str) -> str | None:
        """SKL-55: the first plugin of that name with a prompt of that stem
        answers, unless one of that name serves a skill of it."""
        if any(name == plugin and stem in skills for name, skills in self.plugins):
            return None
        for name, prompts in self.prompts:
            if name == plugin and stem in prompts:
                uris = prompts[stem]
                return uris[0] if len(uris) == 1 else None
        return None

    def rewrite(self, text: str) -> str:
        """Replace each name that resolves; leave every other match as it was."""
        if not any(needle in text for needle in self._needles):
            return text  # no plugin is named, so nothing can resolve

        def replace(match: re.Match[str]) -> str:
            path = match["path"]
            if path and match["slash"]:
                return match[0]  # a deep name is never preceded by "/"
            found = self.address(
                match["plugin"], match["skill"], (path or "").removeprefix("/")
            )
            if found is None and not path and not match["slash"]:
                found = self.prompt(match["plugin"], match["skill"])
            return match[0] if found is None else found

        return QUALIFIED.sub(replace, text)

    def preload(self, skills: object) -> dict[str, str]:
        """AGT-17: each entry of an agent's ``skills`` as written -> its address."""
        if isinstance(skills, str):
            entries = skills.split(",")
        elif isinstance(skills, list):
            entries = [e for e in skills if isinstance(e, str)]
        else:
            return {}
        resolved: dict[str, str] = {}
        for entry in entries:
            entry = entry.strip()
            if not entry:
                continue
            found: str | None = None
            match = QUALIFIED.fullmatch(entry)
            if match:
                if not match["path"]:  # AGT-17: a deep name never resolves
                    found = self.address(match["plugin"], match["skill"])
            elif self.plugins:
                uris = self.plugins[0][1].get(entry, ())
                found = uris[0] if len(uris) == 1 else None
            if found is not None:
                resolved[entry] = found
        return resolved


def split_frontmatter(text: str) -> tuple[str, str]:
    """``(head, body)``: the block through its closing delimiter line, then the rest.

    A delimiter line is three or more ``-`` and trailing blanks, as
    python-frontmatter reads one.
    """
    first_end = text.find("\n")
    if first_end < 0 or not _DELIMITER.fullmatch(text[:first_end]):
        return "", text
    pos = first_end + 1
    while pos <= len(text):
        end = text.find("\n", pos)
        line = text[pos:] if end < 0 else text[pos:end]
        if _DELIMITER.fullmatch(line):
            cut = len(text) if end < 0 else end + 1
            return text[:cut], text[cut:]
        if end < 0:
            break
        pos = end + 1
    return "", text
