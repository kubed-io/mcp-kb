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
    + b"{a: " * 400
    + b"1"
    + b"}" * 400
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
            {
                "key": "metadata.seen.0",
                "from": "2026-01-02 03:04:05",
                "to": "2026-01-02T03:04:05",
            },
        ]
    }
    head, body = out.split(b"---\n")[1:3]
    assert yaml.safe_load(head) == {
        "name": "x",
        "description": "D.",
        "verified": "2026-07-26",
        "metadata": {"seen": ["2026-01-02T03:04:05"]},
    }
    assert body == b"Body\n"


def test_the_name_rule_sees_a_date_name_as_the_string_it_is_converted_to():
    out, row = conform.correct(b"---\nname: 2026-01-01\ndescription: D.\n---\n", "x")
    assert row == {
        "name": {"from": "2026-01-01", "to": "x"},
        "values": [{"key": "name", "from": "2026-01-01", "to": "2026-01-01"}],
    }
    assert yaml.safe_load(out.split(b"---\n")[1])["name"] == "x"


def test_a_valid_name_that_differs_from_its_folder_becomes_the_folder():
    raw = b"---\nname: other\ndescription: D.\n---\nB\r\n"
    assert conform.correct(raw, "x") == (
        b"---\nname: x\ndescription: D.\n---\nB\r\n",
        {"name": {"from": "other", "to": "x"}},
    )


@pytest.mark.parametrize(
    ("raw", "folder"),
    [
        (b"---\nname: x\ndescription: D.\n---\nB\n", "x"),  # valid
        (b"---\ndescription: D.\n---\nB\n", "x"),  # absent: SKL-5's
        (b"---\nname: 123\ndescription: D.\n---\nB\n", "x"),  # not a string
        (
            b"---\nname: MFA Deepdive\ndescription: D.\n---\nB\n",
            "MFA Deepdive",
        ),  # #167's
        (b"---\nname: x\nscore: .nan\n---\nB\n", "x"),  # refused as before
        (b"---\nname: Title Case\n1: one\n---\nB\n", "title-case"),  # non-string key
        (b"---\nname: [unclosed\n---\nB\n", "x"),  # does not parse
        (b"---\n- a\n- b\n---\nB\n", "x"),  # not a mapping
        (b"no frontmatter\n", "x"),
        (b"---\nname: Title Case\n---\nB\xff\n", "title-case"),  # not UTF-8
        (
            b"---\nname: Title Case\nverified: 2026-02-30\n---\nB\n",
            "title-case",
        ),  # no such date
        (DEEP, "title-case"),  # overflows the stack
        (b"---\r\nname: Title Case\r\n---\r\nB\r\n", "title-case"),  # CRLF delimiters
        (
            b"\xef\xbb\xbf---\nname: Title Case\ndescription: D.\n---\nB\n",
            "title-case",
        ),  # BOM
    ],
)
def test_what_is_not_corrected_is_left_byte_for_byte(raw, folder):
    assert conform.correct(raw, folder) == (raw, None)


def test_a_tree_corrects_each_outermost_skill_below_its_root(tmp_path):
    named = b"---\nname: {n}\ndescription: D.\n---\n"
    files = {
        "SKILL.md": TITLE,  # the tree's root
        "skills/a-b/SKILL.md": named.replace(b"{n}", b"A B"),
        "skills/a-b/examples/c/SKILL.md": named.replace(
            b"{n}", b"C Example"
        ),  # inside a skill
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


def test_a_skill_file_not_on_disk_yet_applies_and_a_folder_in_its_place_does_not(
    tmp_path,
):
    """A live download may land a ``SKILL.md`` the export lost (SRC-56)."""
    rel = PurePosixPath("s/a/SKILL.md")
    assert conform.applies(tmp_path, rel) is True
    (tmp_path / "s/a/SKILL.md").mkdir(parents=True)
    assert conform.applies(tmp_path, rel) is False


def _skill(name_line: str) -> bytes:
    return f"---\n{name_line}description: D.\n---\nB\n".encode()


@pytest.mark.parametrize(
    ("raw", "folder", "served"),
    [
        (_skill("name: MFA Deepdive\n"), "MFA Deepdive", "mfa-deepdive"),
        (_skill("name: Anything\n"), "ok", "ok"),  # folder keeps the rule
        (
            _skill(""),
            "Kerberoasting Triage",
            "kerberoasting-triage",
        ),  # absent: the folder
        (_skill("name:\n"), "Kerberoasting Triage", None),  # null: not a string
        (_skill("name: c2-beacon\n"), "C2 Beacon Investigation", "c2-beacon"),
        (
            _skill("name: '  Inbox  Rule--Abuse__Triage!! '\n"),
            "X Y",
            "inbox-rule-abuse-triage",
        ),
        (_skill(f"name: {'A' * 63} Bee\n"), "X Y", "a" * 63),  # cut, no "-" last
        (_skill("name: 日本語\n"), "日本語", None),  # nothing left
        (_skill("name: 日本語\n"), "Foo Bar", None),  # from name, not folder
        (_skill("name: ''\n"), "Foo Bar", None),
        (_skill("name: 123\n"), "Foo Bar", None),  # not a string
        (
            _skill("name: 2026-01-01\n"),
            "Foo Bar",
            "2026-01-01",
        ),  # a date: its ISO string
        (_skill("name: 2026-01-01T10:00:00\n"), "Foo Bar", "2026-01-01t10-00-00"),
        (b"---\r\nname: MFA Deepdive\r\n---\r\nB\r\n", "MFA Deepdive", None),  # CRLF
        (b"\xef\xbb\xbf" + _skill("name: MFA Deepdive\n"), "MFA Deepdive", None),  # BOM
        (b"# Just a body\n", "Foo Bar", None),  # no frontmatter
        (
            _skill("name: Foo\nverified: 2026-02-30\n"),
            "Foo Bar",
            None,
        ),  # would not carry it
        (DEEP, "Title Case", None),  # loads, will not dump
    ],
)
def test_a_folder_moves_only_when_its_skill_md_will_name_it(raw, folder, served):
    assert conform.served_folder(raw, folder) == served


DEEP_SKILL = b"---\nname: MFA Deepdive\ndescription: D.\n---\n\nSee references/a.md\n"


def _write(root, files):
    for rel, raw in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(raw)


def test_a_tree_serves_a_folder_that_breaks_the_rule_under_the_name_it_derives(
    tmp_path,
):
    _write(
        tmp_path,
        {
            "skills/MFA Deepdive/SKILL.md": DEEP_SKILL,
            "skills/MFA Deepdive/references/a.md": b"ref\n",
            "skills/Kerberoasting/SKILL.md": b"---\ndescription: D.\n---\n",  # case-only
            "skills/日本語/SKILL.md": "---\nname: 日本語\ndescription: D.\n---\n".encode(),
        },
    )
    assert conform.tree(tmp_path) == {
        "skills/kerberoasting": {
            "folder": {"from": "skills/Kerberoasting", "to": "skills/kerberoasting"}
        },
        "skills/mfa-deepdive": {
            "folder": {"from": "skills/MFA Deepdive", "to": "skills/mfa-deepdive"},
            "name": {"from": "MFA Deepdive", "to": "mfa-deepdive"},
        },
    }
    skills = tmp_path / "skills"
    assert sorted(p.name for p in skills.iterdir()) == [
        "kerberoasting",
        "mfa-deepdive",
        "日本語",
    ]
    assert (skills / "mfa-deepdive/SKILL.md").read_bytes() == DEEP_SKILL.replace(
        b"name: MFA Deepdive", b"name: mfa-deepdive"
    )
    assert (skills / "mfa-deepdive/references/a.md").read_bytes() == b"ref\n"
    assert (
        skills / "kerberoasting/SKILL.md"
    ).read_bytes() == b"---\ndescription: D.\n---\n"


def test_a_folder_named_from_a_date_is_recorded_with_the_date_it_converted(tmp_path):
    raw = b"---\nname: 2026-01-01\ndescription: D.\n---\nB\n"
    _write(tmp_path, {"skills/New Year/SKILL.md": raw})
    assert conform.tree(tmp_path) == {
        "skills/2026-01-01": {
            "folder": {"from": "skills/New Year", "to": "skills/2026-01-01"},
            "values": [{"key": "name", "from": "2026-01-01", "to": "2026-01-01"}],
        }
    }
    assert (tmp_path / "skills/2026-01-01/SKILL.md").read_bytes() == raw.replace(
        b"name: 2026-01-01", b"name: '2026-01-01'"
    )


def test_a_derived_folder_already_taken_in_its_directory_is_left_and_recorded(tmp_path):
    named = "---\nname: {}\ndescription: D.\n---\n"
    files = {
        "skills/mfa-deepdive/SKILL.md": named.format("mfa-deepdive").encode(),
        "skills/MFA Deepdive/SKILL.md": DEEP_SKILL,
        "skills/A B/SKILL.md": named.format("Twin").encode(),
        "skills/C D/SKILL.md": named.format("twin").encode(),
        "skills/Notes/SKILL.md": named.format("notes").encode(),
        "skills/notes": b"a plain file\n",
    }
    _write(tmp_path, files)
    assert conform.tree(tmp_path) == {
        "skills/MFA Deepdive": {
            "skipped": "folder 'MFA Deepdive' corrects to 'mfa-deepdive', which is already there"
        },
        "skills/twin": {
            "folder": {"from": "skills/A B", "to": "skills/twin"},
            "name": {"from": "Twin", "to": "twin"},
        },
        "skills/C D": {
            "skipped": "folder 'C D' corrects to 'twin', which folder 'A B' corrects to"
        },
        "skills/Notes": {
            "skipped": "folder 'Notes' corrects to 'notes', which is already there"
        },
    }
    for rel in (
        "skills/mfa-deepdive/SKILL.md",
        "skills/MFA Deepdive/SKILL.md",
        "skills/C D/SKILL.md",
        "skills/Notes/SKILL.md",
        "skills/notes",
    ):
        assert (tmp_path / rel).read_bytes() == files[rel], rel
