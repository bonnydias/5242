"""Configuration loading: config.example.yaml supplies defaults, config.yaml overrides them."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "config.example.yaml"
DEFAULT_CONFIG = ROOT / "config.yaml"


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader (KEY=VALUE lines). Existing environment variables win."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    load_dotenv()
    defaults = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    user = {}
    if cfg_path.exists():
        user = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    cfg = _deep_merge(defaults, user)
    cfg["_path"] = str(cfg_path)
    # Resolve storage paths relative to the project root.
    for key in ("db_path", "debug_dir", "report_path", "hero_image", "history_dir"):
        if not cfg["storage"].get(key):
            continue
        p = Path(cfg["storage"][key])
        cfg["storage"][key] = str(p if p.is_absolute() else ROOT / p)
    return cfg


def save_user_config(cfg_updates: dict, path: str | Path | None = None) -> Path:
    """Merge `cfg_updates` into config.yaml (creating it if needed) and write it back."""
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    current = {}
    if cfg_path.exists():
        current = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    merged = _deep_merge(current, cfg_updates)
    cfg_path.write_text(yaml.safe_dump(merged, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return cfg_path


def env(name: str | None) -> str:
    return os.environ.get(name or "", "").strip()
