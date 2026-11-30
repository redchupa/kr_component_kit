"""Offline regression tests for the HACS review fixes (v4.9.14)."""
from __future__ import annotations

from datetime import timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.data_entry_flow import FlowResultType

from custom_components.kr_component_kit.config_flow import KRPublicDataConfigFlow
from custom_components.kr_component_kit.const import CONF_ENTRY_TYPE, DOMAIN, ENTRY_KEPCO
from custom_components.kr_component_kit.kma_weather.coordinator import KMAWeatherCoordinator

KEPCO_COORDINATOR = "custom_components.kr_component_kit.kepco.coordinator.KepcoCoordinator"


class KmaTimezoneTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("homeassistant.helpers.frame.report_usage"))

    async def test_update_reuses_setup_timezone_without_building_zoneinfo(self):
        tz = timezone(timedelta(hours=9))
        coord = KMAWeatherCoordinator(
            Mock(), "k", [{"name": "서울", "nx": 60, "ny": 127}], tz, area_no="1100000000")
        base = "custom_components.kr_component_kit"
        with patch(f"{base}.kma_weather.coordinator.async_get_clientsession",
                   return_value=Mock()), \
             patch(f"{base}.kma_weather.coordinator.fetch_vilage_forecast",
                   new_callable=AsyncMock, return_value=[]), \
             patch(f"{base}.kma_weather.coordinator.parse_weather", return_value={}), \
             patch(f"{base}.airkorea.api.fetch_uv_index",
                   new_callable=AsyncMock, return_value={"h0": "3"}), \
             patch("zoneinfo.ZoneInfo", side_effect=AssertionError("tzdata read on the loop")):
            data = await coord._async_update_data()
        self.assertEqual(data["서울"]["uv_index"], 3.0)


class KepcoReauthTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.entry = SimpleNamespace(entry_id="e1", data={
            CONF_ENTRY_TYPE: ENTRY_KEPCO, "username": "user1", "password": "old"})
        self.flow = KRPublicDataConfigFlow()
        self.flow.hass = Mock()
        self.flow.hass.config_entries.async_get_entry.return_value = self.entry
        self.flow.handler = DOMAIN
        self.flow.flow_id = "flow1"
        self.flow.context = {"source": "reauth", "entry_id": "e1"}

    def _login(self, **kwargs):
        return patch(KEPCO_COORDINATOR, return_value=SimpleNamespace(
            async_login=AsyncMock(**kwargs)))

    async def test_reauth_shows_password_form_for_saved_account(self):
        result = await self.flow.async_step_reauth(self.entry.data)
        self.assertEqual(result["type"], FlowResultType.FORM)
        self.assertEqual(result["step_id"], "reauth_confirm")
        # HA adds its own "name" placeholder for reauth forms; ours is the account.
        self.assertEqual(result["description_placeholders"]["username"], "user1")
        self.assertEqual(list(result["data_schema"].schema), ["password"])

    async def test_reauth_reports_rejected_or_unreachable_login(self):
        for kwargs, error in [({"return_value": False}, "invalid_auth"),
                              ({"side_effect": TimeoutError}, "cannot_connect")]:
            with self._login(**kwargs):
                result = await self.flow.async_step_reauth_confirm({"password": "x"})
            self.assertEqual(result["errors"], {"base": error})

    async def test_reauth_updates_password_and_reloads(self):
        self.flow.async_update_reload_and_abort = Mock(return_value="aborted")
        with self._login(return_value=True) as coordinator:
            result = await self.flow.async_step_reauth_confirm({"password": "new"})
        self.assertEqual(result, "aborted")
        coordinator.assert_called_once_with(self.flow.hass, "user1", "new")
        self.flow.async_update_reload_and_abort.assert_called_once_with(
            self.entry, data={**self.entry.data, "password": "new"})

    def test_reauth_strings_present_in_all_translations(self):
        base = Path("custom_components/kr_component_kit")
        for rel in ("strings.json", "translations/en.json",
                    "translations/ko.json", "translations/ja.json"):
            config = json.loads((base / rel).read_text(encoding="utf-8"))["config"]
            step = config["step"]["reauth_confirm"]
            self.assertIn("{username}", step["description"], rel)
            self.assertIn("password", step["data"], rel)
            self.assertIn("reauth_successful", config["abort"], rel)


class FrenckReviewV4916Tests(IsolatedAsyncioTestCase):
    async def test_kma_weather_setup_uses_sido_key_consistently(self):
        flow = KRPublicDataConfigFlow()
        flow.hass = Mock()
        flow.handler = DOMAIN
        flow.flow_id = "flow_kma"

        form = await flow.async_step_kma_weather()
        self.assertEqual(form["type"], FlowResultType.FORM)
        schema_keys = [k.schema for k in form["data_schema"].schema]
        self.assertIn("sido", schema_keys)
        self.assertNotIn("sido_code", schema_keys)

        with (
            patch("custom_components.kr_component_kit.config_flow.async_get_clientsession",
                  return_value=Mock()),
            patch("custom_components.kr_component_kit.kma_weather.api.fetch_vilage_forecast",
                  new_callable=AsyncMock, return_value=[]),
        ):
            step2 = await flow.async_step_kma_weather({"api_key": "k", "sido": "서울"})
        self.assertEqual(step2["type"], FlowResultType.FORM)
        self.assertEqual(step2["step_id"], "kma_weather_sgg")
        self.assertEqual(flow._kma_sido, "서울")

    async def test_fuel_options_rebuilds_configs(self):
        from custom_components.kr_component_kit.config_flow import KRPublicDataOptionsFlow
        from custom_components.kr_component_kit.const import ENTRY_FUEL

        entry = SimpleNamespace(
            data={
                CONF_ENTRY_TYPE: ENTRY_FUEL,
                "api_key": "OLD_KEY",
                "configs": [{"sido_code": "01", "fuel_code": "B027"}],
            },
            options={},
        )
        flow = KRPublicDataOptionsFlow(entry)
        flow.hass = SimpleNamespace(
            config_entries=SimpleNamespace(async_update_entry=Mock())
        )

        # Empty selection shows validation error instead of saving broken data.
        err_res = await flow.async_step_init({"api_key": "", "sido_codes": [], "fuel_codes": ["B027"]})
        self.assertEqual(err_res["type"], FlowResultType.FORM)
        self.assertEqual(err_res["errors"], {"base": "no_selection"})

        ok_res = await flow.async_step_init({
            "api_key": "",
            "sido_codes": ["01", "02"],
            "fuel_codes": ["B027", "D047"],
        })
        self.assertEqual(ok_res["type"], FlowResultType.CREATE_ENTRY)
        saved = flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
        self.assertEqual(saved["api_key"], "OLD_KEY")
        self.assertEqual(
            saved["configs"],
            [
                {"sido_code": "01", "fuel_code": "B027"},
                {"sido_code": "01", "fuel_code": "D047"},
                {"sido_code": "02", "fuel_code": "B027"},
                {"sido_code": "02", "fuel_code": "D047"},
            ],
        )
        self.assertNotIn("sido_codes", saved)
        self.assertNotIn("fuel_codes", saved)

    async def test_safety_alert_options_rebuilds_regions_and_preserves_existing(self):
        from custom_components.kr_component_kit.config_flow import KRPublicDataOptionsFlow
        from custom_components.kr_component_kit.const import ENTRY_SAFETY_ALERT

        existing_gg = {"code": "4100000000", "name": "경기도 시흥시", "code2": "4139000000"}
        entry = SimpleNamespace(
            data={CONF_ENTRY_TYPE: ENTRY_SAFETY_ALERT, "regions": [existing_gg]},
            options={},
        )
        flow = KRPublicDataOptionsFlow(entry)
        flow.hass = SimpleNamespace(
            config_entries=SimpleNamespace(async_update_entry=Mock())
        )

        err_res = await flow.async_step_init({"area_codes": []})
        self.assertEqual(err_res["type"], FlowResultType.FORM)
        self.assertEqual(err_res["errors"], {"base": "no_selection"})

        ok_res = await flow.async_step_init({"area_codes": ["4100000000", "1100000000"]})
        self.assertEqual(ok_res["type"], FlowResultType.CREATE_ENTRY)
        saved = flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
        self.assertEqual(
            saved["regions"],
            [existing_gg, {"code": "1100000000", "name": "서울특별시"}],
        )
        self.assertNotIn("area_codes", saved)

    async def test_arisu_drops_customer_info_and_llm_reads_usage_info(self):
        from custom_components.kr_component_kit.arisu.sensor import ArisuSensor
        from custom_components.kr_component_kit.llm_api.utility_tools import GetWaterBillTool

        coord = SimpleNamespace(data={
            "total_amount": 12340,
            "billing_month": "2026-11",
            "usage_info": {"current_usage": 15},
            "customer_info": {"address": "서울시 어딘가", "payment_method": "자동이체"},
            "arrears_info": {},
        })
        sensor = ArisuSensor(coord, "123456789", "수도 요금", "total_amount", unit="원")
        self.assertNotIn("customer_info", sensor.extra_state_attributes)

        hass = SimpleNamespace(data={DOMAIN: {"e_arisu": {"coordinator": coord}}})
        tool = GetWaterBillTool(hass, "e_arisu")
        result = await tool.async_call(hass, SimpleNamespace(tool_args={}), Mock())
        self.assertEqual(result["usage_m3"], 15)

    async def test_kepco_reauth_probe_closes_session(self):
        entry = SimpleNamespace(entry_id="e1", data={
            CONF_ENTRY_TYPE: ENTRY_KEPCO, "username": "user1", "password": "old"})
        flow = KRPublicDataConfigFlow()
        flow.hass = Mock()
        flow.hass.config_entries.async_get_entry.return_value = entry
        flow.handler = DOMAIN
        flow.flow_id = "flow_close"
        flow.context = {"source": "reauth", "entry_id": "e1"}
        flow.async_update_reload_and_abort = Mock(return_value="aborted")

        probe = SimpleNamespace(
            async_login=AsyncMock(return_value=True),
            async_close=AsyncMock(),
        )
        with patch(KEPCO_COORDINATOR, return_value=probe):
            res = await flow.async_step_reauth_confirm({"password": "new"})
        self.assertEqual(res, "aborted")
        probe.async_close.assert_awaited_once()

    async def test_pharmacy_service_uses_live_key_and_unregisters_on_last_unload(self):
        from custom_components.kr_component_kit.const import ENTRY_PHARMACY
        from custom_components.kr_component_kit.pharmacy.services import (
            SERVICE_SEARCH_PHARMACY,
            async_register_pharmacy_service,
            async_unregister_pharmacy_service,
        )

        registered = {}

        class _FakeServices:
            def has_service(self, domain, name):
                return (domain, name) in registered

            def async_register(self, domain, name, handler, **kwargs):
                registered[(domain, name)] = handler

            def async_remove(self, domain, name):
                registered.pop((domain, name), None)

        hass = SimpleNamespace(
            data={DOMAIN: {"e1": {"_entry_type": ENTRY_PHARMACY, "api_key": "KEY_1"}}},
            services=_FakeServices(),
        )
        async_register_pharmacy_service(hass, "KEY_1")
        self.assertTrue(hass.services.has_service(DOMAIN, SERVICE_SEARCH_PHARMACY))

        # Updating entry key dynamically takes effect without re-registering
        hass.data[DOMAIN]["e1"]["api_key"] = "KEY_UPDATED"
        handler = registered[(DOMAIN, SERVICE_SEARCH_PHARMACY)]
        with patch(
            "custom_components.kr_component_kit.pharmacy.services.fetch_pharmacies",
            new_callable=AsyncMock,
            return_value=[{"name": "행복약국"}],
        ) as mock_fetch:
            res = await handler(SimpleNamespace(data={"region": "경기도", "district": "시흥시", "count": 5}))
        mock_fetch.assert_awaited_once_with("KEY_UPDATED", "경기도", "시흥시", num=5)
        self.assertEqual(res["count"], 1)

        # Unloading last entry removes the service
        hass.data[DOMAIN].pop("e1")
        async_unregister_pharmacy_service(hass)
        self.assertFalse(hass.services.has_service(DOMAIN, SERVICE_SEARCH_PHARMACY))
