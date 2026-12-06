"""Gets the version, either installed or dynamically.

Adapted from:
https://github.com/maresb/hatch-vcs-footgun-example/blob/main/hatch_vcs_footgun_example/version.py

For a regular install, the version comes from the installed package metadata.

For an editable install of this repository, the metadata is frozen at install time,
so the version is instead computed from git (via hatch-vcs) to reflect the current
checkout, including dirty or post-tag states. This is only done when the package
metadata says it is an editable install whose source directory contains this module;
otherwise an unrelated `pyproject.toml` (e.g. a user's own project) could be picked up.
"""

import json
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

__all__ = ["__version__"]

_DIST_NAME = "pydantic_yaml"


def _editable_root_from_direct_url(direct_url_json: str | None, module_file: Path) -> Path | None:
    """Return the project root, if `direct_url.json` describes an editable install serving `module_file`.

    Parameters
    ----------
    direct_url_json : str or None
        Contents of the distribution's `direct_url.json` (PEP 610), if any.
    module_file : Path
        Path to the module being imported, used to check that the editable source
        is actually where this code is running from.
    """
    if not direct_url_json:
        return None
    try:
        info = json.loads(direct_url_json)
    except ValueError:
        return None
    if not isinstance(info, dict):
        return None
    dir_info = info.get("dir_info")
    if not (isinstance(dir_info, dict) and dir_info.get("editable") is True):
        return None
    url = info.get("url")
    if not isinstance(url, str):
        return None
    parsed = urlparse(url)
    if parsed.scheme != "file":
        return None
    root = Path(url2pathname(unquote(parsed.path))).resolve()
    if not (root / "pyproject.toml").is_file():
        return None
    if not module_file.resolve().is_relative_to(root):
        return None
    return root


def _get_editable_root() -> Path | None:
    """Return the project root if this package is an editable install of its source checkout."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        dist = distribution(_DIST_NAME)
    except PackageNotFoundError:
        return None
    return _editable_root_from_direct_url(dist.read_text("direct_url.json"), Path(__file__))


def _get_hatch_version(root: Path) -> str:
    """Compute the up-to-date version number of the project at `root` via hatch(-vcs).

    For more details, see <https://github.com/maresb/hatch-vcs-footgun-example/>.
    """
    from hatchling.metadata.core import ProjectMetadata
    from hatchling.plugin.manager import PluginManager

    metadata = ProjectMetadata(root=str(root), plugin_manager=PluginManager())
    # Version can be static in pyproject.toml or computed dynamically:
    return metadata.core.version or metadata.hatch.version.cached


def _get_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    root = _get_editable_root()
    if root is not None:
        try:
            return _get_hatch_version(root)
        except Exception:
            # hatchling/hatch-vcs missing or git unavailable: fall back to install-time metadata.
            pass
    try:
        return version(_DIST_NAME)
    except PackageNotFoundError:
        return "0.0.0"


__version__ = _get_version()
