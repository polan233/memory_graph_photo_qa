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

_HEIF_REGISTERED = False


def _ensure_heif() -> None:
    global _HEIF_REGISTERED
    if _HEIF_REGISTERED:
        return
    try:
        from pillow_heif import register_heif_opener

        register_heif_opener()
    except Exception:
        logger.debug("pillow_heif not available", exc_info=True)
    _HEIF_REGISTERED = True


def _no_metadata_mode() -> bool:
    return str(os.getenv("NO_METADATA", "")).strip().lower() in {"1", "true", "yes", "on"}


def _ratio_to_float(value: Any) -> float | None:
    try:
        return float(value.num) / float(value.den)
    except (AttributeError, TypeError, ZeroDivisionError):
        try:
            if isinstance(value, (tuple, list)) and len(value) == 2:
                return float(value[0]) / float(value[1])
            return float(value)
        except (TypeError, ValueError, ZeroDivisionError):
            return None


def _dms_to_deg(values: Any) -> float | None:
    """Convert EXIF DMS (degrees, minutes, seconds) to decimal degrees."""
    try:
        parts = list(values)
    except TypeError:
        return None
    if len(parts) < 3:
        return None
    d = _ratio_to_float(parts[0])
    m = _ratio_to_float(parts[1])
    s = _ratio_to_float(parts[2])
    if d is None or m is None or s is None:
        return None
    return d + m / 60.0 + s / 3600.0


def _gps_from_exifread(tags: dict) -> tuple[float, float] | None:
    lat_ref = tags.get("GPS GPSLatitudeRef")
    lat = tags.get("GPS GPSLatitude")
    lon_ref = tags.get("GPS GPSLongitudeRef")
    lon = tags.get("GPS GPSLongitude")
    if not lat or not lon:
        return None
    lat_vals = [_ratio_to_float(v) for v in lat.values]
    lon_vals = [_ratio_to_float(v) for v in lon.values]
    if any(v is None for v in lat_vals + lon_vals) or len(lat_vals) < 3 or len(lon_vals) < 3:
        return None
    lat_f = lat_vals[0] + lat_vals[1] / 60 + lat_vals[2] / 3600
    lon_f = lon_vals[0] + lon_vals[1] / 60 + lon_vals[2] / 3600
    if lat_ref and str(lat_ref.values) in ("S", "s"):
        lat_f = -lat_f
    if lon_ref and str(lon_ref.values) in ("W", "w"):
        lon_f = -lon_f
    return lat_f, lon_f


def _gps_from_pil(path: Path) -> tuple[float, float] | None:
    _ensure_heif()
    try:
        with PILImage.open(path) as img:
            exif = img.getexif()
            if not exif or not hasattr(exif, "get_ifd"):
                return None
            gps = exif.get_ifd(0x8825)  # GPSInfo
            if not gps:
                return None
            # GPS tag ids: 1=LatRef, 2=Lat, 3=LonRef, 4=Lon
            lat = _dms_to_deg(gps.get(2))
            lon = _dms_to_deg(gps.get(4))
            if lat is None or lon is None:
                return None
            lat_ref = str(gps.get(1) or "N").upper()
            lon_ref = str(gps.get(3) or "E").upper()
            if lat_ref == "S":
                lat = -lat
            if lon_ref == "W":
                lon = -lon
            return lat, lon
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _parse_exif_datetime(raw: Any) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S%z"):
        try:
            return datetime.strptime(text[:19], fmt[:19].replace("%z", "")).isoformat()
        except ValueError:
            continue
    return None


def _time_from_pil_exif(path: Path) -> str | None:
    _ensure_heif()
    try:
        with PILImage.open(path) as img:
            exif = img.getexif()
            if not exif:
                return None
            # Main IFD often has DateTime (306)
            for tag_id in (306, 36867, 36868):  # DateTime, DateTimeOriginal, DateTimeDigitized
                if tag_id in exif:
                    parsed = _parse_exif_datetime(exif.get(tag_id))
                    if parsed:
                        return parsed
            # Exif IFD
            if hasattr(exif, "get_ifd"):
                exif_ifd = exif.get_ifd(0x8769) or {}
                for tag_id in (36867, 36868, 306):
                    if tag_id in exif_ifd:
                        parsed = _parse_exif_datetime(exif_ifd.get(tag_id))
                        if parsed:
                            return parsed
            # Name lookup fallback
            name_to_id = {name: tid for tid, name in ExifTags.TAGS.items()}
            for key in ("DateTimeOriginal", "DateTime", "DateTimeDigitized"):
                tag_id = name_to_id.get(key)
                if tag_id and tag_id in exif:
                    parsed = _parse_exif_datetime(exif.get(tag_id))
                    if parsed:
                        return parsed
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def _time_from_exifread(tags: dict) -> str | None:
    for key in (
        "EXIF DateTimeOriginal",
        "EXIF DateTimeDigitized",
        "Image DateTime",
    ):
        tag = tags.get(key)
        if tag is None:
            continue
        parsed = _parse_exif_datetime(getattr(tag, "values", tag) if not hasattr(tag, "printable") else tag.printable)
        if parsed:
            return parsed
        parsed = _parse_exif_datetime(str(tag))
        if parsed:
            return parsed
    return None


def _address_from_gps(lat: float, lon: float) -> dict[str, str]:
    import reverse_geocode

    hits = reverse_geocode.search([(lat, lon)])
    if not hits:
        return {}
    hit = hits[0]
    parts = [hit.get("city"), hit.get("state"), hit.get("country")]
    address_full = ", ".join(p for p in parts if p)
    out = {"address_full": address_full, "address_nearest_poi": address_full}
    # Keep structured bits for graph payload consumers
    admin = {
        "country": hit.get("country") or "",
        "province": hit.get("state") or "",
        "city": hit.get("city") or "",
    }
    if any(admin.values()):
        import json

        out["address_admin_json"] = json.dumps(admin, ensure_ascii=False)
    out["gps_lat"] = str(lat)
    out["gps_lon"] = str(lon)
    return out


def extract_photo_metadata(path: Path) -> dict[str, str]:
    if _no_metadata_mode() or not path.is_file():
        return {}

    result: dict[str, str] = {}

    tags: dict = {}
    try:
        with path.open("rb") as fp:
            tags = exifread.process_file(fp, details=False)
    except Exception as exc:
        logger.warning("exifread failed for %s: %s", path, exc)

    time_val = _time_from_exifread(tags) or _time_from_pil_exif(path)
    if time_val:
        result["exif_time"] = time_val

    gps = _gps_from_exifread(tags) or _gps_from_pil(path)
    if gps:
        addr = _address_from_gps(gps[0], gps[1])
        result.update({k: v for k, v in addr.items() if v})

    return result
