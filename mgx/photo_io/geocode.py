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
    levels = (state, county, city, "")
    # Japanese wards (Bunkyō-ku, Chūō Ku) sit in `county`; shift one level down so wards of one prefecture share a city.
    if _WARD_RE.search(county):
        levels = (state, state, county, city)
    return {
        "formatted_address": ", ".join(p for p in (county, state, city, country) if p),
        "country": country,
        **dict(zip(("province", "city", "district", "township"), levels)),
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
