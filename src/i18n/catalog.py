"""
Locale catalog — translation strings, keyed by dotted paths.

Format:
    {
      "mission.approved.subject": "Mission approved",
      "mission.approved.body": "Mission '{name}' has been approved by {actor}."
    }

Placeholders use Python str.format() syntax: {name}, {actor}.

Catalogs are JSON files under src/i18n/locales/. Adding a locale means
adding one JSON file. No code change.

Fallback chain:
    1. requested locale
    2. the fallback locale (English)
    3. the key itself, with a missing marker so tests catch it
"""
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("i18n.catalog")


LOCALES_DIR = Path(__file__).parent / "locales"
FALLBACK_LOCALE = "en"

# RTL languages — the frontend uses this to flip layout.
RTL_LOCALES = {"ar", "he", "fa", "ur"}


class CatalogError(Exception):
    pass


class LocaleCatalog:
    def __init__(self, locales_dir: Path = LOCALES_DIR):
        self.locales_dir = locales_dir
        self._cache: Dict[str, Dict[str, str]] = {}

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------
    def available_locales(self) -> List[str]:
        return sorted(p.stem for p in self.locales_dir.glob("*.json"))

    def load(self, locale: str) -> Dict[str, str]:
        """Load (and cache) a locale's strings."""
        locale = locale.lower()
        if locale in self._cache:
            return self._cache[locale]
        path = self.locales_dir / f"{locale}.json"
        if not path.exists():
            raise CatalogError(f"Unknown locale '{locale}'")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise CatalogError(f"Invalid JSON in {path}: {e}") from e
        self._cache[locale] = data
        return data

    def reload(self) -> None:
        """Clear the cache. Call after editing locale files in dev."""
        self._cache.clear()

    # ------------------------------------------------------------------
    # Translation
    # ------------------------------------------------------------------
    def translate(
        self,
        key: str,
        locale: str = FALLBACK_LOCALE,
        **params: Any,
    ) -> str:
        """
        Return the translated string for `key` in `locale`, with
        placeholders substituted. Falls back to FALLBACK_LOCALE, then
        to a visible marker so missing keys are caught in tests and dev.
        """
        locale = (locale or FALLBACK_LOCALE).lower()

        # Try requested locale
        try:
            cat = self.load(locale)
        except CatalogError:
            cat = {}

        template = cat.get(key)
        if template is None and locale != FALLBACK_LOCALE:
            try:
                template = self.load(FALLBACK_LOCALE).get(key)
            except CatalogError:
                template = None

        if template is None:
            logger.warning("i18n: missing key '%s' for locale '%s'", key, locale)
            return f"[missing:{key}]"

        if not params:
            return template
        try:
            return template.format(**params)
        except (KeyError, IndexError) as e:
            logger.warning(
                "i18n: bad placeholder in '%s' for locale '%s': %s",
                key, locale, e,
            )
            return template

    def is_rtl(self, locale: str) -> bool:
        return (locale or "").lower() in RTL_LOCALES


# Module-level singleton
catalog = LocaleCatalog()
