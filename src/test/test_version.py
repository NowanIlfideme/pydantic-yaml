"""Tests for version detection.

See Also
--------
[Issue #349](https://github.com/NowanIlfideme/pydantic-yaml/issues/349)
"""

import json
import os
from pathlib import Path

import pytest

from pydantic_yaml.version import _editable_root_from_direct_url


def _direct_url(root: Path, *, editable: bool = True) -> str:
    return json.dumps({"url": root.as_uri(), "dir_info": {"editable": editable}})


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """Create a fake source checkout containing the module."""
    root = tmp_path / "pydantic-yaml"
    (root / "src" / "pydantic_yaml").mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nname = "pydantic_yaml"\n')
    (root / "src" / "pydantic_yaml" / "version.py").touch()
    return root


def test_editable_checkout_detected(checkout: Path):
    """An editable install serving this module from its checkout uses that checkout."""
    module = checkout / "src" / "pydantic_yaml" / "version.py"
    assert _editable_root_from_direct_url(_direct_url(checkout), module) == checkout.resolve()


def test_regular_install_in_user_project(tmp_path: Path):
    """A wheel install in a project-local venv must not pick up the user's pyproject.toml."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "userapp"\nversion = "9.9.9"\n')
    module = tmp_path / ".venv" / "lib" / "site-packages" / "pydantic_yaml" / "version.py"
    module.parent.mkdir(parents=True)
    module.touch()
    assert _editable_root_from_direct_url(None, module) is None


def test_not_editable(checkout: Path):
    """A non-editable install from a local directory has frozen metadata; don't ask git."""
    module = checkout / "src" / "pydantic_yaml" / "version.py"
    assert _editable_root_from_direct_url(_direct_url(checkout, editable=False), module) is None


def test_editable_but_module_elsewhere(checkout: Path, tmp_path: Path):
    """Stale editable metadata pointing at a different checkout than the running code."""
    other = tmp_path / "elsewhere" / "pydantic_yaml" / "version.py"
    other.parent.mkdir(parents=True)
    other.touch()
    assert _editable_root_from_direct_url(_direct_url(checkout), other) is None


def test_editable_root_without_pyproject(checkout: Path):
    """The editable source must still be a project."""
    (checkout / "pyproject.toml").unlink()
    module = checkout / "src" / "pydantic_yaml" / "version.py"
    assert _editable_root_from_direct_url(_direct_url(checkout), module) is None


@pytest.mark.parametrize(
    "raw",
    ["", "not json", "[]", '{"url": "https://example.com/x.whl", "dir_info": {"editable": true}}'],
)
def test_malformed_or_remote(raw: str, checkout: Path):
    """Garbage or non-file URLs are ignored."""
    module = checkout / "src" / "pydantic_yaml" / "version.py"
    assert _editable_root_from_direct_url(raw, module) is None


def test_import_does_not_change_cwd(tmp_path: Path):
    """Computing the version must not chdir (process-global state)."""
    import importlib

    import pydantic_yaml.version as v

    before = os.getcwd()
    os.chdir(tmp_path)
    try:
        importlib.reload(v)
        assert os.getcwd() == str(tmp_path)
    finally:
        os.chdir(before)
