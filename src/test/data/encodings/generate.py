"""Regenerate the encoding test fixtures in this directory (see issue #351).

Run from the repository root:

    uv run python src/test/data/encodings/generate.py

The fixtures are committed so tests run against fixed bytes; this script only
documents exactly how each file was produced.
"""

import codecs
from pathlib import Path

HERE = Path(__file__).parent

# Spec-valid YAML 1.2 encodings: UTF-8, UTF-16 and UTF-32, with or without a BOM.
# The text covers Latin with diacritics, Cyrillic, CJK, an astral-plane emoji
# (a surrogate pair in UTF-16), a combining character, and right-to-left text,
# in both keys and values.
UNICODE_DOC = """\
# Encoding test fixture: see generate.py
name: Zoë Ångström
greeting: Привет, мир
cjk: 日本語テキスト
emoji: 🐍✓
combining: "é"
rtl: שלום
tags:
- café
- naïve
mapping:
  ключ: значение
"""

# Content that only fits in legacy single-byte encodings (cp1252 adds € and curly quotes).
LEGACY_DOC = """\
name: Zoë Ångström
note: “50 €”
"""

BOM = {
    "utf-8": codecs.BOM_UTF8,
    "utf-16-le": codecs.BOM_UTF16_LE,
    "utf-16-be": codecs.BOM_UTF16_BE,
    "utf-32-le": codecs.BOM_UTF32_LE,
    "utf-32-be": codecs.BOM_UTF32_BE,
}


def build() -> dict[str, bytes]:
    """Return the fixture files' names and exact contents."""
    files: dict[str, bytes] = {}
    for enc, bom in BOM.items():
        files[f"{enc}.yaml"] = UNICODE_DOC.encode(enc)
        files[f"{enc}-bom.yaml"] = bom + UNICODE_DOC.encode(enc)
    files["utf-8-crlf.yaml"] = UNICODE_DOC.replace("\n", "\r\n").encode("utf-8")
    files["utf-8-bom-crlf.yaml"] = BOM["utf-8"] + files["utf-8-crlf.yaml"]
    # Not valid YAML 1.2 streams: these should fail loudly rather than load as mojibake.
    files["latin-1.yaml"] = LEGACY_DOC.replace("“50 €”", "50 EUR").encode("latin-1")
    files["cp1252.yaml"] = LEGACY_DOC.encode("cp1252")
    files["invalid-utf-8.yaml"] = UNICODE_DOC.encode("utf-8").replace("Zoë".encode(), b"Zo\xc3")
    return files


def main() -> None:
    """Write all fixture files."""
    for name, data in build().items():
        (HERE / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes")


if __name__ == "__main__":
    main()
