"""Configuration loading and project paths.

Settings come from ``configs/settings.yaml`` in the project root. A second YAML file
(``--config`` on the CLI or the ``NADI_CONFIG`` environment variable) can override
any key; nested mappings are merged key by key.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_NAME = "configs/settings.yaml"


def find_project_root(start: Path | None = None) -> Path:
    """Return the project root.

    Order: ``NADI_HOME``; the first parent of ``start`` (or the cwd) that holds
    ``configs/settings.yaml``; the repository this file was installed from; else the cwd.
    """
    env = os.environ.get("NADI_HOME")
    if env:
        return Path(env).expanduser().resolve()
    here = (start or Path.cwd()).resolve()
    for candidate in [here, *here.parents]:
        if (candidate / DEFAULT_CONFIG_NAME).exists():
            return candidate
    package_repo = Path(__file__).resolve().parents[2]
    if (package_repo / DEFAULT_CONFIG_NAME).exists():
        return package_repo
    return here


def deep_merge(base: dict, override: dict) -> dict:
    """Merge ``override`` into a copy of ``base`` (nested dicts merged, other values replaced)."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


@dataclass
class Settings:
    """Loaded settings plus resolved paths."""

    root: Path
    data: dict[str, Any]

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def path(self, key: str) -> Path:
        """Absolute path for a key in the ``paths`` section."""
        p = Path(self.data["paths"][key])
        return p if p.is_absolute() else self.root / p

    @property
    def raw_dir(self) -> Path:
        return self.path("raw_dir")

    @property
    def processed_dir(self) -> Path:
        return self.path("processed_dir")

    @property
    def outputs_dir(self) -> Path:
        return self.path("outputs_dir")

    @property
    def reports_dir(self) -> Path:
        return self.path("reports_dir")

    @property
    def dist_dir(self) -> Path:
        return self.path("dist_dir")

    @property
    def data_url(self) -> str:
        return os.environ.get("NADI_DATA_URL") or self.data.get("publish", {}).get("data_url") or ""

    def ensure_dirs(self) -> None:
        for key in ("raw_dir", "processed_dir", "outputs_dir", "reports_dir"):
            self.path(key).mkdir(parents=True, exist_ok=True)


def load_settings(config: str | Path | None = None, root: str | Path | None = None,
                  overrides: dict | None = None) -> Settings:
    """Load ``configs/settings.yaml`` from the project root, then apply overrides."""
    root_path = Path(root).resolve() if root else find_project_root()
    base_file = root_path / DEFAULT_CONFIG_NAME
    if base_file.exists():
        data = yaml.safe_load(base_file.read_text(encoding="utf-8")) or {}
    else:  # installed without the repo: fall back to the copy shipped next to the package
        data = yaml.safe_load(_packaged_default().read_text(encoding="utf-8")) or {}
    extra = config or os.environ.get("NADI_CONFIG")
    if extra:
        extra_path = Path(extra)
        if not extra_path.is_absolute():
            extra_path = root_path / extra_path
        data = deep_merge(data, yaml.safe_load(extra_path.read_text(encoding="utf-8")) or {})
    if overrides:
        data = deep_merge(data, overrides)
    return Settings(root=root_path, data=data)


def _packaged_default() -> Path:
    repo_copy = Path(__file__).resolve().parents[2] / DEFAULT_CONFIG_NAME
    if repo_copy.exists():
        return repo_copy
    raise FileNotFoundError(
        "configs/settings.yaml not found. Run from the repository folder or set NADI_HOME."
    )
