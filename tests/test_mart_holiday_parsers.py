"""Mart holiday parser tests against saved live responses (captured 2026-12-04)."""
import json
from datetime import date
from pathlib import Path

import pytest

from custom_components.kr_component_kit.mart_holiday.api import (
    MartNotFound,
    costco_fallback,
    infer_date,
    next_holiday,
    parse_costco,
    parse_emart,
    parse_gs,
    parse_homeplus,
    parse_lotte,
    parse_month_days,
)

FIXTURES = Path(__file__).parent / "fixtures" / "mart_holiday"


def load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


TODAY = date(2026, 12, 4)


def test_emart():
    data = parse_emart(load_fixture("emart_1112.html"), TODAY)
    assert data.holidays == [
        date(2026, 12, 13),
        date(2026, 12, 27),
        date(2027, 1, 10),
        date(2027, 1, 24),
    ]
    assert data.name == "이마트 광명소하점"
    assert data.business_hours.startswith("10:00~23:00")


def test_emart_invalid_is_not_found():
    with pytest.raises(MartNotFound):
        parse_emart(load_fixture("emart_invalid.html"), TODAY)


def test_homeplus():
    data = parse_homeplus(load_fixture("homeplus_0592.html"), TODAY)
    assert data.holidays == [date(2026, 12, 13), date(2026, 12, 27)]
    assert data.tel == "032-870-8000"
    assert data.business_hours == "10:00~22:00"
    assert data.address == "인천광역시 남동구 경원대로 971"
    assert not data.store_closed
    assert not data.temporarily_closed


def test_homeplus_closed_store():
    data = parse_homeplus(load_fixture("homeplus_584_closed.html"), TODAY)
    assert data.store_closed
    assert data.holidays == []
    assert data.tel == "032-650-8000"
    assert data.address == "경기도 부천시 원미구 길주로 118"


def test_lotte():
    data = parse_lotte(load_fixture("lotte_siheung.html"), TODAY)
    assert data.holidays == [date(2026, 12, 13), date(2026, 12, 27)]
    assert data.tel == "031 435 7500"
    assert data.address == "경기 시흥시 비둘기공원로"
    assert data.business_hours == "10:00~23:00"


def test_lotte_unknown_store():
    with pytest.raises(MartNotFound):
        parse_lotte(load_fixture("lotte_none.html"), TODAY)


def test_gs():
    data = parse_gs(json.loads(load_fixture("gs_13326.json")), "13326")
    assert data.holidays == [date(2026, 12, 13), date(2026, 12, 27)]
    assert data.business_hours == "10:00~23:00"
    assert data.name == "시흥은계점"
    with pytest.raises(MartNotFound):
        parse_gs(json.loads(load_fixture("gs_13326.json")), "99999")


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("10", [date(2026, 12, 13), date(2026, 12, 27)]),  # Gwangmyeong, Sundays
        ("02", [date(2026, 12, 14), date(2026, 12, 28)]),  # Daegu, Mondays
        ("15", [date(2026, 12, 9), date(2026, 12, 23)]),  # Ilsan, Wednesdays
        ("07", [date(2026, 12, 9), date(2026, 12, 27)]),  # Ulsan, Wed + Sun
    ],
)
def test_costco_api_matches_fallback_rule(code, expected):
    payload = json.loads(load_fixture("costco_stores.json"))
    assert parse_costco(payload, code).holidays == expected
    fallback = [d for d in costco_fallback(code, TODAY).holidays if d.month == 12]
    assert fallback == expected


def test_costco_unknown_code():
    with pytest.raises(MartNotFound):
        parse_costco(json.loads(load_fixture("costco_stores.json")), "99")


def test_costco_fallback_new_year():
    assert date(2027, 1, 1) in costco_fallback("10", TODAY).holidays


@pytest.mark.parametrize(
    ("today", "month", "day", "expected"),
    [
        (date(2026, 12, 20), 1, 10, date(2027, 1, 10)),
        (date(2027, 1, 3), 12, 27, date(2026, 12, 27)),
        (date(2026, 6, 1), 6, 14, date(2026, 6, 14)),
        (date(2027, 1, 3), 2, 29, None),  # 2027 is not a leap year
    ],
)
def test_infer_date(today, month, day, expected):
    result = infer_date(month, day, today)
    if expected is None:
        assert result is None or result.year == 2028
    else:
        assert result == expected


def test_month_day_formats():
    text = "12/13(일), 12월 27일, 1.10"
    assert parse_month_days(text, TODAY) == [
        date(2026, 12, 13),
        date(2026, 12, 27),
        date(2027, 1, 10),
    ]
    assert parse_month_days("10:00~23:00", TODAY) == []
    # A full date's year must not be read as a month.
    assert parse_month_days("2026.12.13, 2026.12.27", TODAY) == [
        date(2026, 12, 13),
        date(2026, 12, 27),
    ]


def test_next_holiday():
    days = [date(2026, 12, 13), date(2026, 12, 27)]
    assert next_holiday(days, date(2026, 12, 13)) == date(2026, 12, 13)
    assert next_holiday(days, date(2026, 12, 14)) == date(2026, 12, 27)
    assert next_holiday(days, date(2026, 12, 28)) is None
