"""한국 컴포넌트 키트 - unified Korean public data integration."""
from __future__ import annotations
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from .const import *
from .llm_api import async_cleanup_llm_api, async_setup_llm_api

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORM_MAP = {
    ENTRY_WEATHER: [Platform.EVENT, Platform.CALENDAR, Platform.BINARY_SENSOR],
    ENTRY_TRANSIT: [Platform.SENSOR],
    ENTRY_FUEL: [Platform.SENSOR],
    ENTRY_SCHOOL: [Platform.SENSOR, Platform.CALENDAR],
    ENTRY_DISASTER: [Platform.SENSOR, Platform.EVENT],
    ENTRY_SAFETY_ALERT: [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.EVENT],
    ENTRY_KEPCO: [Platform.SENSOR],
    ENTRY_GASAPP: [Platform.SENSOR],
    ENTRY_ARISU: [Platform.SENSOR],
    ENTRY_PHARMACY: [Platform.SENSOR],
    ENTRY_AIRKOREA: [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.EVENT, Platform.CALENDAR],
    ENTRY_KMA_WEATHER: [Platform.WEATHER],
    ENTRY_EARTHQUAKE: [Platform.EVENT],
    ENTRY_SEOUL_BUS: [Platform.SENSOR, Platform.BUTTON, Platform.SWITCH, Platform.BINARY_SENSOR],
    ENTRY_KOREA_BUS: [Platform.SENSOR, Platform.BUTTON, Platform.SWITCH],
    ENTRY_MART_HOLIDAY: [Platform.SENSOR],
}

async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Connect provider cooldowns to Home Assistant Repairs."""
    from .request_pacing import setup_pacing_notices

    setup_pacing_notices(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate older config entries forward.

    v1 -> v2  (kr_component_kit 4.4.0): rename `kakao_bus` entries to
    `korea_bus` in-place, and translate their entity unique_ids + device
    identifiers so statistics and automations stay attached.  All other
    entry types are a no-op v1->v2 bump.

    Returning True lets HA continue setup with the patched entry.
    Returning False marks the entry as unmigratable.
    """
    if entry.version == 1:
        if entry.data.get(CONF_ENTRY_TYPE) == "kakao_bus":
            from homeassistant.helpers import device_registry as dr
            from homeassistant.helpers import entity_registry as er

            new_data = {**entry.data, CONF_ENTRY_TYPE: "korea_bus"}
            hass.config_entries.async_update_entry(
                entry, data=new_data, version=2)

            ent_reg = er.async_get(hass)
            for ent in er.async_entries_for_config_entry(
                    ent_reg, entry.entry_id):
                if "_kakao_bus_" in ent.unique_id:
                    ent_reg.async_update_entity(
                        ent.entity_id,
                        new_unique_id=ent.unique_id.replace(
                            "_kakao_bus_", "_korea_bus_"),
                    )
            dev_reg = dr.async_get(hass)
            for dev in dr.async_entries_for_config_entry(
                    dev_reg, entry.entry_id):
                new_ids = {
                    (domain, ident.replace("kakao_bus_", "korea_bus_"))
                    if ident.startswith("kakao_bus_") else (domain, ident)
                    for domain, ident in dev.identifiers
                }
                if new_ids != dev.identifiers:
                    dev_reg.async_update_device(
                        dev.id, new_identifiers=new_ids)
        else:
            # All non-kakao_bus entries just bump their version forward —
            # nothing else changed in the v1->v2 step.
            hass.config_entries.async_update_entry(entry, version=2)

    if entry.version == 2:
        # v2 -> v3 (v4.6.0): rename the activation switch suffix from
        # `_api_active` to `_update_active` for both seoul_bus and
        # korea_bus.  The old "_api_active" name was misleading on
        # korea_bus (no API key involved) and confused users.
        # Bus entries get their entity_id + unique_id rewritten; other
        # entry types just bump.
        etype = entry.data.get(CONF_ENTRY_TYPE)
        if etype in ("seoul_bus", "korea_bus"):
            from homeassistant.helpers import entity_registry as er
            ent_reg = er.async_get(hass)
            for ent in er.async_entries_for_config_entry(
                    ent_reg, entry.entry_id):
                if ent.unique_id.endswith("_api_active"):
                    new_unique = ent.unique_id.replace(
                        "_api_active", "_update_active")
                    new_entity = ent.entity_id.replace(
                        "_api_active", "_update_active")
                    ent_reg.async_update_entity(
                        ent.entity_id,
                        new_unique_id=new_unique,
                        new_entity_id=new_entity,
                    )
        hass.config_entries.async_update_entry(entry, version=3)
    return True


# curl_cffi / bs4 는 import 시 패키지 메타데이터 디스크 I/O(listdir/read_text)가
# 발생한다. 이벤트 루프에서 하면 HA 가 blocking-call 경고를 낸다(함수 안 지연
# import 라도 그 코루틴이 루프에서 돌면 마찬가지). 아래 타입은 setup 초반에
# executor 로 한 번 미리 import 해 sys.modules 에 올려두면, 이후 모든 import 는
# 디스크 I/O 없는 no-op 이 되어 경고가 사라진다.
_HEAVY_IMPORT_TYPES = {
    ENTRY_DISASTER,
    ENTRY_SAFETY_ALERT,
    ENTRY_KEPCO,
    ENTRY_ARISU,
    ENTRY_KOREA_BUS,
    ENTRY_MART_HOLIDAY,
}


async def _async_preimport_heavy(hass: HomeAssistant) -> None:
    """curl_cffi·bs4 를 executor 에서 미리 import(루프 블로킹 방지, 베스트에포트).

    깨진/부분 설치 상태여도 setup 을 막지 않도록 예외는 삼킨다 — 실제 사용처의
    지연 import 가 그때 다시 시도하고, 실패 시 재시도 가능한 UpdateFailed 로 처리된다.
    """
    import importlib

    def _imp() -> None:
        for mod in ("curl_cffi", "bs4"):
            try:
                importlib.import_module(mod)
            except Exception:  # noqa: BLE001
                pass

    try:
        await hass.async_add_import_executor_job(_imp)
    except Exception:  # noqa: BLE001
        pass


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    etype = entry.data.get(CONF_ENTRY_TYPE) or entry.data.get("service")
    store: dict = {}

    # 무거운 서드파티 import 를 이벤트 루프 밖(executor)에서 선행 → 블로킹 경고 방지.
    if etype in _HEAVY_IMPORT_TYPES:
        await _async_preimport_heavy(hass)

    if etype == ENTRY_WEATHER:
        from .weather.coordinator import WeatherWarningCoordinator
        api_key = entry.data["api_key"]
        c = WeatherWarningCoordinator(hass, api_key, entry.data.get("area_codes", []))
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c, "area_codes": entry.data.get("area_codes", [])}

    elif etype == ENTRY_TRANSIT:
        from .transit.subway_coordinator import SubwayCoordinator
        from .transit.bus_coordinator import BusCoordinator
        from .transit.services import async_register_services
        seoul_key = entry.data.get("seoul_api_key", "")
        bus_key = entry.data.get("bus_api_key", "")
        sg: dict[str, list] = {}
        for item in entry.data.get("subway_items", []):
            sg.setdefault(item["station"], []).append(item)
        sc = {}
        for station, subs in sg.items():
            c = SubwayCoordinator(hass, seoul_key, station, subs)
            await c.async_config_entry_first_refresh()
            sc[station] = c
        bus_coords = {}
        for stop in entry.data.get("bus_stops", []):
            bc = BusCoordinator(hass, stop["stop_id"], stop["stop_name"])
            await bc.async_config_entry_first_refresh()
            bus_coords[stop["stop_id"]] = bc
        store = {"subway_coords": sc, "bus_coords": bus_coords,
                 "subway_items": entry.data.get("subway_items", []),
                 "bus_stops": entry.data.get("bus_stops", []),
                 "bus_api_key": bus_key}
        if bus_key:
            async_register_services(hass, bus_key)

    elif etype == ENTRY_FUEL:
        from .fuel.coordinator import FuelCoordinator
        api_key = entry.data["api_key"]
        configs = entry.data.get("configs", [])
        if not configs and "sido_code" in entry.data:
            configs = [{"sido_code": entry.data["sido_code"], "fuel_code": entry.data["fuel_code"]}]
        c = FuelCoordinator(hass, api_key, configs)
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c, "configs": configs}

    elif etype == ENTRY_SCHOOL:
        from .school.coordinator import SchoolCoordinator
        c = SchoolCoordinator(hass, entry)
        # First fetch runs in the background (below) so a slow NEIS refresh
        # never blocks Home Assistant startup (issue #19).
        store = {"coordinator": c}

    elif etype == ENTRY_DISASTER:
        from .disaster.coordinator import DisasterCoordinator
        api_key = entry.data["api_key"]
        region = entry.data.get("region_filter", "")
        c = DisasterCoordinator(hass, api_key, region)
        # First refresh deferred to a background task after platform setup
        # (see end of async_setup_entry) so a slow/unreachable disaster API
        # does not block Home Assistant startup. Sensors guard data is None.
        store = {"coordinator": c, "region": region}

    elif etype == ENTRY_SAFETY_ALERT:
        from .safety_alert.coordinator import SafetyAlertCoordinator
        regions = entry.data.get("regions", [])
        # Backward-compat: single area_code schema (older saved entries).
        if not regions and entry.data.get("area_code"):
            regions = [{
                "code": entry.data["area_code"],
                "name": entry.data.get("area_name", ""),
                "code2": entry.data.get("area_code2"),
                "code3": entry.data.get("area_code3"),
            }]
        # Backward-compat: even older area_codes (plural, bare list of strings)
        # schema — produced 17-sensor entity layout that's now orphaned. Map
        # each bare code into the current {"code", "name"} shape so the entry
        # auto-heals on next HA start instead of staying empty.
        if not regions and entry.data.get("area_codes"):
            legacy = entry.data["area_codes"]
            if isinstance(legacy, list):
                regions = [
                    {"code": c, "name": ""} if isinstance(c, str)
                    else {"code": c.get("code", ""), "name": c.get("name", "")}
                    for c in legacy if c
                ]
        coordinators = {}
        for region in regions:
            c = SafetyAlertCoordinator(
                hass,
                region["code"],
                region.get("code2"),
                region.get("code3"),
            )
            # First refresh deferred (background, after platform setup) so a
            # slow/timing-out safety-alert endpoint doesn't block HA startup.
            coordinators[region["code"]] = c
        store = {"coordinators": coordinators, "regions": regions}

    elif etype == ENTRY_KEPCO:
        from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
        from .kepco.coordinator import KepcoCoordinator
        from .kepco.exceptions import KepcoAuthError
        c = KepcoCoordinator(hass, entry.data["username"], entry.data["password"])
        entry.async_on_unload(c.async_close)
        try:
            if not await c.async_login():
                raise KepcoAuthError("Credentials rejected")
        except KepcoAuthError as e:
            raise ConfigEntryAuthFailed(f"KEPCO 로그인 실패: {e}") from e
        except Exception as e:  # noqa: BLE001
            raise ConfigEntryNotReady(f"KEPCO 연결 실패: {e}") from e
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c}

    elif etype == ENTRY_GASAPP:
        from .gasapp.coordinator import GasAppCoordinator
        c = GasAppCoordinator(hass, entry.data["token"],
                               entry.data["member_id"], entry.data["contract_num"])
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c}

    elif etype == ENTRY_ARISU:
        from .arisu.coordinator import ArisuCoordinator
        c = ArisuCoordinator(hass, entry.data["customer_number"], entry.data["customer_name"])
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c}

    elif etype == ENTRY_PHARMACY:
        from .pharmacy.coordinator import PharmacyCoordinator
        from .pharmacy.services import async_register_pharmacy_service
        api_key = entry.data["api_key"]
        c = PharmacyCoordinator(hass, api_key,
                                 entry.data["q0"], entry.data.get("q1", ""))
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c, "api_key": api_key}
        async_register_pharmacy_service(hass, api_key)

    elif etype == ENTRY_AIRKOREA:
        from .airkorea.coordinator import AirKoreaCoordinator
        api_key = entry.data["api_key"]
        living_key = entry.data.get("living_api_key", "") or api_key
        stations = entry.data.get("stations", [])
        sido = entry.data.get("sido", "서울")
        c = AirKoreaCoordinator(hass, api_key, stations,
                                 living_api_key=living_key, sido=sido)
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c, "stations": stations,
                 "api_key": api_key, "living_api_key": living_key, "sido": sido}
        from .airkorea.services import async_register_airkorea_services
        async_register_airkorea_services(hass, api_key, living_key, sido)

    elif etype == ENTRY_KMA_WEATHER:
        from zoneinfo import ZoneInfo
        from .kma_weather.coordinator import KMAWeatherCoordinator
        api_key = entry.data["api_key"]
        regions = entry.data.get("regions", [])
        # Building a ZoneInfo reads tzdata from disk: resolve it once, off the loop.
        tz = await hass.async_add_executor_job(ZoneInfo, "Asia/Seoul")
        c = KMAWeatherCoordinator(
            hass, api_key, regions, tz,
            air_api_key=api_key,
            air_station=entry.data.get("air_station", ""),
            living_api_key=api_key,
            area_no=entry.data.get("area_no", ""),
        )
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c, "regions": regions}

    elif etype == ENTRY_EARTHQUAKE:
        from .earthquake.coordinator import EarthquakeCoordinator
        api_key = entry.data["api_key"]
        c = EarthquakeCoordinator(hass, api_key)
        await c.async_config_entry_first_refresh()
        store = {"coordinator": c}

    elif etype == ENTRY_SEOUL_BUS:
        from .seoul_bus.coordinator import SeoulBusCoordinator
        api_key = entry.data["api_key"]
        stations = entry.data.get("stations", [])
        coords: dict[str, SeoulBusCoordinator] = {}
        for st in stations:
            c = SeoulBusCoordinator(
                hass, api_key,
                ars_id=st["ars_id"],
                station_name=st.get("station_name") or st["ars_id"],
                include_routes=st.get("routes") or [],
            )
            # Wait for SeoulBusActiveSwitch.async_added_to_hass to restore the
            # user's ON/OFF preference before polling.  Disabled stations stay
            # quiet on restart, and enabled stations refresh in the background
            # without blocking other stations in the same config entry.
            c.api_enabled = False
            coords[st["ars_id"]] = c
        store = {"coordinators": coords, "stations": stations}

    elif etype == ENTRY_KOREA_BUS:
        from .korea_bus.coordinator import KoreaBusCoordinator
        from .korea_bus import KOREA_BUS_SCAN_INTERVAL
        scan = entry.options.get("scan_interval",
                                 entry.data.get("scan_interval",
                                                KOREA_BUS_SCAN_INTERVAL))
        stops = entry.data.get("stops", [])
        kbus_coords: dict[str, KoreaBusCoordinator] = {}
        for stop in stops:
            c = KoreaBusCoordinator(
                hass,
                stop_id=stop["stop_id"],
                stop_name=stop.get("stop_name") or stop["stop_id"],
                include_routes=stop.get("routes") or [],
                scan_interval=scan,
            )
            # Wait for KoreaBusActiveSwitch.async_added_to_hass to restore the
            # user's ON/OFF preference before polling (same as seoul_bus).
            c.api_enabled = False
            kbus_coords[stop["stop_id"]] = c
        store = {"coordinators": kbus_coords, "stops": stops}

    elif etype == ENTRY_MART_HOLIDAY:
        from .mart_holiday.coordinator import MartHolidayCoordinator
        # First fetch runs in the background (below): stores of one brand share
        # a paced queue (~10 s apart), so awaiting it here held Home Assistant
        # startup for a minute or more. The sensor keeps its last value until
        # the refresh lands, and a failed fetch is retried within minutes.
        store = {"coordinator": MartHolidayCoordinator(hass, entry)}

    store["_entry_type"] = etype
    hass.data[DOMAIN][entry.entry_id] = store
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORM_MAP.get(etype, []))

    # Non-blocking first fetch for slow/flaky informational services. Their
    # sensors already guard coordinator.data is None, so they render
    # empty/unknown until the background refresh lands, then update in place.
    # Measured: the safety-alert and disaster entries each held setup ~31s
    # (the safety-alert endpoint alone can take 20s+ to time out), delaying
    # Home Assistant startup. Deferring keeps HA start fast.
    if etype == ENTRY_DISASTER:
        entry.async_create_background_task(
            hass, store["coordinator"].async_refresh(),
            f"{DOMAIN}_disaster_first_refresh",
        )
    elif etype == ENTRY_SCHOOL:
        entry.async_create_background_task(
            hass, store["coordinator"].async_refresh(),
            f"{DOMAIN}_school_first_refresh",
        )
    elif etype == ENTRY_MART_HOLIDAY:
        entry.async_create_background_task(
            hass, store["coordinator"].async_refresh(),
            f"{DOMAIN}_mart_holiday_first_refresh",
        )
    elif etype == ENTRY_SAFETY_ALERT:
        for _code, _c in store.get("coordinators", {}).items():
            entry.async_create_background_task(
                hass, _c.async_refresh(),
                f"{DOMAIN}_safety_alert_{_code}_first_refresh",
            )

    store["unregister_llm"] = await async_setup_llm_api(hass, entry, etype)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    etype = entry.data.get(CONF_ENTRY_TYPE) or entry.data.get("service")
    store = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}) or {}
    async_cleanup_llm_api(store.get("unregister_llm"))
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORM_MAP.get(etype, [])):
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if etype == ENTRY_AIRKOREA:
            from .airkorea.services import async_unregister_airkorea_services
            async_unregister_airkorea_services(hass)
        elif etype == ENTRY_PHARMACY:
            from .pharmacy.services import async_unregister_pharmacy_service
            async_unregister_pharmacy_service(hass)
        elif etype == ENTRY_TRANSIT:
            from .transit.services import async_unregister_services
            async_unregister_services(hass)
    return unload_ok
