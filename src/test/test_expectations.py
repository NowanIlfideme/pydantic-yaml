"""What a consumer of pydantic-yaml should be able to expect (see issue #358).

Each test states one expectation in its docstring. Where the current implementation
falls short, the test is marked `xfail(strict=True)` with the tracking issue, so:

- the current behavior is pinned down (a strict xfail fails if it starts passing), and
- fixing one is a matter of removing its marker.

Most gaps come from dumping via JSON (`model_dump_json` -> `json.loads` -> YAML) and from
ruamel.yaml's defaults; they're expected to be closed with a custom YAML engine.
"""

import datetime as dt
import enum
import math
import uuid
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError
from ruamel.yaml import YAML

from pydantic_yaml import parse_yaml_raw_as, to_yaml_str

EXPECT_ISSUE = "#358"


def gap(reason: str, issue: str = EXPECT_ISSUE) -> pytest.MarkDecorator:
    """Mark a known gap between expected and current behavior."""
    return pytest.mark.xfail(strict=True, reason=f"{reason} ({issue})")


def raw_yaml(text: str) -> Any:
    """Load YAML as plain Python data, to inspect what was actually written."""
    return YAML(typ="safe", pure=True).load(text)


def roundtrip(model: BaseModel) -> Any:
    """Dump a model to YAML and parse it back as the same type."""
    return parse_yaml_raw_as(type(model), to_yaml_str(model))


# --- Round-tripping -----------------------------------------------------------------------


class Color(str, enum.Enum):
    """A string enum."""

    red = "red"


class Level(enum.IntEnum):
    """An int enum."""

    high = 3


class Sub(BaseModel):
    """A nested model."""

    x: int = 1


class Types(BaseModel):
    """A model covering common field types."""

    i: int = 2**70
    f: float = 0.1
    b: bool = False
    n: int | None = None
    s: str = "plain"
    d: Decimal = Decimal("1.10")
    t: dt.datetime = dt.datetime(2026, 1, 1, 12, tzinfo=dt.timezone.utc)
    day: dt.date = dt.date(2026, 1, 1)
    u: uuid.UUID = uuid.UUID(int=1)
    e: Color = Color.red
    lv: Level = Level.high
    st: set[int] = {3, 1, 2}
    tu: tuple[int, str] = (1, "a")
    li: list[Sub] = [Sub(), Sub(x=2)]
    di: dict[str, Sub] = {"k": Sub()}
    empty_list: list[int] = []
    empty_dict: dict[str, int] = {}
    union: int | str = "1"


class StrictTypes(Types):
    """The same fields, in strict mode."""

    model_config = ConfigDict(strict=True)


class AmbiguousStrings(BaseModel):
    """Strings that look like other YAML scalars."""

    values: list[str] = [
        "true", "false", "yes", "no", "on", "off", "y", "n", "null", "~", "",
        "1", "007", "1e3", "0x1F", "0o17", ".inf", ".nan", "12:30", "2026-01-01",
        "# not a comment", "- not a list", "key: value", "  padded  ",
    ]  # fmt: skip


class Unicode(BaseModel):
    """Non-ASCII text in keys and values."""

    s: str = "Zoë 日本語 🐍 שלום"
    m: dict[str, str] = {"ключ": "значение"}


class Multiline(BaseModel):
    """Strings with newlines."""

    s: str = "line one\nline two\n"
    no_trailing: str = "a\nb"


@pytest.mark.parametrize(
    "model",
    [
        Types(),
        AmbiguousStrings(),
        Unicode(),
        Multiline(),
        RootModel[int](5),
        RootModel[list[int]]([1, 2]),
        RootModel[dict[str, int]]({"a": 1}),
    ],
    ids=lambda m: type(m).__name__,
)
def test_roundtrip(model: BaseModel):
    """Dumping and loading a model gives back an equal model."""
    assert roundtrip(model) == model


@gap(
    "strict models validate YAML data in Python mode, which rejects str for Decimal, datetime, UUID, ..."
)
def test_roundtrip_strict():
    """A strict model round-trips, like it does through JSON (YAML is text, like JSON)."""
    assert StrictTypes.model_validate_json(StrictTypes().model_dump_json()) == StrictTypes()  # baseline
    assert roundtrip(StrictTypes()) == StrictTypes()


class Floats(BaseModel):
    """Non-finite floats."""

    nan: float = math.nan
    inf: float = math.inf
    ninf: float = -math.inf


@gap("JSON has no nan/inf, so they're dumped as null")
def test_roundtrip_nonfinite_floats():
    """`nan` and `inf` survive a round trip (YAML has `.nan` and `.inf`)."""
    out = roundtrip(Floats())
    assert math.isnan(out.nan) and out.inf == math.inf and out.ninf == -math.inf


class IntKeys(BaseModel):
    """Non-string dict keys."""

    model_config = ConfigDict(strict=True)

    i: dict[int, str] = {1: "a"}


@gap("JSON object keys are always strings, so int keys are dumped as '1'")
def test_roundtrip_strict_int_keys():
    """A strict model with `dict[int, ...]` round-trips."""
    assert roundtrip(IntKeys()) == IntKeys()


# --- Output: the YAML should look like the data -------------------------------------------


class Order(BaseModel):
    """Fields declared out of alphabetical order."""

    zebra: int = 1
    apple: int = 2
    mapping: dict[str, int] = {"z": 1, "a": 2}


@gap("ruamel.yaml's safe dumper sorts mapping keys", issue="#217")
def test_field_order_preserved():
    """Fields are written in declaration order."""
    assert list(raw_yaml(to_yaml_str(Order()))) == ["zebra", "apple", "mapping"]


@gap("ruamel.yaml's safe dumper sorts mapping keys", issue="#217")
def test_dict_order_preserved():
    """Dict entries are written in insertion order (dict order is data, not formatting)."""
    out = raw_yaml(to_yaml_str(Order()))
    assert list(out["mapping"]) == ["z", "a"]


class Keys(BaseModel):
    """Keys of YAML-native scalar types."""

    i: dict[int, str] = {1: "a"}
    f: dict[float, str] = {1.5: "b"}
    b: dict[bool, str] = {True: "c"}


@gap("JSON object keys are always strings")
@pytest.mark.parametrize(["field", "key"], [("i", 1), ("f", 1.5), ("b", True)])
def test_native_scalar_keys(field: str, key: Any):
    """`int`, `float` and `bool` keys are written as YAML scalars of that type, not strings."""
    raw = raw_yaml(to_yaml_str(Keys()))
    assert list(raw[field]) == [key]
    assert type(next(iter(raw[field]))) is type(key)


@gap("JSON has no nan/inf, so they're dumped as null")
def test_nonfinite_floats_written():
    """`nan` and `inf` are written as YAML `.nan` / `.inf`, not `null`."""
    assert to_yaml_str(Floats()) == "nan: .nan\ninf: .inf\nninf: -.inf\n"


@gap("strings with newlines are dumped as quoted, escaped scalars", issue="#34")
def test_multiline_block_literal():
    """Strings with newlines are written as block literals (`|`), readable as-is."""
    out = to_yaml_str(Multiline())
    assert "s: |\n  line one\n  line two\n" in out
    assert "no_trailing: |-\n  a\n  b\n" in out


def test_unicode_literal():
    """Non-ASCII text is written literally, not as escapes."""
    out = to_yaml_str(Unicode())
    assert "Zoë 日本語 🐍 שלום" in out and "ключ: значение" in out


# Strings that YAML 1.1 readers (PyYAML, many other tools) would read as non-strings.
_YAML11_AMBIGUOUS = ["yes", "no", "on", "off", "y", "n", "12:30"]


@gap("ruamel.yaml quotes only what YAML 1.2 would misread")
@pytest.mark.parametrize("value", _YAML11_AMBIGUOUS)
def test_yaml11_ambiguous_strings_quoted(value: str):
    """Strings that YAML 1.1 would read as bools or numbers are quoted.

    That way the file reads the same in YAML 1.1 and 1.2 tools.
    """
    out = to_yaml_str(RootModel[list[str]]([value]))
    assert out.strip() in (f"- '{value}'", f'- "{value}"')


# --- Reading: be strict and safe ----------------------------------------------------------


def test_read_duplicate_keys_rejected():
    """Duplicate keys are an error (YAML requires unique keys), not last-one-wins."""
    with pytest.raises(Exception, match="duplicate key"):
        parse_yaml_raw_as(Order, "zebra: 1\nzebra: 2\n")


def test_read_multiple_documents_rejected():
    """A stream with several documents is an error for a single model."""
    with pytest.raises(Exception, match="single document"):
        parse_yaml_raw_as(Order, "zebra: 1\n---\nzebra: 2\n")


@pytest.mark.parametrize("tag", ["!Ref x", "!!python/object/apply:os.system ['true']"])
def test_read_unknown_tags_rejected(tag: str):
    """Custom and Python-specific tags are rejected, never constructed."""
    with pytest.raises(Exception, match="constructor for the tag"):
        parse_yaml_raw_as(Order, f"zebra: {tag}\n")


@pytest.mark.parametrize(["raw", "expected"], [("yes", "yes"), ("on", "on"), ("012", "012")])
def test_read_yaml12_core_schema(raw: str, expected: str):
    """Input is read as YAML 1.2: `yes`, `on` and `012` are strings/decimal, not 1.1 bools/octal."""

    class M(BaseModel):
        s: str | int

    assert str(parse_yaml_raw_as(M, f"s: {raw}\n").s).lstrip("0") == expected.lstrip("0")


def _alias_bomb(depth: int) -> str:
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    for i in range(1, depth + 1):
        lines.append(f"a{i}: &a{i} [" + ", ".join([f"*a{i - 1}"] * 10) + "]")
    return "v:\n" + "\n".join("  " + line for line in lines)


@gap("aliases are expanded without limit during validation", issue="#348")
def test_read_alias_bomb_rejected():
    """A small document that expands to millions of nodes is rejected, not validated."""
    from pydantic import JsonValue

    class J(BaseModel):
        v: JsonValue

    with pytest.raises(Exception):  # noqa: B017 - any clear error is fine
        parse_yaml_raw_as(J, _alias_bomb(6))  # 409 bytes -> 10**7 nodes


# --- Errors -------------------------------------------------------------------------------


@gap("validation runs on plain Python objects, without source positions")
def test_validation_error_has_line_number():
    """Validation errors point at the line in the YAML source."""

    class M(BaseModel):
        i: int

    with pytest.raises(ValidationError) as exc_info:
        parse_yaml_raw_as(M, "\n\ni: not-a-number\n")
    assert "line 3" in str(exc_info.value)


# --- Comments (add_comments) --------------------------------------------------------------


class CommentedAlias(BaseModel):
    """Model with an aliased, described field."""

    foo: int = Field(1, alias="bar", description="about foo")


class CommentedIntKeys(BaseModel):
    """Model with a documented model under an int key."""

    subs: dict[int, Sub] = {1: Sub()}


class CommentedList(BaseModel):
    """Model with a list, to see sequence indentation."""

    xs: list[int] = Field([1, 2], description="some numbers")


@gap("comments are looked up by field name, not alias", issue="#350")
def test_comments_follow_alias():
    """With `by_alias=True`, the field description is attached to the aliased key."""
    assert "bar: 1  # about foo" in to_yaml_str(CommentedAlias(), add_comments=True, by_alias=True)


@gap("comment placement looks up int keys that became strings", issue="#350")
def test_comments_non_str_keys():
    """`add_comments` works with non-string dict keys."""
    assert "# A nested model." in to_yaml_str(CommentedIntKeys(), add_comments=True)


@gap("the commented output is re-dumped with default formatting", issue="#350")
def test_comments_keep_formatting():
    """Formatting options apply with comments on, too."""
    plain = to_yaml_str(CommentedList(), indent=4)
    commented = to_yaml_str(CommentedList(), indent=4, add_comments=True)
    assert "    - 1" in plain
    assert "    - 1" in commented
