"""Transit services: location search + path search."""
from __future__ import annotations
import logging
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from ..const import DOMAIN, ENTRY_TRANSIT
from .transfer_api import search_location, search_path

_LOGGER = logging.getLogger(__name__)
SERVICE_SEARCH_LOCATION = "search_location"
SERVICE_SEARCH_PATH = "search_transit_path"


def _active_transit_bus_key(hass: HomeAssistant) -> str | None:
    """Return bus_api_key from an active Transit entry that configured one."""
    for store in (hass.data.get(DOMAIN) or {}).values():
        if isinstance(store, dict) and store.get("_entry_type") == ENTRY_TRANSIT:
            key = store.get("bus_api_key", "")
            if key:
                return key
    return None


def async_register_services(hass: HomeAssistant, api_key: str) -> None:
    """Register transit action services."""

    async def handle_search_location(call: ServiceCall) -> ServiceResponse:
        cur_key = _active_transit_bus_key(hass)
        if not cur_key:
            return {"locations": []}
        keyword = call.data["keyword"]
        session = async_get_clientsession(hass)
        results = await search_location(session, cur_key, keyword)
        return {"locations": results}

    async def handle_search_path(call: ServiceCall) -> ServiceResponse:
        cur_key = _active_transit_bus_key(hass)
        if not cur_key:
            return {"paths": []}
        sx = call.data["start_x"]
        sy = call.data["start_y"]
        ex = call.data["end_x"]
        ey = call.data["end_y"]
        session = async_get_clientsession(hass)
        results = await search_path(session, cur_key, sx, sy, ex, ey)
        return {"paths": results}

    if not hass.services.has_service(DOMAIN, SERVICE_SEARCH_LOCATION):
        hass.services.async_register(
            DOMAIN, SERVICE_SEARCH_LOCATION, handle_search_location,
            schema=vol.Schema({vol.Required("keyword"): str}),
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SEARCH_PATH):
        hass.services.async_register(
            DOMAIN, SERVICE_SEARCH_PATH, handle_search_path,
            schema=vol.Schema({
                vol.Required("start_x"): str,
                vol.Required("start_y"): str,
                vol.Required("end_x"): str,
                vol.Required("end_y"): str,
            }),
            supports_response=SupportsResponse.ONLY,
        )


def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove transit actions when no transit entry with a bus key remains."""
    if _active_transit_bus_key(hass) is not None:
        return
    for svc in (SERVICE_SEARCH_LOCATION, SERVICE_SEARCH_PATH):
        if hass.services.has_service(DOMAIN, svc):
            hass.services.async_remove(DOMAIN, svc)
