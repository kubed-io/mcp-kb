"""Correcting a third-party SKILL.md: the name rule's outcomes, YAML dates, and the tree walk."""

from pathlib import PurePosixPath

import pytest
import yaml

from kubed.mcp_kb.catalogue import conform

pytestmark = pytest.mark.unit


TITLE = (
    b"---\nname: Cloud Stolen Credential First Use\ndescription: Triage.\n---\n"
    b"\r\n# Body\r\nkept\r\n"
)

# A broken name over frontmatter 400 mappings deep: it loads, but walking or
# dumping it overflows the stack, on Python 3.11 as on 3.14.
DEEP = (
    b"---\nname: Title Case\ndescription: D.\ndeep: "
    + b"{a: " * 400 + b"1" + b"}" * 400
    + b"\n---\nB\n"
)


def test_a_name_that_breaks_the_rule_becomes_its_folder():
    out, row = conform.correct(TITLE, "cloud-stolen-credential-first-use")
    assert row == {
        "name": {
            "from": "Cloud Stolen Credential First Use",
            "to": "cloud-stolen-credential-first-use",
        }
    }
    assert out == (
        b"---\nname: cloud-stolen-credential-first-use\ndescription: Triage.\n---\n"
        b"\r\n# Body\r\nkept\r\n"
    )


def test_dates_become_iso_strings_wherever_they_sit():
    raw = (
        b"---\nname: x\ndescription: D.\nverified: 2026-07-26\n"
        b"metadata:\n  seen: [2026-01-02T03:04:05]\n---\nBody\n"
    )
    out, row = conform.correct(raw, "x")
    assert row == {
        "values": [
            {"key": "verified", "from": "2026-07-26", "to": "2026-07-26"},
            {"key": "metadata.seen.0", "from": "2026-01-02 03:04:05", "to": "2026-01-02T03:04:05"},
        ]
    }
    head, body = out.split(b"---\n")[1:3]
    assert yaml.safe_load(head) == {
        "name": "x", "description": "D.", "verified": "2026-07-26",
        "metadata": {"seen": ["2026-01-02T03:04:05"]},
    }
    assert body == b"Body\n"


def test_a_date_name_is_converted_and_then_keeps_the_rule():
    out, row = conform.correct(b"---\nname: 2026-01-01\ndescription: D.\n---\n", "x")
    assert row == {"values": [{"key": "name", "from": "2026-01-01", "to": "2026-01-01"}]}
    assert yaml.safe_load(out.split(b"---\n")[1])["name"] == "2026-01-01"


@pytest.mark.parametrize(
    ("raw", "folder"),
    [
        (b"---\nname: x\ndescription: D.\n---\nB\n", "x"),                 # valid
        (b"---\nname: other\ndescription: D.\n---\nB\n", "x"),             # valid, not its folder
        (b"---\ndescription: D.\n---\nB\n", "x"),                          # absent: SKL-5's
        (b"---\nname: 123\ndescription: D.\n---\nB\n", "x"),               # not a string
        (b"---\nname: MFA Deepdive\ndescription: D.\n---\nB\n", "MFA Deepdive"),  # #167's
        (b"---\nname: x\nscore: .nan\n---\nB\n", "x"),                     # refused as before
        (b"---\nname: Title Case\n1: one\n---\nB\n", "title-case"),        # non-string key
        (b"---\nname: [unclosed\n---\nB\n", "x"),                          # does not parse
        (b"---\n- a\n- b\n---\nB\n", "x"),                                 # not a mapping
        (b"no frontmatter\n", "x"),
        (b"---\nname: Title Case\n---\nB\xff\n", "title-case"),            # not UTF-8
        (b"---\nname: Title Case\nverified: 2026-02-30\n---\nB\n", "title-case"),  # no such date
        (DEEP, "title-case"),                                               # overflows the stack
        (b"---\r\nname: Title Case\r\n---\r\nB\r\n", "title-case"),         # CRLF delimiters
    ],
)
def test_what_is_not_corrected_is_left_byte_for_byte(raw, folder):
    assert conform.correct(raw, folder) == (raw, None)


def test_a_tree_corrects_each_outermost_skill_below_its_root(tmp_path):
    named = b"---\nname: {n}\ndescription: D.\n---\n"
    files = {
        "SKILL.md": TITLE,                                                # the tree's root
        "skills/a-b/SKILL.md": named.replace(b"{n}", b"A B"),
        "skills/a-b/examples/c/SKILL.md": named.replace(b"{n}", b"C Example"),  # inside a skill
        ".hidden/d/SKILL.md": named.replace(b"{n}", b"D D"),
        ".claude/skills/e/SKILL.md": named.replace(b"{n}", b"E"),
    }
    for rel, raw in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(raw)

    assert conform.tree(tmp_path) == {
        ".claude/skills/e": {"name": {"from": "E", "to": "e"}},
        "skills/a-b": {"name": {"from": "A B", "to": "a-b"}},
    }
    for rel in ("SKILL.md", "skills/a-b/examples/c/SKILL.md", ".hidden/d/SKILL.md"):
        assert (tmp_path / rel).read_bytes() == files[rel], rel
    assert b"name: a-b\n" in (tmp_path / "skills/a-b/SKILL.md").read_bytes()
    assert conform.tree(tmp_path / "absent") == {}


def test_a_skill_file_not_on_disk_yet_applies_and_a_folder_in_its_place_does_not(tmp_path):
    """A live download may land a ``SKILL.md`` the export lost (SRC-56)."""
    rel = PurePosixPath("s/a/SKILL.md")
    assert conform.applies(tmp_path, rel) is True
    (tmp_path / "s/a/SKILL.md").mkdir(parents=True)
    assert conform.applies(tmp_path, rel) is False
