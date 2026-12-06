"""Test the comment functionality."""

from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from pydantic_yaml import parse_yaml_file_as, to_yaml_str
from pydantic_yaml._internals.v2 import CommentsOptions
from pydantic_yaml.examples.base_models import CommentedModel, UsesRefs, commented, root

sub_ps: dict[CommentsOptions, Path] = {
    False: commented / "false",
    True: commented / "true",
    "fields-only": commented / "fields",
    "models-only": commented / "models",
}


def clean_but_keep_newlines(s: str) -> str:
    """Clean a string by removing extra spaces but keeping newlines.

    Extra newlines are "compressed" into a single newline.
    """
    lines = [line for line in s.splitlines() if line.strip() != ""]
    cleaned_lines = [" ".join(line.split()) for line in lines]
    return "\n".join(cleaned_lines)


def eq_within_spaces(got: str, expected: str) -> bool:
    """Check if two strings are equal when ignoring diffs in spaces (but not generic whitespace)."""
    g_clean = clean_but_keep_newlines(got)
    e_clean = clean_but_keep_newlines(expected)
    return g_clean == e_clean


@pytest.mark.parametrize(
    ["model_type", "fn"],
    [
        (UsesRefs, "uses_refs.yaml"),
        pytest.param(
            CommentedModel,
            "commented_model.yaml",
            marks=pytest.mark.xfail(reason="ruamel.yaml inconsistent behavior."),
        ),
    ],
)
def test_load_rt_simple_files(model_type: type[BaseModel], fn: str):
    """Test simple file loading and roundtripping."""
    # Load usual file
    in_file = root / fn
    obj = parse_yaml_file_as(model_type, in_file)
    # Compare
    for add_c, sub_p in sub_ps.items():
        got_i = to_yaml_str(obj, add_comments=add_c)
        expected_i = (commented / sub_p / fn).read_text()
        assert eq_within_spaces(got_i, expected_i), "Comments not as expected."


def test_comments_with_non_str_dict_keys():
    """Non-string dict keys become strings in the YAML output and must still get comments (#350)."""

    class Sub(BaseModel):
        """Sub doc."""

        a: int = Field(1, description="an a")

    class M(BaseModel):
        d: dict[int, Sub] = {1: Sub()}

    out = to_yaml_str(M(), add_comments=True)
    assert "a: 1  # an a" in out
    assert "# Sub doc." in out


def test_comments_use_serialization_alias():
    """With ``by_alias``, field descriptions are attached to the aliased key (#350)."""

    class A(BaseModel):
        foo: int = Field(1, alias="bar", description="desc")

    assert to_yaml_str(A(), add_comments=True, by_alias=True) == "bar: 1  # desc\n"
    assert to_yaml_str(A(), add_comments=True, by_alias=False) == "foo: 1  # desc\n"


def test_comments_alias_matching_other_field_name():
    """An alias equal to another field's name must not move the comment to the wrong key (#350)."""

    class A(BaseModel):
        x: int = Field(1, serialization_alias="y", description="about x")
        y: int = Field(2, serialization_alias="x", description="about y")

    assert to_yaml_str(A(), add_comments=True, by_alias=True) == "x: 2  # about y\ny: 1  # about x\n"
