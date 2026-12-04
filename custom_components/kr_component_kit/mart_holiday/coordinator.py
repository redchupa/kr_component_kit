"""Mart holiday coordinator: one store per config entry."""
from __future__ import annotations

import time
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from ..const import DOMAIN, LOGGER
from .api import MartClient, MartData, MartError
from .const import (
    CONF_MART_CODE,
    CONF_MART_KIND,
    MART_RETRY_INTERVAL,
    MART_SCAN_INTERVAL,
)

# Several Costco entries share one download of the (all-stores) API response.
_COSTCO_CACHE: dict = {}

# Data the config flow just fetched to validate a store. The new entry's first
# refresh uses it instead of queueing a second paced request, so adding a
# store from the UI doesn't wait twice and time out.
_PREFETCH_TTL = 300
_PREFETCHED: dict[tuple[str, str], tuple[float, MartData]] = {}


def remember_prefetch(kind: str, code: str, data: MartData) -> None:
    _PREFETCHED[(kind, str(code))] = (time.monotonic(), data)


def _take_prefetch(kind: str, code: str) -> MartData | None:
    item = _PREFETCHED.pop((kind, code), None)
    if item and time.monotonic() - item[0] < _PREFETCH_TTL:
        return item[1]
    return None


class MartHolidayCoordinator(DataUpdateCoordinator[MartData]):
    """Fetch one store every few hours."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} mart_holiday {entry.title}",
            update_interval=MART_SCAN_INTERVAL,
        )
        self.kind: str = entry.data[CONF_MART_KIND]
        self.code = str(entry.data[CONF_MART_CODE])
        self.client = MartClient(
            async_get_clientsession(hass),
            self.kind,
            self.code,
            costco_cache=_COSTCO_CACHE,
        )
        self.last_success: datetime | None = None

    async def _async_update_data(self) -> MartData:
        data = _take_prefetch(self.kind, self.code)
        if data is None:
            try:
                data = await self.client.async_fetch()
            except MartError as err:
                self.update_interval = MART_RETRY_INTERVAL
                raise UpdateFailed(f"{type(err).__name__}: {err}") from err
        self.update_interval = MART_SCAN_INTERVAL
        self.last_success = dt_util.now()
        return data
