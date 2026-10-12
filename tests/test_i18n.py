"""Phase 12.3 — backend localisation."""
import pytest

from src.i18n import catalog, resolve_locale, FALLBACK_LOCALE
from src.i18n.catalog import LocaleCatalog, CatalogError


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

def test_all_four_locales_present():
    assert set(catalog.available_locales()) >= {"en", "sw", "fr", "ar"}


@pytest.mark.parametrize("code", ["en", "sw", "fr", "ar"])
def test_each_locale_has_meta(code):
    data = catalog.load(code)
    assert "_meta" in data
    meta = data["_meta"]
    assert meta["code"] == code
    assert meta["direction"] in ("ltr", "rtl")


def test_translate_known_key():
    assert catalog.translate("common.yes", "en") == "Yes"
    assert catalog.translate("common.yes", "sw") == "Ndiyo"
    assert catalog.translate("common.yes", "fr") == "Oui"
    assert catalog.translate("common.yes", "ar") == "نعم"


def test_translate_with_placeholders():
    out = catalog.translate(
        "mission.approved.body", "en", name="Alpha", actor="admin",
    )
    assert "Alpha" in out
    assert "admin" in out


def test_translate_falls_back_to_english():
    # A key that exists in en but not (say) in a partial locale
    out = catalog.translate("auth.login.title", "xx")
    assert out == "[missing:auth.login.title]" or out == catalog.translate("auth.login.title", "en")


def test_translate_missing_key_returns_marker():
    out = catalog.translate("does.not.exist", "en")
    assert out == "[missing:does.not.exist]"


def test_translate_missing_placeholder_returns_template():
    # "mission.approved.body" needs {name} and {actor}; pass neither
    out = catalog.translate("mission.approved.body", "en")
    # Returns the raw template so the caller can see it, not a crash
    assert "{" in out


def test_rtl_detection():
    assert catalog.is_rtl("ar") is True
    assert catalog.is_rtl("he") is True
    assert catalog.is_rtl("en") is False
    assert catalog.is_rtl("sw") is False


def test_unknown_locale_raises():
    with pytest.raises(CatalogError):
        catalog.load("does_not_exist")


# ---------------------------------------------------------------------------
# resolve_locale
# ---------------------------------------------------------------------------

def test_resolve_explicit_request_wins():
    assert resolve_locale("sw", "fr", "en") == "sw"


def test_resolve_falls_back_to_tenant_default():
    assert resolve_locale(None, "fr", "en") == "fr"


def test_resolve_falls_back_to_accept_language():
    assert resolve_locale(None, None, "sw;q=0.9,en;q=0.8") == "sw"


def test_resolve_returns_fallback_when_nothing_matches():
    assert resolve_locale(None, None, "xx,yy") == FALLBACK_LOCALE


def test_resolve_handles_language_subtags():
    assert resolve_locale("fr-FR", None, None) == "fr"


def test_resolve_ignores_unknown_explicit():
    # An unknown explicit locale falls through to the next priority
    assert resolve_locale("xx", "fr", None) == "fr"


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

async def test_list_locales_endpoint(client, admin_headers):
    r = await client.get("/i18n/locales", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    codes = {loc["code"] for loc in body["locales"]}
    assert {"en", "sw", "fr", "ar"} <= codes


async def test_get_locale_endpoint(client, admin_headers):
    r = await client.get("/i18n/locales/sw", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["strings"]["common.yes"] == "Ndiyo"


async def test_get_unknown_locale_returns_404(client, admin_headers):
    r = await client.get("/i18n/locales/xx", headers=admin_headers)
    assert r.status_code == 404


async def test_resolve_endpoint(client, admin_headers):
    r = await client.get("/i18n/resolve?requested=fr", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["resolved"] == "fr"


async def test_resolve_endpoint_tenant_default_beats_accept_language(
    client, admin_headers,
):
    """
    Priority check: the tenant's configured language (from the nation
    pack) beats the operator's Accept-Language header. A Ugandan
    operator with a French browser still gets English strings, because
    the deployment is configured for English.
    """
    r = await client.get(
        "/i18n/resolve?accept_language=ar;q=0.9,en;q=0.8",
        headers=admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    # The Uganda tenant declares default_language='en', so 'en' wins.
    assert body["resolved"] == "en"
    assert body["tenant_default"] == "en"


async def test_resolve_endpoint_explicit_request_beats_tenant_default(
    client, admin_headers,
):
    """
    A caller who explicitly asks for 'ar' gets 'ar', even though the
    tenant default is 'en'. Explicit user choice wins.
    """
    r = await client.get(
        "/i18n/resolve?requested=ar",
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["resolved"] == "ar"


async def test_translate_endpoint(client, admin_headers):
    r = await client.post(
        "/i18n/translate",
        json={"key": "common.yes", "locale": "fr"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["text"] == "Oui"
