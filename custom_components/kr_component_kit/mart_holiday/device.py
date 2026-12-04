"""Device info for mart holiday stores."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from ..const import DOMAIN, DONATION_MANUFACTURER, DONATION_SW_VERSION
from .const import MART_KIND


def store_label(kind: str, name: str) -> str:
    """'시흥점' -> '롯데마트 시흥점'; names that already carry the brand stay as-is."""
    brand = MART_KIND.get(kind, "")
    name = (name or "").strip()
    if not brand or name.startswith(brand) or (kind == "e" and name.startswith("E마트")):
        return name
    return f"{brand} {name}".strip()


def mart_device(kind: str, code: str, name: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"mart_holiday_{kind}_{code}")},
        name=store_label(kind, name),
        manufacturer=DONATION_MANUFACTURER,
        model="대형마트 휴무일",
        sw_version=DONATION_SW_VERSION,
        entry_type=DeviceEntryType.SERVICE,
    )
