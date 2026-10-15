"""One administrative address schema for every geocoding source (stored in run.db `address_admin_json`).

Levels, coarse to fine:
  country   国家
  province  一级行政区（省/直辖市、州、都道府県）
  city      二级行政区（地级市、county、市区）
  district  三级行政区（区县、locality），code `adcode`
  township  乡镇街道，code `towncode`
  street    街道/路名
  place     建筑/AOI/POI 名（`building` > `aoi_name` > `poi_name`）
The other `ADMIN_KEYS` are detail fields; `source` names the geocoder. Names are Simplified Chinese
(offline names are localized by `mgx.photo_io.geo_names`; romanized when that fails).
Optional nested field:
  name_en   {country, province, city, district, township}: original romanized names from the offline source

Per-source mapping (`source` is `amap` | `reverse_geocode`):
  amap             native addressComponent (province/city/district/adcode/township/towncode/street/building/aoi/poi)
  reverse_geocode  country -> country, state -> province, county -> city, district empty, city (nearest
                   populated place) -> township; empty stays empty. Only special case, the 直辖市 analogue: when
                   state is Tokyo, city = state and district = county (23 wards and Tokyo-to cities), like Amap
                   上海市/上海市/黄浦区. So district is always an administrative ward and township the nearest
                   locality. No codes, street or place. Parent levels follow the nearest place, so they are approximate
"""

from __future__ import annotations

ADMIN_KEYS = (
    "formatted_address", "country", "province", "city", "citycode", "district", "adcode",
    "township", "towncode", "street", "street_number", "neighborhood", "building",
    "business_area", "poi_name", "aoi_name", "aoi_id",
)
ADMIN_LEVELS = ("country", "province", "city", "district", "township", "street", "place")
NAME_EN_KEYS = ("country", "province", "city", "district", "township")
PLACE_KEYS = ("building", "aoi_name", "poi_name")


def canonical_admin(raw: dict, source: str) -> dict:
    admin = {key: str(raw.get(key) or "").strip() for key in ADMIN_KEYS}
    if not admin["country"] and source == "amap":
        admin["country"] = "中国"
    if not admin["province"]:
        admin["province"] = admin["city"]
    admin["source"] = source
    if isinstance(raw.get("name_en"), dict):
        admin["name_en"] = {key: str(raw["name_en"].get(key) or "").strip() for key in NAME_EN_KEYS}
    return admin


def admin_place(admin: dict) -> str:
    return next((admin[k] for k in PLACE_KEYS if admin.get(k)), "")


def admin_address_text(admin: dict) -> str:
    if admin.get("formatted_address"):
        return admin["formatted_address"]
    levels = [admin.get(level, "") for level in ADMIN_LEVELS[:-1]] + [admin_place(admin)]
    return " ".join(v for v in levels if v)


def admin_address_texts(admin: dict) -> list[str]:
    """Distinct retrieval texts: country..township names, place, then the full address."""
    texts = [admin.get(level, "") for level in ADMIN_LEVELS[:5]] + [admin_place(admin), admin_address_text(admin)]
    return list(dict.fromkeys(t for t in texts if t))
