"""Fetch and parse mart holiday information.

Parsers are pure functions (text in, ``MartData`` out) so they can be tested
against saved responses without Home Assistant or the network.
"""
from __future__ import annotations

import asyncio
import calendar
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import aiohttp
from bs4 import BeautifulSoup

from ..request_pacing import paced_request

from .const import (
    COSTCO_STORES,
    COSTCO_URL,
    EMART_URL,
    GS_URL,
    HOMEPLUS_URL,
    KIND_COSTCO,
    KIND_EMART,
    KIND_GS,
    KIND_HOMEPLUS,
    KIND_LOTTE,
    LOTTE_URL,
    REQUEST_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
}

# "12/13", "1/4", "12.13", "12월 13일", "12월13일", also inside "2026.12.13"
_MONTH_DAY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*(?:/|\.|월)\s*(\d{1,2})(?!\d)")


class MartError(Exception):
    """Base error."""


class MartConnectionError(MartError):
    """The mart site could not be reached or answered with an error."""


class MartParseError(MartError):
    """The response did not contain the expected structure."""


class MartNotFound(MartError):
    """The store code is unknown to the mart site."""


@dataclass
class MartData:
    """Normalised store information."""

    holidays: list[date] = field(default_factory=list)
    name: str | None = None
    tel: str | None = None
    address: str | None = None
    business_hours: str | None = None
    day_off_text: str | None = None
    store_closed: bool = False
    temporarily_closed: bool = False
    source: str = "web"


def today_kst() -> date:
    """Return today's date in Korea."""
    return datetime.now(KST).date()


def infer_date(month: int, day: int, today: date) -> date | None:
    """Turn a month/day without year into the closest plausible date.

    Mart pages list the current and next month without a year, so a
    January date seen in December belongs to next year and a December date
    seen in January belongs to last year.
    """
    best: date | None = None
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if best is None or abs((candidate - today).days) < abs((best - today).days):
            best = candidate
    return best


def parse_month_days(text: str | None, today: date) -> list[date]:
    """Extract every month/day in ``text`` as sorted unique dates."""
    if not text:
        return []
    found: set[date] = set()
    for month_s, day_s in _MONTH_DAY_RE.findall(text):
        month, day = int(month_s), int(day_s)
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        parsed = infer_date(month, day, today)
        if parsed is not None:
            found.add(parsed)
    return sorted(found)


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------


def parse_emart(html: str, today: date) -> MartData:
    """Parse an E-mart branch page."""
    soup = BeautifulSoup(html, "html.parser")
    closed_dt = soup.find("dt", class_="icon-closed")
    if closed_dt is None:
        if soup.find("dt", class_="icon-time") is None:
            raise MartNotFound("E-mart page is not a branch detail page")
        raise MartParseError("E-mart page has no holiday (icon-closed) block")

    day_off = _clean(" ".join(dd.get_text(" ") for dd in closed_dt.find_next_siblings("dd")))

    hours = None
    time_dt = soup.find("dt", class_="icon-time")
    if time_dt is not None:
        hours = _clean(" ".join(dd.get_text(" ") for dd in time_dt.find_next_siblings("dd")))

    name = None
    title = soup.find("title")
    if title is not None:
        name = _clean(title.get_text().split("<")[0])

    return MartData(
        holidays=parse_month_days(day_off, today),
        name=name,
        business_hours=hours,
        day_off_text=day_off,
    )


def parse_lotte(html: str, today: date) -> MartData:
    """Parse the Lotte Mart store search result page."""
    # find() rather than select_one(): CSS selectors go through soupsieve,
    # which fails on some installs with "module 'bs4' has no attribute 'Tag'".
    soup = BeautifulSoup(html, "html.parser")
    day_off_el = soup.find("span", class_="day-off")
    if day_off_el is None:
        if soup.find("td", class_="last") is not None:
            raise MartNotFound("Lotte Mart store search returned no result")
        raise MartParseError("Lotte Mart page has no span.day-off")

    def _text(tag: str, cls: str) -> str | None:
        el = soup.find(tag, class_=cls)
        return _clean(el.get_text(" ")) if el is not None else None

    day_off = _clean(day_off_el.get_text(" "))
    return MartData(
        holidays=parse_month_days(day_off, today),
        tel=_text("span", "call"),
        address=_text("div", "address"),
        business_hours=_text("span", "time"),
        day_off_text=day_off,
    )


def parse_homeplus(html: str, today: date) -> MartData:
    """Parse a Homeplus store detail page.

    Fields are read by their ``dt`` label rather than position: a store
    that has closed down drops the holiday row and shifts every index.
    """
    soup = BeautifulSoup(html, "html.parser")
    detail = soup.find("dl", class_="shop_detail_01")
    if detail is None:
        raise MartNotFound("Homeplus page has no store detail block")

    fields: dict[str, str | None] = {}
    for dt in detail.find_all("dt"):
        label = _clean(dt.get_text())
        dd = dt.find_next_sibling("dd")
        if label and label not in fields:
            fields[label] = _clean(dd.get_text(" ")) if dd is not None else None

    address = fields.get("주소")
    closed = False
    if address:
        address = _clean(address.replace("길 찾기", ""))
        if "영업종료" in address:
            closed = True
            address = _clean(re.sub(r"^.*?설정해주세요\.?", "", address))

    day_off = fields.get("휴무일")
    hours = fields.get("운영시간")
    return MartData(
        holidays=parse_month_days(day_off, today),
        tel=fields.get("고객센터"),
        address=address,
        business_hours=hours,
        day_off_text=day_off,
        store_closed=closed,
        # e.g. "마트 임시휴업. 몰영업시간 10:00~20:00"
        temporarily_closed=bool(hours and "휴업" in hours),
    )


def parse_gs(payload: Any, code: str) -> MartData:
    """Parse the GS the FRESH store search API response."""
    stores: list[dict[str, Any]] | None = None
    if isinstance(payload, list):
        stores = payload
    elif isinstance(payload, dict):
        for key in ("data", "result", "list", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                stores = value
                break
    if stores is None:
        raise MartParseError("GS API response is not a store list")

    store = next((s for s in stores if str(s.get("shopCode")) == str(code)), None)
    if store is None:
        raise MartNotFound(f"GS store {code} not found")

    holidays: set[date] = set()
    for token in str(store.get("strDayOff") or "").split(","):
        token = token.strip()
        if len(token) == 8 and token.isdigit():
            try:
                holidays.add(date(int(token[:4]), int(token[4:6]), int(token[6:])))
            except ValueError:
                continue

    def _hhmm(value: Any) -> str | None:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return None
        return f"{num // 100:02d}:{num % 100:02d}"

    begin, end = _hhmm(store.get("strBeginTime")), _hhmm(store.get("strEndTime"))
    hours = f"{begin}~{end}" if begin and end else None
    ordered = sorted(holidays)
    return MartData(
        holidays=ordered,
        name=_clean(store.get("shopName")),
        tel=_clean(store.get("phone")),
        address=_clean(store.get("address")),
        business_hours=hours,
        day_off_text=", ".join(d.strftime("%m/%d") for d in ordered) or None,
        source="api",
    )


def parse_costco(payload: dict[str, Any], code: str) -> MartData:
    """Parse the costco.co.kr store API response for one store."""
    if code not in COSTCO_STORES:
        raise MartNotFound(f"Unknown Costco code {code}")
    api_name = COSTCO_STORES[code][0]
    stores = payload.get("stores") if isinstance(payload, dict) else None
    if not isinstance(stores, list):
        raise MartParseError("Costco API response has no stores list")
    store = next((s for s in stores if s.get("name") == api_name), None)
    if store is None:
        raise MartNotFound(f"Costco store {api_name} not in API response")

    opening = store.get("openingHours") or {}
    holidays: set[date] = set()
    for special in opening.get("specialDayOpeningList") or []:
        if not special.get("closed"):
            continue
        raw = special.get("date")
        if not raw:
            continue
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        holidays.add(moment.astimezone(KST).date() if moment.tzinfo else moment.date())

    hours = None
    for week_day in opening.get("weekDayOpeningList") or []:
        if week_day.get("closed"):
            continue
        open_h = (week_day.get("openingTime") or {}).get("formattedHour")
        close_h = (week_day.get("closingTime") or {}).get("formattedHour")
        if open_h and close_h:
            hours = f"{open_h} ~ {close_h}"
            break

    address = store.get("address") or {}
    ordered = sorted(holidays)
    return MartData(
        holidays=ordered,
        name=f"코스트코 {store.get('displayName') or COSTCO_STORES[code][1]}",
        tel=_clean(address.get("phone")),
        address=_clean(address.get("line1")),
        business_hours=hours,
        day_off_text=", ".join(d.strftime("%m/%d") for d in ordered) or None,
        source="api",
    )


def _nth_weekday(year: int, month: int, nth: int, weekday: int) -> date | None:
    days = [
        date(year, month, d)
        for d in range(1, calendar.monthrange(year, month)[1] + 1)
        if date(year, month, d).weekday() == weekday
    ]
    return days[nth - 1] if len(days) >= nth else None


def costco_fallback(code: str, today: date) -> MartData:
    """Compute Costco holidays from the static rule table (offline fallback)."""
    if code not in COSTCO_STORES:
        raise MartNotFound(f"Unknown Costco code {code}")
    _, label, rules = COSTCO_STORES[code]
    holidays: set[date] = set()
    year, month = today.year, today.month
    for _ in range(2):  # this month and next
        if month == 1:
            holidays.add(date(year, 1, 1))
        for nth, weekday in rules:
            computed = _nth_weekday(year, month, nth, weekday)
            if computed is not None:
                holidays.add(computed)
        month += 1
        if month == 13:
            year, month = year + 1, 1
    ordered = sorted(holidays)
    return MartData(
        holidays=ordered,
        name=f"코스트코 {label}",
        day_off_text=", ".join(d.strftime("%m/%d") for d in ordered),
        source="rule",
    )


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

_COSTCO_CACHE_TTL = 600  # seconds; several Costco entries share one download


class MartClient:
    """Fetch one store's holiday information."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        kind: str,
        code: str,
        costco_cache: dict[str, Any] | None = None,
    ) -> None:
        self._session = session
        self.kind = kind
        self.code = code
        self._costco_cache = costco_cache if costco_cache is not None else {}

    async def _request(
        self,
        method: str,
        url: str,
        *,
        as_json: bool = False,
        follow_redirects: bool = True,
        not_found_status: int | None = None,
    ) -> Any:
        try:
            # Shared per-host pacing/back-off with the rest of the kit.
            async with paced_request(
                self._session,
                method,
                url,
                expected_statuses=(not_found_status,) if not_found_status else (),
                headers={**_HEADERS, "Accept": "application/json"} if as_json else _HEADERS,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                allow_redirects=follow_redirects,
            ) as resp:
                if not follow_redirects and 300 <= resp.status < 400:
                    # E-mart redirects unknown branch ids to its store list.
                    raise MartNotFound(f"{url} redirected (HTTP {resp.status})")
                if not_found_status is not None and resp.status == not_found_status:
                    raise MartNotFound(f"HTTP {resp.status} from {url}")
                if resp.status >= 400:
                    raise MartConnectionError(f"HTTP {resp.status} from {url}")
                raw = await resp.read()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise MartConnectionError(f"{type(err).__name__}: {err}") from err

        text = raw.decode("utf-8", errors="replace")
        if "�" in text[:4000]:
            # Some legacy Korean pages are served as CP949.
            text = raw.decode("cp949", errors="replace")
        if not as_json:
            return text
        try:
            return json.loads(text)
        except ValueError as err:
            raise MartParseError(f"Invalid JSON from {url}") from err

    async def _costco_payload(self) -> dict[str, Any]:
        cached = self._costco_cache.get("payload")
        stamp = self._costco_cache.get("stamp", 0.0)
        if cached is not None and time.monotonic() - stamp < _COSTCO_CACHE_TTL:
            return cached
        lock: asyncio.Lock = self._costco_cache.setdefault("lock", asyncio.Lock())
        async with lock:
            cached = self._costco_cache.get("payload")
            stamp = self._costco_cache.get("stamp", 0.0)
            if cached is not None and time.monotonic() - stamp < _COSTCO_CACHE_TTL:
                return cached
            payload = await self._request("GET", COSTCO_URL, as_json=True)
            self._costco_cache["payload"] = payload
            self._costco_cache["stamp"] = time.monotonic()
            return payload

    async def async_fetch(self) -> MartData:
        """Fetch and parse the current holiday information."""
        today = today_kst()
        if self.kind == KIND_EMART:
            html = await self._request(
                "GET", EMART_URL.format(quote(self.code)), follow_redirects=False
            )
            return parse_emart(html, today)
        if self.kind == KIND_LOTTE:
            url = LOTTE_URL.format(quote(self.code))
            return parse_lotte(await self._request("POST", url), today)
        if self.kind == KIND_HOMEPLUS:
            # Homeplus answers HTTP 500 for an unknown storId.
            html = await self._request(
                "GET", HOMEPLUS_URL.format(quote(self.code)), not_found_status=500
            )
            return parse_homeplus(html, today)
        if self.kind == KIND_GS:
            payload = await self._request("GET", GS_URL.format(quote(self.code)), as_json=True)
            return parse_gs(payload, self.code)
        if self.kind == KIND_COSTCO:
            if self.code not in COSTCO_STORES:
                raise MartNotFound(f"Unknown Costco code {self.code}")
            try:
                return parse_costco(await self._costco_payload(), self.code)
            except (MartConnectionError, MartParseError, MartNotFound) as err:
                # The code is known (checked above), so a store missing from
                # the API response is an API change, not a wrong code.
                _LOGGER.warning(
                    "Costco store API unusable for %s (%s); using the built-in holiday rule",
                    self.code, err,
                )
                return costco_fallback(self.code, today)
        raise MartNotFound(f"Unknown mart kind {self.kind}")


def next_holiday(holidays: list[date], today: date) -> date | None:
    """Return the first holiday on or after ``today``."""
    return next((d for d in sorted(holidays) if d >= today), None)



__all__ = [
    "MartClient",
    "MartConnectionError",
    "MartData",
    "MartError",
    "MartNotFound",
    "MartParseError",
    "costco_fallback",
    "next_holiday",
    "parse_costco",
    "parse_emart",
    "parse_gs",
    "parse_homeplus",
    "parse_lotte",
    "parse_month_days",
    "today_kst",
]
