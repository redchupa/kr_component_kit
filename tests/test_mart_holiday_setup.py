"""Mart holiday module: setup, retry and config flow inside the kit."""
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kr_component_kit.const import DOMAIN
from custom_components.kr_component_kit.mart_holiday.api import (
    MartConnectionError,
    MartData,
    MartNotFound,
)

FETCH = "custom_components.kr_component_kit.mart_holiday.api.MartClient.async_fetch"
TODAY = "custom_components.kr_component_kit.mart_holiday.sensor.today_kst"

LOTTE = MartData(
    holidays=[date(2026, 12, 13), date(2026, 12, 27)],
    tel="031 435 7500",
    address="경기 시흥시 비둘기공원로",
    business_hours="10:00~23:00",
    day_off_text="12/13(일), 12/27(일)",
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(hass: HomeAssistant, enable_custom_integrations):
    # The kit's manifest depends on `conversation`, whose heavy requirements
    # are irrelevant here; mark it loaded so dependency setup is skipped.
    hass.config.components.add("conversation")
    yield
    # Setup binds a module-global Repairs notifier to this test's hass; drop it
    # so later tests don't hit a closed event loop.
    from custom_components.kr_component_kit import request_pacing
    request_pacing._notify_cooldown = None
    from custom_components.kr_component_kit.mart_holiday import coordinator
    coordinator._PREFETCHED.clear()


def _entry(kind="l", code="시흥점", name="롯데마트 시흥점") -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title=f"대형마트 휴무일 - {name}",
        unique_id=f"mart_holiday_{kind}_{code}",
        data={"entry_type": "mart_holiday", "mart_kind": kind,
              "mart_code": code, "name": name},
    )


async def test_setup_keeps_standalone_entity_id(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(FETCH, AsyncMock(return_value=LOTTE)), patch(
        TODAY, return_value=date(2026, 12, 4)
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        state = hass.states.get("sensor.mart_l_siheungjeom")
        assert state is not None
        assert state.state == "2026-12-13"
        assert state.attributes["friendly_name"] == "롯데마트 시흥점 휴무일"
        assert state.attributes["holidate"] == "2026-12-13"
        assert state.attributes["holiday_2"] == "2026-12-27"
        assert state.attributes["days_until"] == 9
        assert state.attributes["bussiness_hours"] == "10:00~23:00"

    ent = er.async_get(hass).async_get("sensor.mart_l_siheungjeom")
    assert ent.unique_id == "kr_component_kit_mart_holiday_l_시흥점"
    device = dr.async_get(hass).async_get(ent.device_id)
    assert device.name == "롯데마트 시흥점"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_homeplus_name_gets_brand(hass: HomeAssistant) -> None:
    entry = _entry("h", "0592", "인천간석점")
    entry.add_to_hass(hass)
    with patch(FETCH, AsyncMock(return_value=MartData(business_hours="10:00~22:00"))):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    state = hass.states.get("sensor.mart_h_0592")
    assert state.attributes["friendly_name"] == "홈플러스 인천간석점 휴무일"
    assert state.attributes["opertime"] == "10:00~22:00"
    assert state.state == "unknown"


async def test_first_refresh_failure_retries(hass: HomeAssistant) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    with patch(FETCH, AsyncMock(side_effect=MartConnectionError("DNS timeout"))):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY

    with patch(FETCH, AsyncMock(return_value=LOTTE)):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.mart_l_siheungjeom") is not None


async def _open_store_step(hass: HomeAssistant, kind: str):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.MENU
    assert "mart_holiday" in result["menu_options"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "mart_holiday"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mart_kind": kind})
    assert result["step_id"] == "mart_holiday_store"
    return result


async def test_config_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await _open_store_step(hass, "c")
    data = MartData(holidays=[date(2026, 12, 13)], name="코스트코 광명점", source="api")
    with patch(FETCH, AsyncMock(return_value=data)), patch(
        "custom_components.kr_component_kit.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"mart_code": "10"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "대형마트 휴무일 - 코스트코 광명점"
    assert result["data"] == {"entry_type": "mart_holiday", "mart_kind": "c",
                              "mart_code": "10", "name": "코스트코 광명점"}
    assert result["result"].unique_id == "mart_holiday_c_10"


@pytest.mark.parametrize(
    ("error", "key", "value"),
    [
        (MartNotFound("x"), "mart_code", "mart_not_found"),
        (MartConnectionError("x"), "base", "cannot_connect"),
    ],
)
async def test_config_flow_errors(hass: HomeAssistant, error, key, value) -> None:
    result = await _open_store_step(hass, "e")
    with patch(FETCH, AsyncMock(side_effect=error)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"mart_code": "999999"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {key: value}


async def test_config_flow_duplicate_aborts(hass: HomeAssistant) -> None:
    _entry().add_to_hass(hass)
    result = await _open_store_step(hass, "l")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mart_code": "시흥점"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_homeplus_unknown_store_is_not_an_outage(hass: HomeAssistant, aioclient_mock) -> None:
    """Homeplus answers 500 for an unknown store: report not-found, no host cooldown."""
    from custom_components.kr_component_kit import request_pacing
    from custom_components.kr_component_kit.mart_holiday.api import MartClient
    from custom_components.kr_component_kit.mart_holiday.const import HOMEPLUS_URL

    url = HOMEPLUS_URL.format("9999")
    aioclient_mock.get(url, status=500)
    request_pacing._hosts.pop("my.homeplus.co.kr", None)
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    client = MartClient(async_get_clientsession(hass), "h", "9999")
    with patch.object(request_pacing.random, "uniform", return_value=0):
        with pytest.raises(MartNotFound):
            await client.async_fetch()
    assert request_pacing._hosts["my.homeplus.co.kr"].cooldown_until == 0
    request_pacing._hosts.pop("my.homeplus.co.kr", None)


async def test_config_flow_add_fetches_once(hass: HomeAssistant) -> None:
    """The entry's first refresh reuses the flow's validation fetch."""
    result = await _open_store_step(hass, "l")
    fetch = AsyncMock(return_value=LOTTE)
    with patch(FETCH, fetch), patch(TODAY, return_value=date(2026, 12, 4)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"mart_code": "시흥점", "name": "시흥점"})
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["result"].state is ConfigEntryState.LOADED
        assert hass.states.get("sensor.mart_l_siheungjeom").state == "2026-12-13"
    assert fetch.await_count == 1
