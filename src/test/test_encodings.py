"""Encoding behavior of the read/write helpers (see issue #351).

Fixtures live in `data/encodings/` and are produced by `data/encodings/generate.py`.

Desired behavior, per YAML 1.2 (sections 5.2 and 5.1): a stream is UTF-8, UTF-16 or UTF-32,
detected from the BOM or the null-byte pattern of the first character, and UTF-8 by default.
Anything else should fail loudly rather than load as mojibake. Output is UTF-8,
regardless of the platform's locale.
"""

import subprocess
import sys
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from pydantic import BaseModel

from pydantic_yaml import parse_yaml_file_as, parse_yaml_raw_as, to_yaml_file, to_yaml_str

DATA = Path(__file__).parent / "data" / "encodings"


class Doc(BaseModel):
    """Model matching the Unicode fixtures."""

    name: str
    greeting: str
    cjk: str
    emoji: str
    combining: str
    rtl: str
    tags: list[str]
    mapping: dict[str, str]


class Legacy(BaseModel):
    """Model matching the legacy-encoding fixtures."""

    name: str
    note: str = ""


EXPECTED = Doc(
    name="Zoë Ångström",
    greeting="Привет, мир",
    cjk="日本語テキスト",
    emoji="🐍✓",
    combining="é",
    rtl="שלום",
    tags=["café", "naïve"],
    mapping={"ключ": "значение"},
)

# fixture file -> Python codec that decodes it correctly (used for the "user opened it
# in text mode correctly" case).
VALID = {
    "utf-8.yaml": "utf-8",
    "utf-8-bom.yaml": "utf-8-sig",
    "utf-8-crlf.yaml": "utf-8",
    "utf-8-bom-crlf.yaml": "utf-8-sig",
    "utf-16-le.yaml": "utf-16-le",
    "utf-16-le-bom.yaml": "utf-16",
    "utf-16-be.yaml": "utf-16-be",
    "utf-16-be-bom.yaml": "utf-16",
    "utf-32-le.yaml": "utf-32-le",
    "utf-32-le-bom.yaml": "utf-32",
    "utf-32-be.yaml": "utf-32-be",
    "utf-32-be-bom.yaml": "utf-32",
}
INVALID = ["latin-1.yaml", "cp1252.yaml", "invalid-utf-8.yaml"]


def test_fixtures_unchanged():
    """The committed fixtures are byte-identical to what `generate.py` produces.

    Guards against editors, hooks or git line-ending settings rewriting them.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("_gen_encodings", DATA / "generate.py")
    assert spec is not None and spec.loader is not None
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    expected = gen.build()
    assert sorted(expected) == sorted(p.name for p in DATA.glob("*.yaml"))
    assert set(VALID) | set(INVALID) == set(expected)
    for name, data in expected.items():
        assert (DATA / name).read_bytes() == data, name


# --- Reading spec-valid encodings --------------------------------------------------------


@pytest.mark.parametrize("fname", VALID)
def test_read_path(fname: str):
    """Read from a `Path`: the library opens the file."""
    assert parse_yaml_file_as(Doc, DATA / fname) == EXPECTED


@pytest.mark.parametrize("fname", VALID)
def test_read_str_path(fname: str):
    """Read from a `str` path: the library opens the file."""
    assert parse_yaml_file_as(Doc, str(DATA / fname)) == EXPECTED


@pytest.mark.parametrize("fname", VALID)
def test_read_bytes(fname: str):
    """Read from raw `bytes`."""
    assert parse_yaml_raw_as(Doc, (DATA / fname).read_bytes()) == EXPECTED


@pytest.mark.parametrize("fname", VALID)
def test_read_binary_stream(fname: str):
    """Read from a stream the user opened in binary mode."""
    with (DATA / fname).open("rb") as f:
        assert parse_yaml_file_as(Doc, f) == EXPECTED


@pytest.mark.parametrize(["fname", "codec"], VALID.items())
def test_read_text_stream(fname: str, codec: str):
    """Read from a stream the user opened in text mode with the right codec."""
    with (DATA / fname).open(encoding=codec) as f:
        assert parse_yaml_file_as(Doc, f) == EXPECTED


@pytest.mark.parametrize(["fname", "codec"], VALID.items())
def test_read_decoded_str(fname: str, codec: str):
    """Read from a `str` the user decoded themselves."""
    assert parse_yaml_raw_as(Doc, (DATA / fname).read_text(encoding=codec)) == EXPECTED


@pytest.mark.parametrize("fname", ["utf-8-bom.yaml", "utf-8-bom-crlf.yaml"])
def test_read_text_stream_bom_as_plain_utf8(fname: str):
    """Common user pattern: `open(path, encoding="utf-8")` on a file with a BOM.

    Python's plain "utf-8" codec keeps the BOM as U+FEFF at the start of the text;
    YAML 1.2 allows a BOM there, so this should still load.
    """
    with (DATA / fname).open(encoding="utf-8") as f:
        assert parse_yaml_file_as(Doc, f) == EXPECTED


@pytest.mark.parametrize("fname", ["utf-8-bom.yaml", "utf-8-bom-crlf.yaml"])
def test_read_decoded_str_with_bom(fname: str):
    """A `str` that still starts with U+FEFF (decoded with plain "utf-8")."""
    assert parse_yaml_raw_as(Doc, (DATA / fname).read_text(encoding="utf-8")) == EXPECTED


# --- Reading invalid encodings: should fail, not produce mojibake -------------------------


@pytest.mark.parametrize("fname", INVALID)
def test_read_invalid_path_fails(fname: str):
    """Non-Unicode or corrupt files are rejected when read from a path."""
    with pytest.raises(Exception):  # noqa: B017 - documenting *that* it fails, for now
        parse_yaml_file_as(Legacy, DATA / fname)


@pytest.mark.parametrize("fname", INVALID)
def test_read_invalid_bytes_fails(fname: str):
    """Non-Unicode or corrupt files are rejected when read as bytes."""
    with pytest.raises(Exception):  # noqa: B017
        parse_yaml_raw_as(Legacy, (DATA / fname).read_bytes())


# --- Writing ------------------------------------------------------------------------------


@pytest.mark.parametrize("as_str", [False, True])
def test_write_path_is_utf8(tmp_path: Path, as_str: bool):
    """Files written by path are UTF-8 without a BOM, and round-trip."""
    target = tmp_path / "out.yaml"
    to_yaml_file(str(target) if as_str else target, EXPECTED)
    raw = target.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8") == to_yaml_str(EXPECTED)
    assert parse_yaml_file_as(Doc, target) == EXPECTED


def test_write_binary_stream_is_utf8():
    """Writing to a binary stream produces UTF-8 bytes."""
    buf = BytesIO()
    to_yaml_file(buf, EXPECTED)
    assert buf.getvalue().decode("utf-8") == to_yaml_str(EXPECTED)


def test_write_text_stream():
    """Writing to a text stream writes the same text as `to_yaml_str`."""
    buf = StringIO()
    to_yaml_file(buf, EXPECTED)
    assert buf.getvalue() == to_yaml_str(EXPECTED)


def test_write_keeps_characters_literal():
    r"""Non-ASCII text is written as-is, not as `\u` escapes."""
    out = to_yaml_str(EXPECTED)
    for value in ["Zoë Ångström", "Привет, мир", "日本語テキスト", "🐍✓", "שלום", "ключ"]:
        assert value in out, value


# --- Locale independence ------------------------------------------------------------------

_LOCALE_SCRIPT = """
import sys
from pathlib import Path
from pydantic import BaseModel
from pydantic_yaml import parse_yaml_file_as, to_yaml_file

class M(BaseModel):
    s: str

src, out = Path(sys.argv[1]), Path(sys.argv[2])
to_yaml_file(out, M(s="Zoë"))
to_yaml_file(str(out), M(s="Zoë"))
assert parse_yaml_file_as(M, out).s == "Zoë"
assert parse_yaml_file_as(M, str(out)).s == "Zoë"
parse_yaml_file_as(M, src)
"""


def test_no_locale_dependent_open(tmp_path: Path):
    """The file helpers never fall back to the locale encoding (PEP 597).

    Turns `EncodingWarning` (emitted when `open()` has no `encoding=` in text mode)
    into an error in a subprocess, since the warning can only be enabled at startup.
    """
    src = tmp_path / "in.yaml"
    src.write_bytes("s: Zoë\n".encode())
    proc = subprocess.run(
        [
            sys.executable,
            "-X",
            "warn_default_encoding",
            "-W",
            "error::EncodingWarning",
            "-c",
            _LOCALE_SCRIPT,
            str(src),
            str(tmp_path / "out.yaml"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
