"""Issue #19: NEIS school refresh must not need 65 paced requests per school."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from custom_components.kr_component_kit.school.api import NeisApiClient
from custom_components.kr_component_kit.school.coordinator import (
    SchoolCoordinator,
    _semester_ranges,
)


class SemesterRangeTests(IsolatedAsyncioTestCase):
    async def test_splits_school_year_at_september(self):
        ranges = _semester_ranges(date(2026, 3, 2), date(2027, 2, 28))
        self.assertEqual(
            ranges,
            [(date(2026, 3, 2), date(2026, 8, 31)), (date(2026, 9, 1), date(2027, 2, 28))],
        )


class SchoolRequestCountTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("homeassistant.helpers.frame.report_usage"))

    async def test_refresh_uses_few_requests(self):
        entry = SimpleNamespace(
            entry_id="e1",
            data={
                "api_key": "k",
                "region_code": "B10",
                "school_code": "123",
                "school_level": "high",
                "grade_classes": ["1-3", "2-1"],
            },
        )
        base = "custom_components.kr_component_kit.school.coordinator"
        with patch(f"{base}.async_get_clientsession", return_value=Mock()):
            coord = SchoolCoordinator(Mock(), entry)
        coord.client = Mock()
        coord.client.get_meal = AsyncMock(return_value=[])
        coord.client.get_schedule_range = AsyncMock(return_value=[])
        coord.client.get_timetable = AsyncMock(return_value=[])
        await coord._async_update_data()
        total = (
            coord.client.get_meal.await_count
            + coord.client.get_schedule_range.await_count
            + coord.client.get_timetable.await_count
        )
        # meal 1 + calendar 1 + 2 semesters x 2 classes = 6 (was 1 + 12 + 52 x 2)
        self.assertEqual(total, 6)


class _Resp:
    def __init__(self, text):
        self.status = 200
        self._text = text

    async def text(self):
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _page(rows, total):
    body = "".join(f"<row><ALL_TI_YMD>{r}</ALL_TI_YMD></row>" for r in rows)
    return (
        "<hisTimetable><head><list_total_count>%d</list_total_count>"
        "<RESULT><CODE>INFO-000</CODE><MESSAGE>ok</MESSAGE></RESULT></head>%s</hisTimetable>"
        % (total, body)
    )


class PaginationTests(IsolatedAsyncioTestCase):
    async def test_follows_pages_through_paced_request(self):
        pages = {1: _page(range(1000), 1200), 2: _page(range(200), 1200)}
        calls = []

        def fake_paced(session, method, url, params=None, timeout=None):
            calls.append(params["pIndex"])
            return _Resp(pages[params["pIndex"]])

        with patch("custom_components.kr_component_kit.school.api.paced_request", fake_paced):
            rows = await NeisApiClient(Mock(), "k").get_timetable(
                "B10", "123", "high", 1, "3", date(2026, 3, 2), date(2026, 8, 31))
        self.assertEqual(len(rows), 1200)
        self.assertEqual(calls, [1, 2])
