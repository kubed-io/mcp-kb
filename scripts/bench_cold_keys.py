"""Profile kb's share of a cold pod's per-key build (kb#125).

Serves a synthetic catalogue over HTTP and reads it under several distinct
view keys (``Kb-Tag``) and gateway prefixes (``Kb-Resource-Prefix``), each new
one a cold build. The server runs in the main thread under cProfile, the
client in a helper thread, so the profile is the loop's CPU.

    .venv/bin/python scripts/bench_cold_keys.py [--keys 12] [--plugins 6]
        [--skills 40] [--top 25] [--dump OUT.json]

Prints wall time per key and the cumulative time of the three hot spots.
"""

from __future__ import annotations

import argparse
import asyncio
import cProfile
import json
import pstats
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from kubed.mcp_kb.main import create_app

HOT = {
    "QualifiedNames.rewrite": ("names.py", "rewrite"),
    "QualifiedNames.address": ("names.py", "address"),
    "SkillServing._folders": ("skills.py", "_folders"),
    "Catalogue.plugin_skill_dirs": ("uris.py", "plugin_skill_dirs"),
    "Catalogue.qualified_names": ("uris.py", "qualified_names"),
    "SkillServing.rewrite": ("skills.py", "rewrite"),
}


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def build(base: Path, plugins: int, skills: int) -> Config:
    """``plugins`` plugins of ``skills`` skills, each with a few cited names."""
    names = [f"plug{p}" for p in range(plugins)]
    declared = []
    for p, plugin in enumerate(names):
        root = base / plugin
        write(root / ".claude-plugin/plugin.json", json.dumps({"name": plugin}))
        for s in range(skills):
            other = names[(p + 1) % plugins]
            body = (
                f"---\nname: sk{s}\ndescription: Skill {s} of {plugin}.\n---\n\n"
                f"# Skill {s}\n\nSee {other}:sk{(s + 1) % skills} and /{plugin}:cmd, "
                f"time 10:30, http://x:80/y, key: value.\n"
                + "Some prose with a colon: here and there. " * (40 if s % 5 else 600)
                + f"\nRead ${{CLAUDE_PLUGIN_ROOT}}/skills/sk{(s + 2) % skills}.\n"
            )
            write(root / f"skills/sk{s}/SKILL.md", body)
            for r in range(2):
                write(
                    root / f"skills/sk{s}/references/r{r}.md",
                    f"Reference {r}: {other}:sk{s} and more: text.\n" * 30,
                )
        write(
            root / "agents/helper.md",
            f"---\nname: helper\ndescription: H.\n---\nUse {names[0]}:sk1.\n",
        )
        declared.append({"name": plugin, "source": f"file://{root}", "tags": [f"t{p}"]})
    return Config.model_validate(
        {"plugins": declared, "libraries": [{"name": "lib", "plugins": names}]}
    )


def keys(count: int, plugins: int):
    """Distinct (headers) per key: a tag subset, a prefix, or both."""
    for i in range(count):
        headers = {"Kb-Resource-Prefix": f"gw{i}+"}
        if i % 3 == 1:
            headers["Kb-Tag"] = f"t{i % plugins}"
        yield headers


async def client_side(url: str, count: int, plugins: int, timings: list) -> None:
    for headers in keys(count, plugins):
        start = time.perf_counter()
        async with Client(StreamableHttpTransport(url, headers=headers)) as client:
            await client.read_resource("skill://lib/_index.md")
            for resource in await client.list_resources():
                if str(resource.uri).endswith("/sk0/SKILL.md"):
                    await client.read_resource(resource.uri)
        timings.append(time.perf_counter() - start)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keys", type=int, default=12)
    parser.add_argument("--plugins", type=int, default=6)
    parser.add_argument("--skills", type=int, default=40)
    parser.add_argument("--top", type=int, default=25)
    parser.add_argument(
        "--callees", default="", help="print callees of functions matching this regex"
    )
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        config = build(base / "src", args.plugins, args.skills)
        kb = KnowledgeBase(config, base / "cache")
        app = create_app(kb).server.http_app()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
        )
        timings: list[float] = []
        url = f"http://127.0.0.1:{port}/mcp"

        def drive() -> None:
            while not server.started:
                time.sleep(0.05)
            try:
                asyncio.run(client_side(url, args.keys, args.plugins, timings))
            finally:
                server.should_exit = True

        threading.Thread(target=drive, daemon=True).start()
        profile = cProfile.Profile()
        profile.runcall(server.run)

    stats = pstats.Stats(profile)
    print(f"{args.keys} keys, {args.plugins} plugins x {args.skills} skills")
    print(
        f"wall per key: {sum(timings) / len(timings):.3f}s  (first {timings[0]:.3f}s)"
    )
    for label, (file, func) in HOT.items():
        for (path, _, name), (_, calls, own, cum, _) in stats.stats.items():
            if path.endswith(file) and name == func:
                print(
                    f"{label:30} calls={calls:6} self={own / args.keys:.3f}s/key "
                    f"cum={cum / args.keys:.3f}s/key"
                )
    print()
    if args.top:
        stats.sort_stats("cumulative").print_stats(args.top)
    if args.callees:
        stats.print_callees(args.callees)


if __name__ == "__main__":
    main()
