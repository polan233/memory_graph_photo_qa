"""Baidu reverse geocoding (WGS84 input) -> AddressAdmin with Amap's keys."""

from __future__ import annotations

import os
import time
from typing import Callable

import requests

from mgx.photo_io.amap_regeo import ADMIN_KEYS

BAIDU_REGEO_URL = "https://api.map.baidu.com/reverse_geocoding/v3/"
RETRY_STATUSES = frozenset({"1", "401"})


def parse_baidu_response(data: dict) -> dict | None:
    result = data.get("result") or {}
    comp = result.get("addressComponent") or {}
    pois = result.get("pois") or []
    admin = dict.fromkeys(ADMIN_KEYS, "")
    admin.update({
        "formatted_address": str(result.get("formatted_address") or "").strip(),
        "country": str(comp.get("country") or "").strip(),
        "province": str(comp.get("province") or "").strip(),
        "city": str(comp.get("city") or "").strip(),
        "district": str(comp.get("district") or "").strip(),
        "township": str(comp.get("town") or "").strip(),
        "street": str(comp.get("street") or "").strip(),
        "street_number": str(comp.get("street_number") or "").strip(),
        "poi_name": str((pois[0] or {}).get("name") or "").strip() if pois else "",
    })
    if not admin["province"] and not admin["city"]:
        return None
    return admin


def regeo_baidu(
    latitude: float,
    longitude: float,
    *,
    max_attempts: int = 10,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict | None:
    """Admin dict, or None; only network errors, HTTP 429/5xx and Baidu status 1/401 are retried."""
    ak = os.getenv("BAIDU_AK", "").strip()
    if not ak:
        return None
    params = {
        "ak": ak,
        "output": "json",
        "coordtype": "wgs84ll",
        "extensions_poi": "1",
        "location": f"{latitude},{longitude}",
    }
    for attempt in range(max_attempts):
        if attempt:
            sleep(min(base_delay * 2 ** (attempt - 1), max_delay))
        try:
            response = requests.get(BAIDU_REGEO_URL, params=params, timeout=15)
            if response.status_code == 429 or response.status_code >= 500:
                continue
            if response.status_code >= 400:
                return None
            data = response.json()
        except requests.RequestException:
            continue
        if not isinstance(data, dict):
            return None
        status = str(data.get("status"))
        if status in RETRY_STATUSES:
            continue
        return parse_baidu_response(data) if status == "0" else None
    return None
