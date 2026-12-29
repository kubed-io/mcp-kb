import pytest

from kubed.mcp_kb.catalogue.names import QualifiedNames, split_frontmatter

pytestmark = pytest.mark.unit

W = "skill://kit/writing/SKILL.md"
NAMES = QualifiedNames(
    plugins=(
        (
            "kit",
            {
                "writing": (W,),
                "twin": ("skill://kit/a/twin/SKILL.md", "skill://kit/b/twin/SKILL.md"),
            },
        ),
        ("kit-extra", {"ops": ("skill://kit/ops/SKILL.md",)}),
        ("kit", {"late": ("skill://kit/late/SKILL.md",)}),
    )
)


def test_a_qualified_name_reads_as_the_skill_address():
    assert NAMES.rewrite("Load kit:writing, then /kit:writing.") == (
        f"Load {W}, then {W}."
    )
    assert NAMES.rewrite("(`kit-extra:ops`)") == "(`skill://kit/ops/SKILL.md`)"


def test_a_name_in_fenced_code_is_rewritten_alike():
    # SKL-54 has no fence exception: writing-plans' plan header sits in one.
    fenced = "```markdown\n> REQUIRED SUB-SKILL: Use kit:writing (recommended)\n```\n"
    assert NAMES.rewrite(fenced) == fenced.replace("kit:writing", W)


def test_the_first_plugin_of_that_name_that_serves_it_answers():
    assert NAMES.rewrite("kit:late") == "skill://kit/late/SKILL.md"


def test_a_name_inside_a_longer_token_is_left_alone():
    for text in (
        "https://kit:writing",
        "a/kit:writing",
        "kb+kit:writing",
        "kit:writing.md",
        "kit:writing/x",
        "kit:writing:x",
        "xkit:writing",
        "skill://kit:writing",
        "kit:writing-",
        "kit:writing./x",
        "kit:writing.:x",
    ):
        assert NAMES.rewrite(text) == text


def test_a_placeholder_is_never_a_name():
    names = QualifiedNames(
        plugins=(
            ("input", {"topic": ("skill://kit/topic/SKILL.md",)}),
            ("tool", {"x": ("skill://kit/x/SKILL.md",)}),
        )
    )
    for text in ("${input:topic}", "#tool:x", "{input:topic}"):
        assert names.rewrite(text) == text
    assert names.rewrite("see input:topic") == "see skill://kit/topic/SKILL.md"


def test_what_does_not_resolve_is_served_as_written():
    for text in (
        "kit:nope",
        "other:writing",
        "kit:twin",
        "/kit:db:migrate",
        "kit:Writing",
        "Note: kit",
    ):
        assert NAMES.rewrite(text) == text
    assert QualifiedNames().rewrite("kit:writing") == "kit:writing"


def test_preload_resolves_qualified_and_own_bare_names():
    assert NAMES.preload(
        ["kit:writing", " writing ", "ops", "kit-extra:ops", "twin", "nope", 3]
    ) == {
        "kit:writing": W,
        "writing": W,
        "kit-extra:ops": "skill://kit/ops/SKILL.md",
    }
    assert NAMES.preload("kit:writing, writing") == {"kit:writing": W, "writing": W}
    assert NAMES.preload(None) == {} and NAMES.preload({"a": 1}) == {}


def test_split_frontmatter_keeps_the_block_whole():
    assert split_frontmatter("---\nname: a\n---\nbody kit:writing\n") == (
        "---\nname: a\n---\n",
        "body kit:writing\n",
    )
    assert split_frontmatter("no block\n") == ("", "no block\n")
    assert split_frontmatter("---\nunterminated\n") == ("", "---\nunterminated\n")
    assert split_frontmatter("---\nname: a\n--- \nbody\n") == (
        "---\nname: a\n--- \n",
        "body\n",
    )
    assert split_frontmatter("----\nname: a\n----\nbody\n") == (
        "----\nname: a\n----\n",
        "body\n",
    )


DEEP = QualifiedNames(
    (("kit", {"writing": ("skill://kit/writing/SKILL.md",)}),),
    has_file=lambda uri, p: p == "references/a.md",
)


def test_a_deep_name_reads_as_the_file_address():
    assert DEEP.rewrite("see kit:writing/references/a.md now") == (
        "see skill://kit/writing/references/a.md now"
    )


def test_a_deep_name_ends_before_a_closing_dot():
    assert DEEP.rewrite("kit:writing/references/a.md.") == (
        "skill://kit/writing/references/a.md."
    )


def test_a_deep_name_to_no_file_stays_as_written():
    for text in (
        "kit:writing/references/b.md",
        "kit:writing/references",
        "kit:writing/references/",
    ):
        assert DEEP.rewrite(text) == text


def test_what_is_not_a_deep_name_stays_as_written():
    for text in (
        "/kit:writing/references/a.md",
        "kit:writing/.env",
        "kit:writing/references/a.md:x",
        "a/kit:writing/references/a.md",
    ):
        assert DEEP.rewrite(text) == text


def test_preload_resolves_no_deep_name():
    assert DEEP.preload(["kit:writing/references/a.md", "kit:writing"]) == {
        "kit:writing": "skill://kit/writing/SKILL.md"
    }


DRAW = "prompt://lib/kit/draw.md"
CITED = QualifiedNames(
    plugins=(
        (
            "kit",
            {
                "both": ("skill://lib/kit/both/SKILL.md",),
                "twin": ("skill://lib/a/twin/SKILL.md", "skill://lib/b/twin/SKILL.md"),
            },
        ),
        ("pad", {}),
        ("kit", {"late": ("skill://lib/other/late/SKILL.md",)}),
    ),
    prompts=(
        (
            "kit",
            {
                "draw": (DRAW,),
                "both": ("prompt://lib/kit/both.md",),
                "twin": ("prompt://lib/kit/twin.md",),
                "late": ("prompt://lib/kit/late.md",),
                "pair": ("prompt://lib/kit/a/pair.md", "prompt://lib/kit/b/pair.md"),
            },
        ),
        ("pad", {"only": ("prompt://lib/pad/only.md",)}),
        (
            "kit",
            {
                "draw": ("prompt://lib/other/draw.md",),
                "pair": ("prompt://lib/other/pair.md",),
                "more": ("prompt://lib/other/more.md",),
            },
        ),
    ),
    has_file=lambda uri, p: True,
)


def test_a_prompts_name_reads_as_its_address():
    assert CITED.rewrite("[draw](kit:draw), `pad:only`.") == (
        f"[draw]({DRAW}), `prompt://lib/pad/only.md`."
    )


def test_a_slash_before_a_prompts_name_keeps_it_as_typed():
    # What a person types; a skill's loses its slash as before.
    assert CITED.rewrite("/kit:draw") == "/kit:draw"
    assert CITED.rewrite("/kit:both") == "skill://lib/kit/both/SKILL.md"


def test_a_skill_of_the_name_answers_before_any_prompt():
    assert CITED.rewrite("kit:both") == "skill://lib/kit/both/SKILL.md"
    # Of a later plugin of that name too: what read as a skill still does.
    assert CITED.rewrite("kit:late") == "skill://lib/other/late/SKILL.md"
    # An ambiguous skill is served as written, never as the prompt.
    assert CITED.rewrite("kit:twin") == "kit:twin"


def test_the_first_plugin_of_that_name_with_the_prompt_answers():
    assert CITED.rewrite("kit:more") == "prompt://lib/other/more.md"
    # Two of one stem in it are ambiguous, whatever a later plugin serves.
    assert CITED.rewrite("kit:pair") == "kit:pair"


def test_a_deep_name_never_reads_as_a_prompt():
    assert CITED.rewrite("kit:draw/references/a.md") == "kit:draw/references/a.md"


def test_preload_resolves_no_prompt():
    assert CITED.preload(["kit:draw", "draw", "pad:only", "kit:both"]) == {
        "kit:both": "skill://lib/kit/both/SKILL.md"
    }
