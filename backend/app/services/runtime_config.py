"""Runtime-editable global defaults (env values overlaid with ``system_config`` rows)."""
from __future__ import annotations

import threading
from typing import Any, Optional

from sqlalchemy.orm import Session, sessionmaker

from app.config import RuntimeDefaults, Settings
from app.database.connection import session_scope
from app.database.repositories import ConfigRepository
from app.schemas.detection_settings import CameraSettings, EffectiveSettings, resolve_settings
from app.utils.logger import get_logger

log = get_logger(__name__)


class RuntimeConfigService:
    def __init__(self, settings: Settings, session_factory: sessionmaker[Session]):
        self._settings = settings
        self._sf = session_factory
        self._lock = threading.RLock()
        self._current = RuntimeDefaults.from_settings(settings)

    def load(self) -> None:
        base = RuntimeDefaults.from_settings(self._settings).model_dump()
        try:
            with session_scope(self._sf) as db:
                stored = ConfigRepository(db).all()
        except Exception:
            log.exception("could not load system_config; using environment defaults")
            stored = {}
        base.update({k: v for k, v in stored.items() if k in RuntimeDefaults.model_fields})
        try:
            with self._lock:
                self._current = RuntimeDefaults(**base)
        except Exception:
            log.exception("stored configuration invalid; using environment defaults")

    def get(self) -> RuntimeDefaults:
        with self._lock:
            return self._current

    def update(self, changes: dict[str, Any]) -> RuntimeDefaults:
        """Validate and persist ``changes``; raises ``pydantic.ValidationError`` on bad values."""
        with self._lock:
            merged = {**self._current.model_dump(), **changes}
            new = RuntimeDefaults(**merged)  # validation
            with session_scope(self._sf) as db:
                ConfigRepository(db).set_many({k: getattr(new, k) for k in changes})
            self._current = new
            return new

    def resolve(self, overrides: Optional[CameraSettings]) -> EffectiveSettings:
        return resolve_settings(self.get(), overrides)
