"""Bad behaviors that should cause errors."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, field_serializer

from pydantic_yaml import parse_yaml_file_as, parse_yaml_raw_as, to_yaml_file, to_yaml_str
from pydantic_yaml.examples.base_models import A, B, Recursive, root


def test_no_load_recursive():
    """Test properly rejecting loading a recursive model."""
    with pytest.raises(ValueError):
        parse_yaml_file_as(Recursive, root / "recursive.yaml")


@pytest.mark.parametrize("obj", ["foo", {}, set(), ..., ["some-object", 1]])
def test_no_dump(obj: Any):
    """Ensure that we don't support dumping these objects."""
    with pytest.raises((ValueError, TypeError)):
        to_yaml_str(obj)


@pytest.mark.parametrize(
    ["model_type", "raw"],
    [
        (B, None),
        (A, 3),
        (B, "aaa"),
        (A, "aaaaaaaaaaa"),
    ],
)
def test_no_load(model_type: type[BaseModel], raw: Any):
    """Ensure that we don't support loading these objects."""
    with pytest.raises((ValueError, TypeError)):
        parse_yaml_raw_as(model_type, raw)


class FailsToSerialize(BaseModel):
    """Model whose serialization always raises."""

    x: int = 1

    @field_serializer("x")
    def _fail(self, v: int) -> int:
        raise ValueError("boom")


@pytest.mark.parametrize("as_str", [False, True])
@pytest.mark.parametrize("model", [FailsToSerialize(), "not-a-model"])
def test_failed_dump_keeps_existing_file(tmp_path: Path, model: Any, as_str: bool):
    """A failed dump must not truncate an existing file (#347)."""
    target = tmp_path / "config.yaml"
    target.write_text("important: data\n")
    with pytest.raises((ValueError, TypeError)):
        to_yaml_file(str(target) if as_str else target, model)
    assert target.read_text() == "important: data\n"


def test_failed_dump_creates_no_file(tmp_path: Path):
    """A failed dump to a new path must not leave an empty file behind (#347)."""
    target = tmp_path / "new.yaml"
    with pytest.raises(ValueError):
        to_yaml_file(target, FailsToSerialize())
    assert not target.exists()
