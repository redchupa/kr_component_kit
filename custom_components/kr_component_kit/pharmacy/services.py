"""Pharmacy search action."""
from __future__ import annotations
import logging
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from ..const import DOMAIN, ENTRY_PHARMACY
from .api import fetch_pharmacies

_LOGGER = logging.getLogger(__name__)
SERVICE_SEARCH_PHARMACY = "search_pharmacy"


def _active_pharmacy_key(hass: HomeAssistant) -> str | None:
    """Return the API key from an active Pharmacy entry."""
    for store in (hass.data.get(DOMAIN) or {}).values():
        if isinstance(store, dict) and store.get("_entry_type") == ENTRY_PHARMACY:
            return store.get("api_key", "")
    return None


def async_register_pharmacy_service(hass: HomeAssistant, api_key: str) -> None:
    async def handle_search(call: ServiceCall) -> ServiceResponse:
        cur_key = _active_pharmacy_key(hass)
        if not cur_key:
            return {"pharmacies": [], "count": 0}
        region = call.data["region"]
        district = call.data.get("district", "")
        count = call.data.get("count", 10)
        results = await fetch_pharmacies(cur_key, region, district, num=int(count))
        return {"pharmacies": results, "count": len(results)}

    if not hass.services.has_service(DOMAIN, SERVICE_SEARCH_PHARMACY):
        hass.services.async_register(
            DOMAIN, SERVICE_SEARCH_PHARMACY, handle_search,
            schema=vol.Schema({
                vol.Required("region"): str,
                vol.Optional("district", default=""): str,
                vol.Optional("count", default=10): vol.Coerce(int),
            }),
            supports_response=SupportsResponse.ONLY,
        )


def async_unregister_pharmacy_service(hass: HomeAssistant) -> None:
    """Remove Pharmacy action if no Pharmacy entries remain loaded."""
    if _active_pharmacy_key(hass) is None and hass.services.has_service(DOMAIN, SERVICE_SEARCH_PHARMACY):
        hass.services.async_remove(DOMAIN, SERVICE_SEARCH_PHARMACY)
