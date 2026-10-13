"""EXIF time and address extraction (aligned with production photo_metadata)."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import exifread
from PIL import ExifTags, Image as PILImage

logger = logging.getLogger(__name__)


def _no_metadata_mode() -> bool:
    return str(os.getenv("NO_METADATA", "")).strip().lower() in {"1", "true", "yes", "on"}


def _ratio_to_float(value: Any) -> float | None:
    try:
        return float(value.num) / float(value.den)
    except (AttributeError, TypeError, ZeroDivisionError):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None


def _gps_from_exifread(tags: dict) -> tuple[float, float] | None:
    lat_ref = tags.get("GPS GPSLatitudeRef")
    lat = tags.get("GPS GPSLatitude")
    lon_ref = tags.get("GPS GPSLongitudeRef")
    lon = tags.get("GPS GPSLongitude")
    if not lat or not lon:
        return None
    lat_vals = [_ratio_to_float(v) for v in lat.values]
    lon_vals = [_ratio_to_float(v) for v in lon.values]
    if any(v is None for v in lat_vals + lon_vals):
        return None
    lat_f = lat_vals[0] + lat_vals[1] / 60 + lat_vals[2] / 3600
    lon_f = lon_vals[0] + lon_vals[1] / 60 + lon_vals[2] / 3600
    if lat_ref and str(lat_ref.values) in ("S", "s"):
        lat_f = -lat_f
    if lon_ref and str(lon_ref.values) in ("W", "w"):
        lon_f = -lon_f
    return lat_f, lon_f


def _time_from_pil_exif(path: Path) -> str | None:
    try:
        with PILImage.open(path) as img:
            exif = img.getexif()
            if not exif:
                return None
            tag_map = {ExifTags.Base(v).name: k for k, v in ExifTags.TAGS.items()}
            for key in ("DateTimeOriginal", "DateTime", "DateTimeDigitized"):
                tag_id = tag_map.get(key)
                if tag_id and tag_id in exif:
                    raw = exif.get(tag_id)
                    if raw:
                        dt = datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S")
                        return dt.isoformat()
    except (OSError, ValueError, KeyError):
        return None
    return None


def _address_from_gps(lat: float, lon: float) -> dict[str, str]:
    import reverse_geocode

    hits = reverse_geocode.search([(lat, lon)])
    if not hits:
        return {}
    hit = hits[0]
    parts = [hit.get("city"), hit.get("state"), hit.get("country")]
    address_full = ", ".join(p for p in parts if p)
    return {"address_full": address_full, "address_nearest_poi": address_full}


def extract_photo_metadata(path: Path) -> dict[str, str]:
    if _no_metadata_mode() or not path.is_file():
        return {}

    result: dict[str, str] = {}
    time_val = _time_from_pil_exif(path)
    if time_val:
        result["exif_time"] = time_val

    tags: dict = {}
    try:
        with path.open("rb") as fp:
            tags = exifread.process_file(fp, details=False)
    except Exception as exc:
        logger.warning("exifread failed for %s: %s", path, exc)

    gps = _gps_from_exifread(tags)
    if gps:
        addr = _address_from_gps(gps[0], gps[1])
        if addr.get("address_full"):
            result["address_full"] = addr["address_full"]
        if addr.get("address_nearest_poi"):
            result["address_nearest_poi"] = addr["address_nearest_poi"]

    return result
