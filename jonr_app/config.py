"""Configuration and session storage helpers.

Never logs or exposes raw tokens or session secrets.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
BASE_DIR = PACKAGE_DIR.parent
FROZEN = bool(getattr(sys, "frozen", False))
# User data (config.json, session) lives next to the exe when frozen.
USER_DIR = Path(sys.executable).resolve().parent if FROZEN else BASE_DIR
# Bundled resources (web/) live in _MEIPASS (_internal) when frozen.
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
WEB_DIR = RESOURCE_DIR / "web"

_LOCK = threading.RLock()
_CONFIG_CACHE: dict[str, Any] = {"path": None, "mtime": None, "data": {}}


def data_dir() -> Path:
    """Return directory for config.json and .xc_session.json."""
    override = os.environ.get("JONR_DATA_DIR", "").strip()
    return Path(override) if override else USER_DIR


def config_path() -> Path:
    return data_dir() / "config.json"


def session_path() -> Path:
    return data_dir() / ".xc_session.json"


def load_config() -> dict[str, Any]:
    path = config_path()
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return {}
    with _LOCK:
        if _CONFIG_CACHE["path"] == str(path) and _CONFIG_CACHE["mtime"] == mtime:
            return dict(_CONFIG_CACHE["data"])
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        _CONFIG_CACHE.update(path=str(path), mtime=mtime, data=data)
        return dict(data)


def save_config(cfg: dict[str, Any]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            _CONFIG_CACHE.update(
                path=str(path),
                mtime=path.stat().st_mtime_ns,
                data=dict(cfg),
            )
        except OSError:
            _CONFIG_CACHE["mtime"] = None


SESSION_KEYS = ("_serviceToken", "_ssecurity", "userId", "_device_id", "_agent")


def load_session() -> dict[str, str] | None:
    path = session_path()
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cleaned = {k: str(raw[k]) for k in SESSION_KEYS if k in raw and raw[k]}
            return cleaned if cleaned.get("_serviceToken") and cleaned.get("userId") else None
    except Exception:
        pass
    return None


def save_session(data: dict[str, Any]) -> None:
    path = session_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = {k: str(data[k]) for k in SESSION_KEYS if k in data and data[k] is not None}
    path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
