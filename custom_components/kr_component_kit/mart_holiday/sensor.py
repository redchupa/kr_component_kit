"""Next-holiday sensor for one store."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from ..const import DOMAIN
from .api import next_holiday, today_kst
from .const import KIND_HOMEPLUS
from .coordinator import MartHolidayCoordinator
from .device import mart_device


def mart_entity_id(kind: str, code: str) -> str:
    """Entity id kept identical to the standalone mart_holiday integration.

    Dashboards and automations written for it keep working after moving the
    store into the kit.
    """
    return f"sensor.mart_{slugify(f'{kind}_{code}')}"


# Attributes this sensor writes itself (not friendly_name/icon/device_class).
_RESTORED_ATTRS = frozenset({
    "id", "name", "tel", "address", "day-off", "holidate", "holidays",
    "days_until", "today_closed", "store_closed", "temporarily_closed",
    "source", "opertime", "holiday", "bussiness_hours", "syncdate",
    *(f"holiday_{i}" for i in range(1, 32)),
})


class MartHolidaySensor(
    CoordinatorEntity[MartHolidayCoordinator], SensorEntity, RestoreEntity
):
    """State: the next closing date of the store."""

    _attr_has_entity_name = True
    _attr_name = "휴무일"
    _attr_device_class = SensorDeviceClass.DATE

    def __init__(self, coordinator: MartHolidayCoordinator, name: str) -> None:
        super().__init__(coordinator)
        kind, code = coordinator.kind, coordinator.code
        self._kind = kind
        self._code = code
        self._label = name or code
        self._attr_unique_id = f"{DOMAIN}_mart_holiday_{kind}_{code}"
        self.entity_id = mart_entity_id(kind, code)
        self._attr_icon = f"mdi:alpha-{kind}-box"
        self._attr_device_info = mart_device(kind, code, self._label)
        # Shown after a restart until the background first fetch lands.
        self._restored_value: date | None = None
        self._restored_attrs: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.coordinator.data is None and (last := await self.async_get_last_state()):
            try:
                self._restored_value = date.fromisoformat(last.state)
            except ValueError:
                self._restored_value = None
            self._restored_attrs = {
                k: v for k, v in last.attributes.items() if k in _RESTORED_ATTRS
            }

        # Roll the state over at midnight without waiting for the next fetch.
        @callback
        def _midnight(_now: datetime) -> None:
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_change(self.hass, _midnight, hour=0, minute=0, second=5)
        )

    @property
    def native_value(self) -> date | None:
        data = self.coordinator.data
        if data is None:
            value = self._restored_value
            return value if value is not None and value >= today_kst() else None
        if data.store_closed:
            return None
        return next_holiday(data.holidays, today_kst())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return dict(self._restored_attrs)
        today = today_kst()
        upcoming = [d for d in data.holidays if d >= today]
        nxt = upcoming[0] if upcoming and not data.store_closed else None

        attrs: dict[str, Any] = {
            "id": self._code,
            "name": data.name or self._label,
            "tel": data.tel,
            "address": data.address,
            "day-off": data.day_off_text,
            "holidate": nxt.isoformat() if nxt else None,
            "holidays": [d.isoformat() for d in upcoming],
            "days_until": (nxt - today).days if nxt else None,
            "today_closed": today in data.holidays,
            "store_closed": data.store_closed,
            "temporarily_closed": data.temporarily_closed,
            "source": data.source,
        }
        # Same attribute names as the standalone integration (typo included)
        # so existing templates keep working.
        for index, holiday in enumerate(upcoming, start=1):
            attrs[f"holiday_{index}"] = holiday.isoformat()
        if self._kind == KIND_HOMEPLUS:
            attrs["opertime"] = data.business_hours
            attrs["holiday"] = nxt.isoformat() if nxt else None
        else:
            attrs["bussiness_hours"] = data.business_hours
        if self.coordinator.last_success is not None:
            attrs["syncdate"] = self.coordinator.last_success.isoformat()
        return attrs
