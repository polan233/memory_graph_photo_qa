"""Amap (Gaode) reverse geocoding: WGS84 EXIF -> GCJ-02 -> regeo -> AddressAdmin."""

from __future__ import annotations

import math
import os
import time
from typing import Any, Callable

import requests

AMAP_REGEO_URL = "https://restapi.amap.com/v3/geocode/regeo"
RATE_LIMIT_INFOCODES = frozenset({"10004", "10014", "10019", "10020", "10021"})


def _first_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        if not value:
            return ""
        return _first_str(value[0])
    return str(value).strip()


def wgs84_to_gcj02(lat: float, lon: float) -> tuple[float, float]:
    if _out_of_china(lat, lon):
        return lat, lon
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * math.pi
    magic = math.sin(rad_lat)
    magic = 1 - 0.00669342162296594323 * magic * magic
    sqrt_magic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((6378245.0 * (1 - 0.00669342162296594323)) / (magic * sqrt_magic) * math.pi)
    dlon = (dlon * 180.0) / (6378245.0 / sqrt_magic * math.cos(rad_lat) * math.pi)
    return lat + dlat, lon + dlon


def _out_of_china(lat: float, lon: float) -> bool:
    return not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def parse_regeocode_response(data: dict) -> dict | None:
    if str(data.get("status")) != "1":
        return None
    regeocode = data.get("regeocode") or {}
    comp = regeocode.get("addressComponent") or {}
    province = _first_str(comp.get("province"))
    city = _first_str(comp.get("city"))
    if not city and province:
        city = province
    street_number = comp.get("streetNumber") or {}
    if isinstance(street_number, list):
        street_number = street_number[0] if street_number else {}
    neighborhood = comp.get("neighborhood") or {}
    if isinstance(neighborhood, list):
        neighborhood = neighborhood[0] if neighborhood else {}
    building = comp.get("building") or {}
    if isinstance(building, list):
        building = building[0] if building else {}
    business_areas = comp.get("businessAreas") or []
    business_area = ""
    if isinstance(business_areas, list) and business_areas:
        business_area = _first_str((business_areas[0] or {}).get("name"))

    aoi_name = ""
    aoi_id = ""
    aois = regeocode.get("aois") or []
    if isinstance(aois, list) and aois:
        best = aois[0]
        for item in aois:
            if str(item.get("distance", "999")) == "0":
                best = item
                break
        aoi_name = _first_str(best.get("name"))
        aoi_id = _first_str(best.get("id"))

    poi_name = ""
    pois = regeocode.get("pois") or []
    if isinstance(pois, list) and pois:
        poi_name = _first_str(pois[0].get("name"))

    admin = {
        "formatted_address": _first_str(regeocode.get("formatted_address")),
        "country": _first_str(comp.get("country")) or "中国",
        "province": province,
        "city": city,
        "citycode": _first_str(comp.get("citycode")),
        "district": _first_str(comp.get("district")),
        "adcode": _first_str(comp.get("adcode")),
        "township": _first_str(comp.get("township")),
        "towncode": _first_str(comp.get("towncode")),
        "street": _first_str(street_number.get("street")),
        "street_number": _first_str(street_number.get("number")),
        "neighborhood": _first_str(neighborhood.get("name")),
        "building": _first_str(building.get("name")),
        "business_area": business_area,
        "poi_name": poi_name,
        "aoi_name": aoi_name,
        "aoi_id": aoi_id,
    }
    if not admin["province"]:
        return None
    return admin


def regeo_from_wgs84(
    latitude: float,
    longitude: float,
    *,
    max_attempts: int = 10,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    max_wait: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict | None:
    """Admin dict, or None; only network errors, HTTP 429/5xx, non-JSON bodies and rate-limit infocodes are retried."""
    key = os.getenv("AMAP_WEB_KEY", "").strip()
    if not key or _out_of_china(float(latitude), float(longitude)):
        return None
    lat_gcj, lon_gcj = wgs84_to_gcj02(float(latitude), float(longitude))
    radius = int(os.getenv("AMAP_REGEO_RADIUS", "1000"))
    params = {
        "key": key,
        "location": f"{lon_gcj:.6f},{lat_gcj:.6f}",
        "extensions": "all",
        "radius": radius,
        "output": "JSON",
    }
    from mgx.concurrency import backoff_delay

    headers = {"User-Agent": "OmniQuery-AmapRegeo/1.0"}
    waited = 0.0
    for attempt in range(max_attempts):
        if attempt:
            delay = backoff_delay(
                attempt - 1, base_delay=base_delay, max_delay=max_delay, waited=waited, max_wait=max_wait
            )
            if delay is None:
                return None
            sleep(delay)
            waited += delay
        try:
            response = requests.get(AMAP_REGEO_URL, params=params, headers=headers, timeout=15)
            if response.status_code == 429 or response.status_code >= 500:
                continue
            if response.status_code >= 400:
                return None
            data = response.json()
        except requests.RequestException:
            continue
        if not isinstance(data, dict):
            return None
        if str(data.get("status")) != "1" and str(data.get("infocode")) in RATE_LIMIT_INFOCODES:
            continue
        return parse_regeocode_response(data)
    return None


def admin_to_address_dict(admin: dict) -> dict[str, str]:
    poi = admin.get("poi_name") or admin.get("building") or admin.get("aoi_name") or ""
    out: dict[str, str] = {}
    full = str(admin.get("formatted_address") or "").strip()
    if full:
        out["address_full"] = full
    if poi:
        out["address_nearest_poi"] = str(poi).strip()
    return out
