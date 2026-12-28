"""What ships in the image, what rebuilds it, and what the build must not redo.

Two questions asked from opposite ends, and they drift apart quietly.

*What rebuilds the image* is `image.yml`'s `paths:` filter; *what is in the
image* is the Dockerfile's COPY lines and the wheel — and what is in the wheel
is the `packages` list, which setuptools takes literally and which a test that
only reads it back cannot check. A file that the Dockerfile
copies but the filter does not watch changes the image and builds nothing —
`:latest` then silently keeps serving the old build. `scripts/requirements.py`
is exactly that shape: it is not in the wheel, but it decides which
dependencies the venv gets.

The rest pins the build's *shape*, because the venv hand-off is an optimisation
and an optimisation with no test is a thing someone helpfully undoes. The
expensive mistake it replaced — the runner reinstalling every dependency out of
the wheel the builder had just built — reads as perfectly ordinary Dockerfile.
"""

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from importlib import metadata

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO = pathlib.Path(__file__).resolve().parent.parent
PYPROJECT = REPO / "pyproject.toml"
IMAGE_WORKFLOW = REPO / ".github" / "workflows" / "image.yml"
TEST_WORKFLOW = REPO / ".github" / "workflows" / "test.yml"
DOCKERFILE = REPO / "Dockerfile"
COMPOSE = REPO / "docker-compose.yaml"
PYROSCOPE = REPO / ".pyroscope.yaml"

sys.path.insert(0, str(REPO / "scripts"))
import requirements  # noqa: E402 - needs the path above

# --------------------------------------------------------------------------
# Readers
# --------------------------------------------------------------------------


def dockerfile_stages() -> dict[str, list[str]]:
    """Each ``FROM ... AS <name>`` stage, as its list of instruction lines.

    Parsed rather than split on the word FROM, which also appears in the prose
    at the top of the file — a split finds the comment and silently returns an
    empty stage, and a test over an empty stage passes by testing nothing.
    """
    stages: dict[str, list[str]] = {}
    current = None
    for raw in DOCKERFILE.read_text().splitlines():
        line = raw.strip()
        if line.startswith("FROM ") and " AS " in line:
            current = line.rsplit(" AS ", 1)[1]
            stages[current] = []
        elif current is not None and line and not line.startswith("#"):
            stages[current].append(line)
    return stages


def copied_paths() -> set[str]:
    """Repo-relative paths the Dockerfile COPYs out of the build context.

    Only real source paths: `COPY --from=` moves things between stages and
    reaches no file in the repo, and `COPY . .` is the whole context.
    """
    found: set[str] = set()
    for lines in dockerfile_stages().values():
        for line in lines:
            if not line.startswith("COPY ") or "--from=" in line:
                continue
            source = line.split()[1]
            if source != ".":
                found.add(source)
    return found


def image_trigger_paths() -> list[set[str]]:
    """The ``paths:`` filter of each trigger in image.yml that has one."""
    # `on` is parsed as the boolean True by YAML 1.1, which is what PyYAML
    # implements — so it cannot be looked up by the string "on".
    spec = yaml.safe_load(IMAGE_WORKFLOW.read_text())
    triggers = spec.get("on", spec.get(True))
    return [
        set(t["paths"])
        for t in triggers.values()
        if isinstance(t, dict) and "paths" in t
    ]


def covered(path: str, patterns: set[str]) -> bool:
    """Whether a `paths:` filter would fire for ``path``.

    Only the two forms this repo uses: an exact path, and a `dir/**` prefix,
    which also covers a COPY of the directory itself.
    """
    for pattern in patterns:
        if pattern == path:
            return True
        if pattern.endswith("/**") and (
            path == pattern[:-3] or path.startswith(pattern[:-2])
        ):
            return True
    return False


def interpreters() -> dict[str, set[str]]:
    """Every statement this repo makes about which interpreters it supports."""
    data = tomllib.loads(PYPROJECT.read_text())
    matrix = yaml.safe_load(TEST_WORKFLOW.read_text())["jobs"]["test"]["strategy"][
        "matrix"
    ]["python-version"]
    return {
        "requires-python": {data["project"]["requires-python"].lstrip(">=")},
        "classifiers": {
            c.rsplit(" :: ", 1)[1]
            for c in data["project"]["classifiers"]
            if re.fullmatch(r"Programming Language :: Python :: 3\.\d+", c)
        },
        "test.yml": set(re.findall(r"3\.\d+", matrix)),
    }


# --------------------------------------------------------------------------
# Which interpreters this is
# --------------------------------------------------------------------------


def test_the_supported_interpreters_are_the_same_everywhere():
    """`requires-python`, the classifiers and the CI matrix are three
    statements of one fact, made in three files that drift silently.

    A pull request runs only the ends of the range, so an interpreter named in
    the metadata but missing from the matrix is a claim nothing checks until the
    merge — or until the release, since publish.yml gates on this workflow.
    """
    said = interpreters()
    assert said["classifiers"] == said["test.yml"]
    assert min(said["classifiers"], key=_version) == min(said["requires-python"])


def test_the_image_runs_the_newest_supported_interpreter():
    """The image is built on the newest interpreter the classifiers and CI claim.

    Renovate's hold on `python` used to keep the base image from moving alone. Now the
    Dockerfile's default, compose's (which the CI bake builds with) and the newest
    classifier are one fact, and a bump of one is a bump of all three, or a red suite.
    """
    newest = max(interpreters()["classifiers"], key=_version)
    dockerfile = re.search(r"^ARG PY_VERSION=(\S+)$", DOCKERFILE.read_text(), re.M)
    args = yaml.safe_load(COMPOSE.read_text())["services"]["mcp-kb"]["build"]["args"]
    assert dockerfile and dockerfile.group(1) == newest
    assert args["PY_VERSION"] == "${PY_VERSION:-" + newest + "}"


def test_the_pygit2_floor_has_the_api_the_git_source_calls():
    """`Remote.list_heads` first exists in pygit2 1.19.

    1.15 to 1.18 have `ls_remotes` and nothing else, so a lower floor resolves —
    on any interpreter old enough for pip to pick one — to a pygit2 that sends
    `KnowledgeBase.__init__` out with an uncaught `AttributeError`. 1.19 is also the
    first release to require Python 3.11, which is why the floor here and the
    floor in `requires-python` move together.
    """
    data = tomllib.loads(PYPROJECT.read_text())
    pin = next(d for d in data["project"]["dependencies"] if d.startswith("pygit2"))
    assert _version(pin.removeprefix("pygit2>=")) >= (1, 19)
    assert _version(data["project"]["requires-python"].lstrip(">=")) >= (3, 11)


def test_the_kubed_mcp_range_keeps_the_fixes_kb_relies_on():
    """The floor is the oldest kubed-mcp with what kb counts on, the ceiling a break.

    0.19.2 serves a prompt whose name an earlier plugin has as `<name>@<plugin>`,
    where 0.19.1 refused its plugin (PRM-44).
    0.19.1 labels a folder's own read in the call metrics as its index's (CFG-21).
    0.19.0 reads a folder's own address as its `_index.md` (SKL-70), which kb's hint
    is narrowed against, and knows claude.ai and Gemini on the web. 0.18.0 is the
    release whose config reads an `env://` or `file://` reference, which a
    source's `auth` is written against, and counts a file blank at load as missing (CFG-27).
    0.17.0 is the sign-in, `auth.token` and `oidc`, which kb loads and which close
    `/mcp` and `/reindex`. 0.16.0 is the release that serves a body line that is only an `@` include as the
    file's text, as SKL-25 and PRM-12 say. 0.15.0 is the first whose rules are always
    on or scoped by paths, which the wiki's Rules section is written against. 0.14.0
    is the first release that supports Python 3.15, which the image runs on: its
    telemetry extra takes pyroscope-io 2.x, the first with cp315 wheels.
    0.13.0, on FastMCP 4.2.8, names this server's addresses in a tool's error in the
    gateway's prefix, as its result does, which kb's hint on the `read_resource`
    tool is written against. 0.12.0 serves every leading part of a namespace as a
    folder, a prompt's and an agent's address in `_meta` and a prompt rendered at
    its address, which kb's
    suite and spec are written against. 0.10.2 takes a read's prefix off before
    FastMCP's own lookup and kb's middleware, and names a miss by the address as
    sent, which kb's hint is written against. 0.10.1 refuses to start beside a
    second route on its OpenAPI document's paths while `server.openapi` is on, which
    kb steps aside for, and floors the telemetry extra at OpenTelemetry 1.46.1,
    without which telemetry silently does not start. 0.10.0 is the `server`
    section, its `openapi` item and the top-level `transport` kb's config is written
    against. 0.9.0 moves the probes, the schemes and the gateway form, 0.8.0 labels
    profiles with the image's source and writes .pyroscope.yaml, 0.7.1 keeps a cold
    pod answering while it builds, and 0.7.0 lists one way per Via. 0.5.2 is the
    first release that leaves a skill's hidden files (a `.env`) out, which kb no
    longer guards itself. Pre-1.0, a minor is a break: 0.20 waits for its owner.
    """
    data = tomllib.loads(PYPROJECT.read_text())
    pin = next(
        d for d in data["project"]["dependencies"] if d.startswith("kubed-mcp>=")
    )
    floor, ceiling = pin.removeprefix("kubed-mcp>=").split(",")
    assert _version(floor) >= (0, 19, 2)
    assert _version(ceiling.removeprefix("<")) == (0, 20)
    extras = data["project"]["optional-dependencies"]
    assert extras["telemetry"] == ["kubed-mcp[telemetry]"]
    assert "kubed-mcp[telemetry]" in extras["test"]


def test_the_webdav4_floor_is_the_one_the_suite_was_run_against():
    """0.11 is a *tested* floor, not a known minimum.

    Nothing here can tell when `ls(detail=True)` started passing the ETag
    through, and the ETag is the whole of how a WebDAV source decides whether a
    file moved. 0.11.0 is both the newest release and the version the suite
    runs against, so CI resolving to newest resolves to what was tested —
    lowering the floor means proving the lower one works, not guessing.
    """
    data = tomllib.loads(PYPROJECT.read_text())
    pin = next(d for d in data["project"]["dependencies"] if d.startswith("webdav4"))
    assert _version(pin.rsplit(">=", 1)[1]) >= (0, 11)
    assert "[fsspec]" in pin, "WebdavFileSystem comes from the extra, not the core"


def _version(text: str) -> tuple[int, ...]:
    """The release part alone: `0.10.0rc1` is (0, 10, 0)."""
    release = re.match(r"\d+(?:\.\d+)*", text)
    assert release, text
    return tuple(int(part) for part in release.group().split("."))


# --------------------------------------------------------------------------
# What is in the wheel
# --------------------------------------------------------------------------


def test_every_package_in_the_tree_is_declared():
    """`packages` is a literal list, and a subpackage is not implied by it.

    `kubed.mcp_kb.sources` ships only because setuptools_scm's file finder sweeps
    the checkout, which a build from an exported tarball has no way to do — so
    the list has to name every package itself, and nothing but this notices
    when a new one is added.
    """
    data = tomllib.loads(PYPROJECT.read_text())
    declared = set(data["tool"]["setuptools"]["packages"])
    found = {
        str(init.parent.relative_to(REPO)).replace("/", ".")
        for init in REPO.glob("kubed/mcp_kb/**/__init__.py")
    }
    assert found, "no package found in the tree — this test proves nothing"
    assert found == declared


@pytest.fixture
def built_wheel(tmp_path):
    """A wheel built from a copy of the repo with no `.git`.

    That is the case the setuptools_scm file finder cannot rescue, so what
    ships is only what `packages` names explicitly. Shared by every test that
    needs to inspect the wheel itself rather than what `pyproject.toml` merely
    declares.
    """
    source = tmp_path / "src"
    shutil.copytree(
        REPO,
        source,
        ignore=shutil.ignore_patterns(
            ".git", "dist", "build", "*.egg-info", "__pycache__", ".*_cache"
        ),
    )
    env = {**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": "0.0.0"}
    _run([sys.executable, "-m", "build", "--wheel", "--no-isolation"], source, env)
    return next((source / "dist").glob("*.whl")), env


@pytest.mark.integration
def test_the_built_wheel_imports_with_no_checkout_to_sweep(built_wheel, tmp_path):
    """The end of the argument: build it, install it, import it.

    Installed into a directory of its own, so what imports is the wheel's
    `kubed.mcp_kb` and never this repository's.
    """
    wheel, env = built_wheel
    installed = tmp_path / "installed"
    _run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "-t",
            str(installed),
            str(wheel),
        ],
        tmp_path,
        env,
    )

    env["PYTHONPATH"] = os.pathsep.join([str(installed), env.get("PYTHONPATH", "")])
    _run(
        [sys.executable, "-c", "from kubed.mcp_kb.server import KnowledgeBase"],
        tmp_path,
        env,
    )


@pytest.mark.integration
def test_kubed_is_a_namespace_package(built_wheel):
    """No `kubed/__init__.py`, in the tree or in the wheel.

    That absence is what makes `kubed` a PEP 420 namespace rather than an
    ordinary package -- the one thing that lets this wheel's `kubed.mcp_kb` and
    the sibling `selenium-flow`'s `kubed.selenium_flow` install into the same
    site-packages without one clobbering the other's `kubed/__init__.py`.
    """
    assert not (REPO / "kubed" / "__init__.py").exists()
    wheel, _ = built_wheel
    with zipfile.ZipFile(wheel) as archive:
        assert "kubed/__init__.py" not in archive.namelist()


def test_the_shared_platform_imports_from_the_installed_environment():
    """`kubed.mcp` is the sibling distribution `kubed-mcp`, beside `kubed.mcp_kb`.

    Imported from whatever is installed rather than this checkout, so a
    dependency that resolved but did not land (or landed as something that is
    not the namespace package) fails CI instead of the first release to use it.
    """
    import kubed.mcp

    assert isinstance(kubed.mcp.__version__, str)
    assert kubed.mcp.__version__


def _run(command, cwd, env):
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)
    assert done.returncode == 0, f"{command[2:]} failed:\n{done.stdout}\n{done.stderr}"
    return done


# --------------------------------------------------------------------------
# What rebuilds the image
# --------------------------------------------------------------------------


def test_the_workflow_has_the_path_filters_this_is_about():
    """If the filters ever go away, the two tests below pass vacuously.

    There is exactly one, on `push: main`. `pull_request` has no filter because
    it has no trigger — a multi-arch build is most of a PR's wait for a signal
    that rarely differs from the merge build, which is the one anyone pulls.
    """
    filters = image_trigger_paths()
    assert len(filters) == 1, "expected exactly one paths-filtered trigger"
    assert filters[0], "image.yml has a paths filter with nothing in it"


def test_the_packaged_source_rebuilds_the_image():
    """Everything in the wheel is in the image, so it has to rebuild it."""
    data = tomllib.loads(PYPROJECT.read_text())
    packages = data["tool"]["setuptools"]["packages"]
    assert packages, "pyproject declares no packages — this test proves nothing"
    for filters in image_trigger_paths():
        for package in packages:
            directory = package.split(".")[0] + "/"
            assert covered(directory, filters), (
                f"{package} ships in the image, but image.yml will not rebuild"
                f" when it changes. Add it to the paths filter."
            )


def test_everything_the_dockerfile_copies_rebuilds_the_image():
    """The drift this file exists for.

    Neither `scripts/requirements.py` nor `examples/config.yaml` is in the
    wheel, so nothing about the package points at them — but the Dockerfile
    COPYs each, and each decides what the image contains. Watching some and
    not others is how a change to the rest builds nothing at all.
    """
    copied = copied_paths()
    assert {"examples/config.yaml", "scripts/requirements.py"} <= copied, (
        "the Dockerfile no longer copies what this test expects — revisit it"
    )
    for filters in image_trigger_paths():
        for path in copied:
            assert covered(path, filters), (
                f"the Dockerfile copies {path}, but image.yml will not rebuild"
                " when it changes"
            )


# --------------------------------------------------------------------------
# The shape of the build
# --------------------------------------------------------------------------


def test_the_dependencies_are_installed_before_the_source():
    """The whole point of the ordering.

    `COPY . .` brings .git with it, because setuptools_scm needs it — so putting
    it in front of the install meant every commit reinstalled fastmcp,
    docs-only ones included.
    """
    builder = dockerfile_stages()["builder"]
    deps_copy = builder.index("COPY pyproject.toml ./")
    install = next(i for i, ln in enumerate(builder) if "requirements.txt" in ln)
    source_copy = builder.index("COPY . .")
    assert deps_copy < install < source_copy


def test_the_runner_receives_a_venv_and_installs_nothing():
    """A venv is one directory holding the libraries and the console script, so
    `COPY --from` moves the whole installed program in one instruction.

    That is what lets the builder be fat and the runner slim WITHOUT the runner
    resolving and downloading every dependency a second time — which is what it
    used to do, out of the wheel the builder had just finished building.
    """
    runner = dockerfile_stages()["runner"]
    assert "COPY --from=builder /opt/venv /opt/venv" in runner
    assert not [ln for ln in runner if "pip install" in ln]
    assert "COPY . ." not in runner, "the source has no business in the runner"


def test_nothing_is_copied_from_a_skills_stage():
    """The image bakes nothing: there is no `skills` stage left to copy from."""
    body = DOCKERFILE.read_text()
    assert "COPY --from=skills" not in body
    assert "AS skills" not in body


def test_the_cache_directory_exists_for_the_runtime_user():
    """A source is fetched into this directory at start, as uid 65534 — the same
    uid `USER` switches to — so it has to be owned before that switch happens."""
    runner = dockerfile_stages()["runner"]
    assert any(
        "mkdir -p /var/cache/mcp-kb" in ln and "chown 65534:65534" in ln
        for ln in runner
    )


def test_pip_is_removed_before_the_venv_is_copied():
    """/opt/venv is copied whole, so anything left in it ships.

    pip is a build tool at whatever version was latest that day, and removing it
    is also what keeps .hadolint.yaml's DL3013 waiver true.
    """
    builder = dockerfile_stages()["builder"]
    assert any(ln.startswith("pip uninstall") and "pip" in ln for ln in builder)


def test_no_tracked_path_is_left_out_of_the_build_context():
    """setuptools_scm reads a tracked file missing from the context as an edit,
    and versions a release build `.devN` with a date (HTTP-60).

    git reads `.dockerignore` a little more broadly than Docker does, so this
    errs on the side of flagging a pattern.
    """
    if not (REPO / ".git").exists() or shutil.which("git") is None:
        pytest.skip("needs the git checkout")
    left_out = subprocess.run(
        ["git", "ls-files", "-ci", "--exclude-from=.dockerignore"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert left_out == []


def test_the_release_version_is_checked_between_the_install_and_the_pip_removal():
    """The check reads the installed version, so it follows `pip install .`, and it
    may borrow pip's `packaging`, so it precedes `pip uninstall pip` (HTTP-61)."""
    builder = dockerfile_stages()["builder"]
    install = builder.index("pip install --no-cache-dir .")
    check = builder.index("python scripts/check_version.py")
    removal = builder.index("pip uninstall --yes pip")
    assert install < check < removal


def test_the_runner_copies_nothing_from_the_context_but_the_example_config():
    """Neither `.git` nor `.github/` reaches the final image (HTTP-60), though
    the builder's context keeps both."""
    runner = dockerfile_stages()["runner"]
    assert [ln for ln in runner if ln.startswith("COPY ")] == [
        "COPY --from=builder /opt/venv /opt/venv",
        "COPY examples/config.yaml /etc/mcp-kb/config.yaml",
    ]


def test_no_stage_reaches_for_apt():
    """Nothing here clones or compiles: pygit2 ships prebuilt wheels, and
    `builder` needs git only for setuptools_scm, which python:${PY_VERSION}
    already carries. An apt-get appearing anywhere means a dependency stopped
    shipping a wheel for some target architecture."""
    for lines in dockerfile_stages().values():
        assert not any("apt-get" in ln for ln in lines)


def test_nothing_inherits_the_build_tooling():
    """A stage FROM the builder would carry git, the toolchain and the source
    into whatever it becomes."""
    body = DOCKERFILE.read_text()
    assert "FROM python:${PY_VERSION} AS builder" in body
    assert "FROM python:${PY_VERSION}-slim AS runner" in body
    assert "FROM builder" not in body


def test_the_image_names_the_config_file_and_matches_the_defaults():
    """The image names its config file with ``CONFIG_FILE``, never the ``CONFIG``
    kb no longer reads, and the rest of its env are the config's own defaults,
    or the two silently drift apart. Its TRANSPORT is its own choice (HTTP-34)."""
    from kubed.mcp_kb.config import Config, Server, schema

    runner = "\n".join(dockerfile_stages()["runner"])
    env = dict(re.findall(r"\b([A-Z_]+)=(\S+?)\s*\\?$", runner, re.MULTILINE))
    assert "CONFIG" not in env
    assert env["CONFIG_FILE"] == "/etc/mcp-kb/config.yaml"
    assert f"COPY examples/config.yaml {env['CONFIG_FILE']}" in runner
    assert pathlib.Path(env["CACHE_DIR"]) == Config.model_fields["cache_dir"].default
    server = Server()
    assert (env["HOST"], int(env["PORT"])) == (server.host, server.port)
    assert env["TRANSPORT"] == "http"
    assert schema()["properties"]["transport"]["default"] == "stdio"


def test_compose_serves_http():
    """The bake file runs the image as the image runs: over http."""
    env = yaml.safe_load(COMPOSE.read_text())["services"]["mcp-kb"]["environment"]
    assert env["TRANSPORT"] == "${TRANSPORT:-http}"


def test_the_image_names_its_source_after_every_run():
    """HTTP-49: the labels change with every commit, so nothing below them may rebuild."""
    runner = dockerfile_stages()["runner"]
    at = runner.index("ARG GIT_SHA")
    assert not [ln for ln in runner[at:] if ln.startswith("RUN ")]
    tail = "\n".join(runner[at:])
    assert "SERVICE_REPOSITORY=https://github.com/kubed-io/mcp-kb" in tail
    assert "SERVICE_GIT_REF=${GIT_SHA}" in tail
    assert runner[-1] == 'ENTRYPOINT ["mcp-kb"]'


def test_the_bake_passes_the_commit_and_no_stand_in():
    """An empty ref is no label; `latest` would link every frame to a 404."""
    args = yaml.safe_load(COMPOSE.read_text())["services"]["mcp-kb"]["build"]["args"]
    assert args["GIT_SHA"] == "${GIT_SHA:-}"


def test_the_pyroscope_file_says_how_it_is_made():
    """D6: generated in the image, never by hand; CI warns when it goes stale."""
    first = PYROSCOPE.read_text().splitlines()[0]
    assert first == (
        "# Generated by `python -m kubed.mcp.pyroscope --write kubed-mcp-kb`"
        " inside the server's image."
    )


def test_the_copied_venv_is_proved_to_work_at_build_time():
    """Copying a venv across image variants assumes the interpreter is at the
    same path and every wheel is self-contained.

    True here, and worth failing the BUILD over rather than a running pod: the
    import pulls the whole dependency tree.
    """
    runner = dockerfile_stages()["runner"]
    assert any("kubed.mcp_kb.server" in ln for ln in runner)
    assert any(
        "import pyroscope" in ln
        and "opentelemetry.sdk" in ln
        and "kubed.mcp_kb.server" in ln
        for ln in runner
    )


def test_the_project_install_resolves_its_dependencies():
    """Not `--no-deps`.

    pip reports everything already satisfied by the layer above and installs
    only this project, so the ordinary install costs nothing — and it self-heals
    if pyproject and the generated list ever drift, which `--no-deps` would
    instead ship as an ImportError.
    """
    builder = dockerfile_stages()["builder"]
    install = next(
        ln for ln in builder if ln.startswith("pip install") and ln.endswith(" .")
    )
    assert "--no-deps" not in install


# --------------------------------------------------------------------------
# The requirement list the build installs from
# --------------------------------------------------------------------------


def test_the_runtime_list_is_what_pyproject_declares():
    """The list has to come out of pyproject, not be restated in the Dockerfile."""
    data = tomllib.loads(PYPROJECT.read_text())
    assert requirements.runtime(data, []) == data["project"]["dependencies"]


def test_telemetry_is_the_one_runtime_extra_and_the_image_asks_for_it():
    """[build], [measure] and [test] are tooling; [telemetry] is the image's alone."""
    data = tomllib.loads(PYPROJECT.read_text())
    extras = data["project"]["optional-dependencies"]
    assert set(extras) == {"build", "measure", "test", "telemetry"}
    assert extras["telemetry"] == ["kubed-mcp[telemetry]"]
    generate = next(
        ln for ln in dockerfile_stages()["builder"] if "requirements.py runtime" in ln
    )
    assert re.findall(r"--extra\s+(\S+)", generate) == ["telemetry"]


def test_the_package_alone_does_not_require_the_profiler():
    data = tomllib.loads(PYPROJECT.read_text())
    plain = requirements.runtime(data, [])
    assert not [d for d in plain if "[telemetry]" in d or "pyroscope" in d]
    assert requirements.runtime(data, ["telemetry"]) == [
        *plain,
        "kubed-mcp[telemetry]",
    ]


def test_the_audit_covers_what_the_image_installs():
    """The Dependency Audit installs the extras the image does, and so audits the
    profiler and OpenTelemetry the image ships through kubed-mcp's own
    ``telemetry`` extra: an audit of the plain install passes over all of it."""
    lint = yaml.safe_load((REPO / ".github" / "workflows" / "lint.yml").read_text())
    steps = lint["jobs"]["deps"]["steps"]
    install = next(s for s in steps if s.get("name") == "Install Runtime Dependencies")
    audited = re.fullmatch(
        r'pip install --editable "\.\[([\w,]*)\]"', install["run"].strip()
    )
    assert audited, install["run"]
    generate = next(
        ln for ln in dockerfile_stages()["builder"] if "requirements.py runtime" in ln
    )
    image = re.findall(r"--extra\s+(\S+)", generate)
    assert sorted(audited[1].split(",")) == sorted(image)

    # What the extra brings in is kubed-mcp's to declare: the packages the
    # image's smoke test imports are among them, so the audit reaches them.
    telemetry = [
        re.split(r"[\s;<>=!~\[]", req, maxsplit=1)[0].lower()
        for req in metadata.requires("kubed-mcp") or []
        if re.search(r"""extra\s*==\s*["']telemetry["']""", req)
    ]
    assert {"pyroscope-io", "opentelemetry-sdk"} <= set(telemetry), telemetry


def test_an_extra_that_does_not_exist_says_which_do():
    data = tomllib.loads(PYPROJECT.read_text())
    with pytest.raises(SystemExit) as raised:
        requirements.runtime(data, ["nope"])
    assert "build" in str(raised.value) and "test" in str(raised.value)


def test_the_build_list_is_the_pep_518_one():
    data = tomllib.loads(PYPROJECT.read_text())
    assert requirements.build(data, []) == data["build-system"]["requires"]


def test_the_build_kind_refuses_a_runtime_extra():
    with pytest.raises(SystemExit):
        requirements.main(["build", "--extra", "test"])
