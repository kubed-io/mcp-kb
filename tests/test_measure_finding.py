"""scripts/measure_finding.py: the tasks file and the check that each answer is served."""

import sys
from pathlib import Path

import pytest
import yaml

from kubed.mcp_kb import KnowledgeBase
from kubed.mcp_kb.config import Config
from tests.conftest import serve_http

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import measure_finding

pytestmark = pytest.mark.unit


def _skill(root: Path, name: str) -> None:
    folder = root / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: The {name} skill.\n---\n\n# {name}\n"
    )


def _plugin(base: Path, name: str, skills: list[str]) -> dict:
    root = base / name
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(f'{{"name": "{name}"}}')
    for skill in skills:
        _skill(root, skill)
    return {"name": name, "source": f"file://{root}"}


@pytest.fixture(scope="module")
def kb_url(tmp_path_factory):
    """Two libraries: ``fruit`` of two plugins and ``tools`` of one."""
    base = tmp_path_factory.mktemp("plugins")
    plugins = [
        _plugin(base, "orchard", ["apple", "pear"]),
        _plugin(base, "grove", ["fig"]),
        _plugin(base, "shed", ["spade", "rake"]),
    ]
    config = Config.model_validate(
        {
            "plugins": plugins,
            "libraries": [
                {"name": "fruit", "plugins": ["orchard", "grove"]},
                {"name": "tools", "plugins": ["shed"]},
            ],
        }
    )
    kb = KnowledgeBase(config, tmp_path_factory.mktemp("cache"))
    with serve_http(kb) as url:
        yield url


def _tasks_file(tmp_path: Path, tasks: list[dict]) -> Path:
    path = tmp_path / "tasks.yaml"
    path.write_text(yaml.safe_dump(tasks))
    return path


def test_load_tasks_reads_the_twelve():
    tasks = measure_finding.load_tasks(measure_finding.TASKS)
    assert len(tasks) == 12
    for prefix in ("n8n-", "grafana-", "penpot-", "sp-"):
        assert len([t for t in tasks if t.id.startswith(prefix)]) == 3
    by_id = {t.id: t for t in tasks}
    assert len(by_id["grafana-load"].answers) == 3
    assert [t.id for t in tasks if len(t.answers) != 1] == ["grafana-load"]
    for task in tasks:
        for answer in task.answers:
            folder = answer.removesuffix("/SKILL.md").rstrip("/").rsplit("/", 1)[-1]
            assert folder not in task.text


_GOOD = {"id": "good", "text": "Find it.", "answers": ["skill://a/b/SKILL.md"]}


@pytest.mark.parametrize(
    ("tasks", "named"),
    [
        ([{"id": "no-text", "answers": ["skill://a/b/SKILL.md"]}], "no-text"),
        ([{"id": "no-answers", "text": "Find it."}], "no-answers"),
        ([{**_GOOD, "id": "bare", "answers": "skill://a/b/SKILL.md"}], "bare"),
        ([_GOOD, _GOOD], "good"),
        ([{**_GOOD, "id": "folder", "answers": ["skill://a/b/"]}], "folder"),
    ],
    ids=["no-text", "no-answers", "bare-answers", "duplicate-id", "not-a-skill"],
)
def test_load_tasks_refuses_a_malformed_file(tmp_path, tasks, named):
    with pytest.raises(SystemExit, match=named):
        measure_finding.load_tasks(_tasks_file(tmp_path, tasks))


async def test_unserved_names_each_missing_answer(tmp_path, kb_url):
    tasks = measure_finding.load_tasks(
        _tasks_file(
            tmp_path,
            [
                {
                    "id": "t1",
                    "text": "Find it.",
                    "answers": [
                        "skill://fruit/orchard/apple/SKILL.md",
                        "skill://fruit/orchard/ghost/SKILL.md",
                    ],
                },
                {
                    "id": "t2",
                    "text": "Find it.",
                    "answers": [
                        "skill://tools/grove/fig/SKILL.md",
                        "skill://fruit/grove/fig/SKILL.md",
                        "skill://tools/shed/rake/SKILL.md",
                    ],
                },
            ],
        )
    )
    assert await measure_finding.unserved(kb_url, tasks) == [
        "skill://fruit/orchard/ghost/SKILL.md",
        "skill://tools/grove/fig/SKILL.md",
    ]
