"""Reverse geocoding chain for WGS84 EXIF GPS: Amap -> offline reverse_geocode, one admin schema."""

from __future__ import annotations

import re
import threading
import time
from typing import Callable

import reverse_geocode as rg

from mgx.photo_io.admin_schema import canonical_admin
from mgx.photo_io.amap_regeo import regeo_from_wgs84
from mgx.photo_io.geo_names import localize_admin

# rg.search lazily builds a process-wide KD-tree behind an unlocked singleton.
_OFFLINE_LOCK = threading.Lock()
_WARD_RE = re.compile(r"[- ]ku$", re.IGNORECASE)


def offline_regeo(lat: float, lon: float) -> dict | None:
    with _OFFLINE_LOCK:
        results = rg.search([(lat, lon)])
    if not results:
        return None
    hit = results[0]
    city, state, county, country = (hit.get(k) or "" for k in ("city", "state", "county", "country"))
    # Tokyo's special wards sit in `county`; align them like Amap municipalities (东京都/东京都/文京区).
    if state.lower() == "tokyo" and _WARD_RE.search(county):
        city_level, district = state, county
    else:
        city_level, district = county or city, city if county else ""
    return {
        "formatted_address": ", ".join(p for p in (county, state, city, country) if p),
        "country": country,
        "province": state,
        "city": city_level,
        "district": district,
    }


def reverse_geocode_wgs84(
    lat: float, lon: float, *, sleep: Callable[[float], None] = time.sleep
) -> dict | None:
    for source, lookup in (
        ("amap", lambda: regeo_from_wgs84(lat, lon, sleep=sleep)),
        ("reverse_geocode", lambda: offline_regeo(lat, lon)),
    ):
        admin = lookup()
        if admin:
            return canonical_admin(localize_admin(canonical_admin(admin, source)), source)
    return None
