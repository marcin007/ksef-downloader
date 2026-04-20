"""Configuration and persistent settings for KSeFDownloader."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)


KSEF_PROD_BASE_URL = "https://ksef.mf.gov.pl/api/v2"
KSEF_TEST_BASE_URL = "https://ksef-test.mf.gov.pl/api/v2"


def base_url_for(environment: str) -> str:
    env = (environment or "").strip().lower()
    if env in ("prod", "production", "productive"):
        return KSEF_PROD_BASE_URL
    return KSEF_TEST_BASE_URL


def app_data_dir() -> Path:
    """Cross-platform writable directory for the app."""
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    elif os.sys.platform == "darwin":  # type: ignore[attr-defined]
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    p = root / "KSeFDownloader"
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_download_dir() -> Path:
    p = Path.cwd() / "downloads"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class AppSettings:
    environment: str = "Test"
    company_nip: str = ""
    download_folder: str = ""
    last_date_from: str = ""
    last_date_to: str = ""
    role: str = "All"
    request_timeout: int = 60

    def __post_init__(self) -> None:
        if not self.download_folder:
            self.download_folder = str(default_download_dir())


class SettingsStore:
    """Loads/saves settings as JSON in the user-writable app data directory."""

    FILE_NAME = "settings.json"

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or app_data_dir()
        self.path = self.directory / self.FILE_NAME
        self._settings: AppSettings = AppSettings()
        self.load()

    @property
    def settings(self) -> AppSettings:
        return self._settings

    def load(self) -> AppSettings:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._settings = AppSettings(**{
                    k: v for k, v in data.items() if k in AppSettings.__dataclass_fields__
                })
                log.debug("Loaded settings from %s", self.path)
            except Exception:  # pragma: no cover - best effort
                log.exception("Failed to load settings; using defaults")
                self._settings = AppSettings()
        else:
            self._settings = AppSettings()
        return self._settings

    def save(self) -> None:
        try:
            self.path.write_text(
                json.dumps(asdict(self._settings), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            log.debug("Saved settings to %s", self.path)
        except Exception:  # pragma: no cover - best effort
            log.exception("Failed to save settings")

    def update(self, **kwargs) -> None:
        for key, value in kwargs.items():
            if key in AppSettings.__dataclass_fields__:
                setattr(self._settings, key, value)
        self.save()


@dataclass
class SessionTokens:
    """In-memory auth session tokens.

    Persisted only to the user's app data directory in a restricted file.
    """

    access_token: str = ""
    refresh_token: str = ""
    access_token_exp: int = 0  # epoch seconds, if known

    def is_authenticated(self) -> bool:
        return bool(self.access_token)


class SessionStore:
    FILE_NAME = "session.json"

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or app_data_dir()
        self.path = self.directory / self.FILE_NAME
        self.tokens = SessionTokens()
        self.load()

    def load(self) -> SessionTokens:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.tokens = SessionTokens(**{
                    k: v for k, v in data.items() if k in SessionTokens.__dataclass_fields__
                })
            except Exception:
                log.exception("Failed to load session")
                self.tokens = SessionTokens()
        else:
            self.tokens = SessionTokens()
        return self.tokens

    def save(self) -> None:
        try:
            self.path.write_text(
                json.dumps(asdict(self.tokens), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            try:
                if os.name != "nt":
                    os.chmod(self.path, 0o600)
            except Exception:
                pass
        except Exception:
            log.exception("Failed to save session")

    def clear(self) -> None:
        self.tokens = SessionTokens()
        try:
            if self.path.is_file():
                self.path.unlink()
        except Exception:
            pass
