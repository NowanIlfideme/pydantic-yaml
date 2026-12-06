"""Tests for basic functionality."""

from pathlib import Path
from typing import Any

import pydantic
import pytest
from pydantic import BaseModel

from pydantic_yaml import parse_yaml_file_as, parse_yaml_raw_as, to_yaml_file, to_yaml_str
from pydantic_yaml.examples.base_models import (
    A,
    B,
    CustomRootListObj,
    CustomRootListStr,
    Empty,
    HasEnums,
    SecretTstModel,
    SecretTstModelDumpable,
    UsesRefs,
    root,
)


@pytest.mark.parametrize(
    ["model_type", "fn"],
    [
        (Empty, "a.yaml"),
        (A, "a.yaml"),
        (A, "a-1.1.yaml"),
        (A, "a-1.2.yaml"),
        (B, "b.yaml"),
        (UsesRefs, "uses_refs.yaml"),
        (HasEnums, "has_enums.yaml"),
        (CustomRootListStr, "root_list_str.yaml"),
        (CustomRootListObj, "root_list_obj.yaml"),
    ],
)
def test_load_rt_simple_files(model_type: type[BaseModel], fn: str):
    """Test simple file loading and roundtripping."""
    # Load file
    file = root / fn
    obj = parse_yaml_file_as(model_type, file)
    # Roundtrip
    raw = to_yaml_str(obj)
    obj_rt = parse_yaml_raw_as(model_type, raw)
    # Check equality
    assert obj_rt == obj


@pytest.mark.parametrize("model", [A(a="aaa")])
def test_write_simple_model(model: BaseModel):
    """Test output of simple models."""
    to_yaml_str(model)  # TODO: Check output vs expected?


@pytest.mark.xfail(pydantic.VERSION >= "2", reason="Pydantic v2 is stricter for Bytes types.")
def test_secret_no_rt():
    """Test secret models properly failing to roundtrip."""
    sm = SecretTstModel(ss="123", sb=b"321")
    assert sm.ss.get_secret_value() == "123"
    assert sm.sb.get_secret_value() == b"321"

    raw = to_yaml_str(sm)
    mdl = parse_yaml_raw_as(SecretTstModel, raw)
    assert mdl.ss.get_secret_value() != "123"
    assert mdl.sb.get_secret_value() != b"321"


@pytest.mark.xfail(pydantic.VERSION >= "2", reason="Pydantic v2 is stricter for Bytes types.")
def test_secret_yes_rt():
    """Test 'fixed' secret models properly roundtripping."""
    sm = SecretTstModelDumpable(ss="123", sb=b"321")
    assert sm.ss.get_secret_value() == "123"
    assert sm.sb.get_secret_value() == b"321"

    raw = to_yaml_str(sm)
    mdl = parse_yaml_raw_as(SecretTstModelDumpable, raw)
    assert mdl.ss.get_secret_value() == "123"
    assert mdl.sb.get_secret_value() == b"321"


def test_write_open_file(tmpdir):
    """Test writing to a pre-opened file."""
    with (Path(tmpdir) / "test_write_open_file.yaml").open(mode="w") as f:
        to_yaml_file(f, A(a="a"))


@pytest.fixture
def cp1252_default_encoding(monkeypatch: pytest.MonkeyPatch):
    """Make ``Path.open`` behave as on Windows when no encoding is passed (cp1252 locale)."""
    orig_open = Path.open

    def _open(self: Path, mode: str = "r", *args: Any, **kwargs: Any):
        if "b" not in mode and not args and kwargs.get("encoding") is None:
            kwargs["encoding"] = "cp1252"
        return orig_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _open)


def test_file_helpers_use_utf8(tmp_path: Path, cp1252_default_encoding: None):
    """Files are written and read as UTF-8 regardless of the locale's default encoding."""
    text = "Zażółć gęślą jaźń ✓ 日本語"
    path = tmp_path / "unicode.yaml"
    to_yaml_file(path, A(a=text))
    assert path.read_bytes() == f"a: {text}\n".encode()

    path.write_bytes(f"a: {text}\n".encode())
    assert parse_yaml_file_as(A, path).a == text
