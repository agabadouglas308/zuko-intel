"""
src/i18n — localisation for ZukoIntel.

    catalog             the module-level LocaleCatalog
    resolve_locale      pick the best locale for a request
"""
from typing import Optional

from src.i18n.catalog import (
    LocaleCatalog,
    CatalogError,
    catalog,
    FALLBACK_LOCALE,
    RTL_LOCALES,
)

__all__ = [
    "LocaleCatalog",
    "CatalogError",
    "catalog",
    "FALLBACK_LOCALE",
    "RTL_LOCALES",
    "resolve_locale",
]


def resolve_locale(
    requested: Optional[str] = None,
    tenant_default: Optional[str] = None,
    accept_language: Optional[str] = None,
) -> str:
    """
    Pick the best locale for a request.

    Priority:
        1. explicit `requested` (query param, user preference)
        2. tenant default (e.g. Uganda → 'en')
        3. Accept-Language header (first match)
        4. fallback locale

    Only locales that actually exist on disk are returned. Unknown
    locales fall through to the next priority.
    """
    available = set(catalog.available_locales())

    def pick(candidate: Optional[str]) -> Optional[str]:
        if not candidate:
            return None
        c = candidate.strip().lower()
        if c in available:
            return c
        # Try the language subtag (e.g. "en-US" → "en")
        base = c.split("-")[0].split("_")[0]
        if base in available:
            return base
        return None

    for candidate in (requested, tenant_default):
        match = pick(candidate)
        if match:
            return match

    if accept_language:
        # Accept-Language: en-US,en;q=0.9,fr;q=0.8
        parts = []
        for piece in accept_language.split(","):
            piece = piece.strip()
            if ";" in piece:
                piece = piece.split(";", 1)[0]
            parts.append(piece)
        for candidate in parts:
            match = pick(candidate)
            if match:
                return match

    return FALLBACK_LOCALE
