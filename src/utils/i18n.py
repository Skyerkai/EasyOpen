from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import QObject, Signal

from utils.runtime_paths import i18n_dir


DEFAULT_LANGUAGE = "zh_CN"
FALLBACK_LANGUAGE = "zh_CN"


class I18nManager(QObject):
    language_changed = Signal(str)

    def __init__(self, config_manager=None, language: str = ""):
        super().__init__()
        self.config_manager = config_manager
        self._language = language or self._config_get("language", DEFAULT_LANGUAGE) or DEFAULT_LANGUAGE
        self._catalog_cache: Dict[str, Dict[str, str]] = {}

    @property
    def language(self) -> str:
        return self._language

    def available_languages(self) -> List[Dict[str, str]]:
        rows: List[Dict[str, str]] = []
        root = i18n_dir()
        for path in sorted(root.glob("*.json")) if root.exists() else []:
            code = path.stem
            catalog = self._load_catalog(code)
            rows.append({"code": code, "name": catalog.get("language.name", code)})
        if not rows:
            rows.append({"code": DEFAULT_LANGUAGE, "name": "简体中文"})
        return rows

    def set_language(self, language: str) -> bool:
        language = language or DEFAULT_LANGUAGE
        if language == self._language:
            return False
        self._language = language
        if self.config_manager is not None:
            self.config_manager.set("language", language)
        self.language_changed.emit(language)
        return True

    def tr(self, key: str, **params: Any) -> str:
        text = self._lookup(key)
        if "count" in params:
            plural_key = self._plural_key_for_value(key, params.get("count"))
            plural_text = self._lookup_exact(plural_key)
            if plural_text is not None:
                text = plural_text
        if params:
            normalized = {k: self._format_param(v) for k, v in params.items()}
            try:
                return text.format(**normalized)
            except Exception:
                return text
        return text

    def _lookup(self, key: str) -> str:
        exact = self._lookup_exact(key)
        if exact is not None:
            return exact
        if "." in key:
            fallback_key = key.split(".")[-1]
            exact = self._lookup_exact(fallback_key)
            if exact is not None:
                return exact
        return key

    def _lookup_exact(self, key: str) -> str | None:
        catalog = self._load_catalog(self._language)
        if key in catalog:
            return catalog[key]
        fallback = self._load_catalog(FALLBACK_LANGUAGE)
        return fallback.get(key)

    def _load_catalog(self, language: str) -> Dict[str, str]:
        language = language or FALLBACK_LANGUAGE
        if language in self._catalog_cache:
            return self._catalog_cache[language]
        path = i18n_dir() / f"{language}.json"
        catalog: Dict[str, str] = {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                catalog = {str(k): str(v) for k, v in loaded.items()}
        except Exception:
            catalog = {}
        self._catalog_cache[language] = catalog
        return catalog

    def _config_get(self, key: str, default: Any = None) -> Any:
        return self.config_manager.get(key, default) if self.config_manager is not None else default

    def _plural_key_for_value(self, key: str, count: Any) -> str:
        try:
            number = abs(int(count))
        except (TypeError, ValueError):
            return f"{key}.other"
        return f"{key}.one" if number == 1 else f"{key}.other"

    def _format_param(self, value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return self.format_datetime(value)
        return value

    def format_datetime(self, value: datetime | date, fmt: str = "medium") -> str:
        if isinstance(value, date) and not isinstance(value, datetime):
            value = datetime(value.year, value.month, value.day)
        patterns = {
            "zh_CN": {"short": "%Y/%m/%d", "medium": "%Y-%m-%d %H:%M", "long": "%Y年%m月%d日 %H:%M:%S"},
            "en_US": {"short": "%m/%d/%Y", "medium": "%Y-%m-%d %H:%M", "long": "%B %d, %Y %H:%M:%S"},
        }
        pattern = patterns.get(self._language, patterns["en_US"]).get(fmt, patterns["en_US"]["medium"])
        return value.strftime(pattern)


_manager: I18nManager | None = None


def set_i18n_manager(manager: I18nManager) -> None:
    global _manager
    _manager = manager


def get_i18n_manager() -> I18nManager:
    global _manager
    if _manager is None:
        _manager = I18nManager()
    return _manager


def tr(key: str, **params: Any) -> str:
    return get_i18n_manager().tr(key, **params)
