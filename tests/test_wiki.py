"""The wiki's reference pages are generated, so they can go stale like the spec.

Skipped entirely when the submodule is not checked out: a clone without it is a
working clone, and CI should not need the wiki to test the server.
"""

import pathlib
import re
import subprocess
import sys

import pytest

from kubed.mcp_kb.config import schema
from kubed.mcp_kb.main import named_items
from kubed.mcp_kb.mcp import request, tools

pytestmark = pytest.mark.unit

REPO = pathlib.Path(__file__).parent.parent
WIKI = REPO / "wiki"
GENERATOR = REPO / "scripts" / "generate_wiki.py"

needs_wiki = pytest.mark.skipif(
    not (WIKI / "Home.md").is_file(),
    reason="wiki submodule not checked out",
)

# The pages that are not prose: two navigation fragments GitHub renders around
# every other page, rather than pages a reader can be sent to.
FRAGMENTS = {"_Sidebar", "_Footer"}


def _pages() -> set[str]:
    return {p.stem for p in WIKI.glob("*.md")}


@needs_wiki
def test_the_generated_pages_are_current():
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@needs_wiki
def test_every_internal_link_resolves():
    """A broken wiki link is invisible until somebody clicks it."""
    pages = _pages()
    broken = []
    for page in sorted(WIKI.glob("*.md")):
        body = page.read_text()
        # Strip inline code first: a bracketed glob in a YAML example is not a link.
        body = re.sub(r"```.*?```", "", body, flags=re.S)
        body = re.sub(r"`[^`\n]*`", "", body)
        for text, target in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", body):
            if target.startswith(("http", "#", "mailto:")):
                continue
            if target.split("#")[0] not in pages:
                broken.append(f"{page.name}: [{text}]({target})")
    assert not broken, "broken wiki links: " + "; ".join(broken)


@needs_wiki
def test_no_page_is_shadowed_by_a_file_in_a_subdirectory():
    """A wiki page is addressed by basename, wherever it sits in the tree.

    `wiki/notes/Tools.md` and `wiki/Tools.md` would therefore both answer to
    /wiki/Tools, and GitHub serves the fragment — so the page appears to have
    lost everything but its prose while the raw file is perfect. The same is
    true of two nested files sharing a stem with each other and no top-level
    page at all: `wiki/notes/a/Foo.md` and `wiki/notes/b/Foo.md` collide on
    /wiki/Foo just as surely, and neither is the "top-level page" the old
    version of this guard checked against. The notes live in wiki/notes/ and
    are suffixed `.notes.md` for exactly that reason; this keeps any bare
    `<page>.md` anywhere in the tree from colliding with another.
    """
    by_stem: dict[str, list[pathlib.Path]] = {}
    for page in WIKI.rglob("*.md"):
        if ".git" in page.parts:
            continue
        by_stem.setdefault(page.stem, []).append(page)
    clashes = [
        stem + ": " + ", ".join(str(p.relative_to(WIKI)) for p in paths)
        for stem, paths in sorted(by_stem.items())
        if len(paths) > 1
    ]
    assert not clashes, "these files share a basename: " + "; ".join(clashes)


@needs_wiki
def test_the_sidebar_lists_every_page():
    """The sidebar is the only navigation a GitHub wiki has.

    Asserted against the pages on disk rather than a list written out here: a
    page added and never linked is unreachable except by guessing its URL, and
    that is precisely the failure nobody notices.
    """
    sidebar = (WIKI / "_Sidebar.md").read_text()
    for page in sorted(_pages() - FRAGMENTS):
        assert f"({page})" in sidebar, f"{page} is missing from _Sidebar.md"


@needs_wiki
def test_configuration_documents_every_config_model():
    """A model the generator's own list forgot would silently go undocumented.

    `--check` compares only the pages the generator renders, so it cannot catch
    a section that was never rendered in the first place. Asserted against the
    live schema for that reason.
    """
    page = (WIKI / "Configuration.md").read_text()
    models = {"Config", *schema().get("$defs", {})}
    missing = [name for name in sorted(models) if f"\n## {name}\n" not in page]
    assert not missing, "no Configuration.md section for: " + ", ".join(missing)


@needs_wiki
def test_the_parameters_page_documents_every_url_parameter_and_header():
    """The URL is the whole client-side API, and its reference page is hand-written.

    A parameter added to `request.py` or `tools.py` and left out of Parameters-and-Headers is a
    feature that ships invisible to anyone connecting a client from the manual.
    """
    page = (WIKI / "Parameters-and-Headers.md").read_text().lower()
    parameters = [
        request.LIBRARY_PARAM,
        request.CATEGORY_PARAM,
        request.TAG_PARAM,
        tools.RESOURCES_PARAM,
        tools.LISTED_PARAM,
        tools.VIA_PARAM,
    ]
    headers = [
        request.LIBRARY_HEADER,
        request.CATEGORY_HEADER,
        request.TAG_HEADER,
        tools.RESOURCES_HEADER,
        "x-mcp-resources",
        tools.LISTED_HEADER,
        tools.VIA_HEADER,
        "x-mcp-via",
    ]
    for name in parameters:
        assert f"?{name}=" in page, (
            f"?{name}= is missing from Parameters-and-Headers.md"
        )
    for name in headers:
        assert name in page, f"{name} is missing from Parameters-and-Headers.md"


@needs_wiki
def test_deployment_documents_every_environment_variable():
    """Read off the schema, which is where every name is written: each item's
    env var, and kubed-mcp's own ``CONFIG_FILE``."""
    page = (WIKI / "Deployment.md").read_text()
    declared = {"CONFIG_FILE", *(env for _, env, _ in named_items(schema()))}
    missing = [name for name in sorted(declared) if f"`{name}`" not in page]
    assert not missing, "no Deployment.md row for: " + ", ".join(missing)


NATIVE_HTTP = re.compile(r"mcp-kb(?:\.exe)?\s.*--host\b")


@needs_wiki
def test_no_generated_page_names_a_cluster_address():
    """The generator's own examples name no deployment's address (HTTP-50);
    `test_the_generated_pages_are_current` holds these files to its output."""
    for name in ("Configuration.md", "Tools.md", "Endpoints.md"):
        assert "cluster.local" not in (WIKI / name).read_text(), name


@needs_wiki
def test_a_native_http_command_names_its_transport():
    """Outside the image mcp-kb serves stdio (HTTP-6), so a documented native run
    that binds a host and expects /health must ask for http itself."""
    for path in (WIKI / "Quick-Start.md", REPO / "CONTRIBUTING.md"):
        lines = [ln for ln in path.read_text().splitlines() if NATIVE_HTTP.search(ln)]
        assert lines, f"{path.name}: no native http command found"
        for line in lines:
            assert "--transport http" in line, f"{path.name}: {line}"
