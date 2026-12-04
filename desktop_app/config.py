"""Persistent configuration management for HutaoDot Desktop App."""

from __future__ import annotations

import json
import os
import winreg
from dataclasses import asdict, dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
DEFAULT_IMAGES_DIR = PROJECT_ROOT / "HutaoImages"
CONFIG_PATH = APP_DIR / "config.local.json"
METADATA_PATH = APP_DIR / ".metadata.json"
SYNC_REPO_DIR = APP_DIR / ".gallery_sync"

STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_REG_NAME = "HutaoDot"


@dataclass
class AppConfig:
    images_dir: str = str(DEFAULT_IMAGES_DIR)
    github_repo: str = "quanganh296/Hutao"
    remote_url: str = "https://github.com/quanganh296/Hutao.git"
    gallery_branch: str = "gallery-data"
    web_url: str = "https://quanganh296.github.io/Hutao/"
    github_token: str = ""
    auto_sync: bool = True
    sync_deletions: bool = True
    instant_right_click: bool = False
    dot_size: int = 24
    dot_opacity: float = 0.96
    dot_x: int = -1
    dot_y: int = -1
    start_with_windows: bool = False

    def ensure_dirs(self) -> Path:
        folder = Path(self.images_dir)
        folder.mkdir(parents=True, exist_ok=True)
        return folder


def load_config() -> AppConfig:
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            valid = {k: v for k, v in raw.items() if k in AppConfig.__dataclass_fields__}
            cfg = AppConfig(**valid)
            cfg.ensure_dirs()
            return cfg
        except Exception:
            pass
    cfg = AppConfig()
    cfg.ensure_dirs()
    return cfg


def save_config(cfg: AppConfig) -> None:
    cfg.ensure_dirs()
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def set_windows_startup(enabled: bool) -> bool:
    """Register or unregister HutaoDot in current user Windows startup."""
    vbs_launcher = PROJECT_ROOT / "HutaoDot.vbs"
    command = f'wscript.exe "{vbs_launcher}"'
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, STARTUP_REG_NAME, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_REG_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def get_windows_startup() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ
        ) as key:
            winreg.QueryValueEx(key, STARTUP_REG_NAME)
            return True
    except OSError:
        return False


def load_metadata_store() -> dict:
    if METADATA_PATH.exists():
        try:
            data = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_metadata_store(store: dict) -> None:
    tmp = METADATA_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, METADATA_PATH)
