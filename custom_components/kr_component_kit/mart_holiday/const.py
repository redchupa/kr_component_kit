"""Constants for the mart holiday module."""
from __future__ import annotations

from datetime import timedelta
from typing import Final

CONF_MART_KIND: Final = "mart_kind"
CONF_MART_CODE: Final = "mart_code"
CONF_NAME: Final = "name"

MART_SCAN_INTERVAL: Final = timedelta(hours=4)
# After a failed fetch (DNS not ready at boot, site hiccup) try again sooner.
MART_RETRY_INTERVAL: Final = timedelta(minutes=15)
REQUEST_TIMEOUT: Final = 30

KIND_EMART: Final = "e"
KIND_LOTTE: Final = "l"
KIND_HOMEPLUS: Final = "h"
KIND_COSTCO: Final = "c"
KIND_GS: Final = "g"

MART_KIND: Final[dict[str, str]] = {
    KIND_EMART: "이마트",
    KIND_LOTTE: "롯데마트",
    KIND_HOMEPLUS: "홈플러스",
    KIND_COSTCO: "코스트코",
    KIND_GS: "GS더프레시",
}

EMART_URL: Final = "https://emartapp.emart.com/branch/view.do?id={}"
LOTTE_URL: Final = (
    "http://company.lottemart.com/shop/shop_search_type.asp"
    "?schArea=&schType=01&schWord={}"
)
HOMEPLUS_URL: Final = "https://my.homeplus.co.kr/store/store_detail?storId={}"
COSTCO_URL: Final = (
    "https://www.costco.co.kr/rest/v2/korea/stores"
    "?fields=FULL&radius=3000000&returnAllStores=true&pageSize=100"
)
GS_URL: Final = (
    "https://www.gsretail.com/api/homepage/brand/storeSearch/selectGtfStores"
    "?shopCode={}"
)

# Costco: two-digit store code -> (store name on the costco.co.kr store API,
# Korean label, fallback rule).  The fallback rule is only used when the
# official store API cannot be reached: (nth week, weekday) pairs where
# weekday 0 = Monday ... 6 = Sunday.
_SUN_2_4: Final = ((2, 6), (4, 6))
COSTCO_STORES: Final[dict[str, tuple[str, str, tuple[tuple[int, int], ...]]]] = {
    "01": ("Daejeon", "대전점", _SUN_2_4),
    "02": ("Daegu", "대구점", ((2, 0), (4, 0))),
    "03": ("Sejong", "세종점", _SUN_2_4),
    "04": ("DaeguInnovationCity", "대구 혁신도시점", ((2, 0), (4, 0))),
    "05": ("Cheonan", "천안점", _SUN_2_4),
    "06": ("Busan", "부산점", _SUN_2_4),
    "07": ("Ulsan", "울산점", ((2, 2), (4, 6))),
    "08": ("Gongse", "공세점", _SUN_2_4),
    "09": ("Yangjae", "양재점", _SUN_2_4),
    "10": ("Gwangmyeong", "광명점", _SUN_2_4),
    "11": ("Hanam", "하남점", _SUN_2_4),
    "12": ("Songdo", "송도점", _SUN_2_4),
    "13": ("Yangpyung", "양평점", _SUN_2_4),
    "14": ("Sangbong", "상봉점", _SUN_2_4),
    "15": ("Ilsan", "일산점", ((2, 2), (4, 2))),
    "16": ("Euijeongbu", "의정부점", _SUN_2_4),
    "17": ("Gimhae", "김해점", _SUN_2_4),
    "18": ("Gocheok", "고척점", _SUN_2_4),
    "19": ("Cheongna", "청라점", _SUN_2_4),
    "20": ("Pyeongtaek", "평택점", _SUN_2_4),
}
