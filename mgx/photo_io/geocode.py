"""Reverse geocoding chain for WGS84 EXIF GPS: Amap -> Baidu -> offline reverse_geocode."""

from __future__ import annotations

import threading
import time
from typing import Callable

import reverse_geocode as rg

from mgx.photo_io.amap_regeo import ADMIN_KEYS, regeo_from_wgs84
from mgx.photo_io.baidu_regeo import regeo_baidu

# rg.search lazily builds a process-wide KD-tree behind an unlocked singleton.
_OFFLINE_LOCK = threading.Lock()


def offline_regeo(lat: float, lon: float) -> dict | None:
    with _OFFLINE_LOCK:
        results = rg.search([(lat, lon)])
    if not results:
        return None
    hit = results[0]
    city, state, county, country = (hit.get(k) or "" for k in ("city", "state", "county", "country"))
    admin = dict.fromkeys(ADMIN_KEYS, "")
    admin.update({
        "formatted_address": ", ".join(p for p in (county, state, city, country) if p),
        "country": country,
        "province": state,
        "city": county or city,
        "district": city if county else "",
    })
    return admin


def reverse_geocode_wgs84(
    lat: float, lon: float, *, sleep: Callable[[float], None] = time.sleep
) -> dict | None:
    for source, lookup in (
        ("amap", lambda: regeo_from_wgs84(lat, lon, sleep=sleep)),
        ("baidu", lambda: regeo_baidu(lat, lon, sleep=sleep)),
        ("reverse_geocode", lambda: offline_regeo(lat, lon)),
    ):
        admin = lookup()
        if admin:
            return {**admin, "source": source}
    return None
