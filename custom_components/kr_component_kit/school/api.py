"""NEIS Open API Client."""
from __future__ import annotations

import logging, xml.etree.ElementTree as ET
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo
from aiohttp import ClientSession, ClientTimeout
from ..request_pacing import paced_request
from . import NEIS_BASE, ENDPOINTS

_LOGGER = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")
_TIMEOUT = ClientTimeout(total=15)
_PAGE_SIZE = 1000  # NEIS maximum rows per page
_MAX_PAGES = 5


class NeisApiError(Exception):
    """Raised when NEIS API returns a non-success result code or unexpected response."""


def _ay() -> int:
    now = datetime.now(KST)
    return now.year - 1 if now.month < 2 or (now.month == 2 and now.day < 15) else now.year

class NeisApiClient:
    def __init__(self, session: ClientSession, api_key: str):
        self.session = session
        self.api_key = api_key

    async def _req_page(self, ep: str, params: dict, page: int) -> tuple[list[dict], int]:
        p = {"KEY": self.api_key, "Type": "xml", "pIndex": page, "pSize": _PAGE_SIZE, **params}
        async with paced_request(self.session, "GET", f"{NEIS_BASE}/{ep}", params=p, timeout=_TIMEOUT) as r:
            if r.status != 200:
                snippet = (await r.text())[:200].strip()
                raise NeisApiError(f"NEIS HTTP {r.status}: {snippet}")
            text = await r.text()
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            snippet = text[:200].strip()
            raise NeisApiError(f"NEIS XML parse failed: {snippet}") from e
        res = root.find(".//RESULT")
        if res is not None:
            code = res.findtext("CODE", "")
            if code != "INFO-000":
                raise NeisApiError(f"NEIS {code}: {res.findtext('MESSAGE','')}")
        rows = [{c.tag: c.text for c in row} for row in root.findall(".//row")]
        try:
            total = int(root.findtext(".//list_total_count", "") or len(rows))
        except ValueError:
            total = len(rows)
        return rows, total

    async def _req(self, ep: str, params: dict | None = None) -> dict[str, Any]:
        """Fetch all rows. Long ranges (a semester of timetable) can exceed one
        1000-row page, so follow pIndex. Every page still goes through
        paced_request (one at a time, same spacing)."""
        params = dict(params or {})
        rows, total = await self._req_page(ep, params, 1)
        page = 1
        while len(rows) < total and page < _MAX_PAGES:
            page += 1
            more, _ = await self._req_page(ep, params, page)
            if not more:
                break
            rows.extend(more)
        return {"row": rows}

    async def search_school(self, name: str):
        return (await self._req(ENDPOINTS["school_info"], {"SCHUL_NM": name})).get("row", [])

    async def get_school_info(self, rc: str, sc: str):
        rows = (await self._req(ENDPOINTS["school_info"],
                {"ATPT_OFCDC_SC_CODE": rc, "SD_SCHUL_CODE": sc})).get("row", [])
        return rows[0] if rows else None

    async def get_meal(self, rc, sc, s: date, e: date):
        return (await self._req(ENDPOINTS["meal"], {
            "ATPT_OFCDC_SC_CODE": rc, "SD_SCHUL_CODE": sc,
            "MLSV_FROM_YMD": s.strftime("%Y%m%d"), "MLSV_TO_YMD": e.strftime("%Y%m%d")
        })).get("row", [])

    async def get_schedule_month(self, rc, sc, y, m):
        return (await self._req(ENDPOINTS["calendar"], {
            "ATPT_OFCDC_SC_CODE": rc, "SD_SCHUL_CODE": sc,
            "AA_YMD": f"{y:04d}{m:02d}"
        })).get("row", [])

    async def get_schedule_range(self, rc, sc, s: date, e: date):
        """School calendar for a whole date range in one request (issue #19:
        was 12 monthly requests)."""
        return (await self._req(ENDPOINTS["calendar"], {
            "ATPT_OFCDC_SC_CODE": rc, "SD_SCHUL_CODE": sc,
            "AA_FROM_YMD": s.strftime("%Y%m%d"), "AA_TO_YMD": e.strftime("%Y%m%d"),
        })).get("row", [])

    async def get_timetable(self, rc, sc, level, grade, cls, s: date, e: date):
        ep = ENDPOINTS["timetable"][level]
        p = {"ATPT_OFCDC_SC_CODE": rc, "SD_SCHUL_CODE": sc, "GRADE": str(grade),
             "TI_FROM_YMD": s.strftime("%Y%m%d"), "TI_TO_YMD": e.strftime("%Y%m%d"),
             "AY": str(_ay())}
        p["CLRM_NM" if level == "high" else "CLASS_NM"] = str(cls)
        return (await self._req(ep, p)).get("row", [])

    async def get_classroom_info(self, rc, sc, grade):
        return (await self._req(ENDPOINTS["classroom_info"], {
            "ATPT_OFCDC_SC_CODE": rc, "SD_SCHUL_CODE": sc,
            "GRADE": str(grade), "AY": str(_ay())
        })).get("row", [])
