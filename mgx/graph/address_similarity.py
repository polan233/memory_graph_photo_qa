"""Administrative-hierarchy similarity on the canonical admin schema (`mgx.photo_io.admin_schema`)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

from mgx.photo_io.admin_schema import admin_place

DEFAULT_WEIGHTS: dict[str, float] = {
    "country": 0.25,
    "province": 0.5,
    "city": 0.70,
    "district": 0.85,
    "township": 0.90,
    "street": 0.95,
    "place": 1.0,
}


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "").strip().lower())


def _weight(level: str) -> float:
    raw = os.getenv(f"EXPLORER_ADMIN_WEIGHT_{level.upper()}", "")
    return float(raw) if raw.strip() else DEFAULT_WEIGHTS[level]


@dataclass
class AdminLevels:
    country: str = ""
    province: str = ""
    city: str = ""
    district: str = ""
    adcode: str = ""
    township: str = ""
    towncode: str = ""
    street: str = ""
    place: str = ""


def normalize_admin(admin: dict | None) -> AdminLevels | None:
    """None when the admin has no province, i.e. no usable hierarchy."""
    if not admin:
        return None
    province = _norm(admin.get("province"))
    if not province:
        return None
    return AdminLevels(
        country=_norm(admin.get("country")),
        province=province,
        city=_norm(admin.get("city")) or province,
        district=_norm(admin.get("district")),
        adcode=_norm(admin.get("adcode")),
        township=_norm(admin.get("township")),
        towncode=_norm(admin.get("towncode")),
        street=_norm(admin.get("street")),
        place=_norm(admin_place(admin)),
    )


def _same_district(a: AdminLevels, b: AdminLevels) -> bool:
    if a.adcode and b.adcode and a.adcode == b.adcode:
        return True
    return bool(a.district and b.district and a.district == b.district)


def _same_township(a: AdminLevels, b: AdminLevels) -> bool:
    if a.towncode and b.towncode and a.towncode == b.towncode:
        return True
    return bool(a.township and b.township and a.township == b.township)


_CODES = {"district": "adcode", "township": "towncode"}


def _blank(a: AdminLevels, level: str) -> bool:
    return not (getattr(a, level) or getattr(a, _CODES.get(level, level)))


def admin_similarity(left: dict | None, right: dict | None) -> dict | None:
    la, rb = normalize_admin(left), normalize_admin(right)
    if la is None or rb is None:
        return None
    if la.country != rb.country:
        return {"admin_sim": 0.0, "match_level": "country", "matched_field": "country", "mismatch": True}

    checks = [
        ("province", la.province == rb.province),
        ("city", la.city == rb.city),
        ("district", _same_district(la, rb)),
        ("township", _same_township(la, rb)),
        ("street", bool(la.street and rb.street and la.street == rb.street)),
        ("place", bool(la.place and rb.place and la.place == rb.place)),
    ]
    finest_level = "country"
    for level, ok in checks:
        # Offline admins outside Tokyo have no district; a level missing on both sides does not end the match.
        if _blank(la, level) and _blank(rb, level):
            continue
        if not ok:
            break
        finest_level = level

    matched_field = finest_level
    if finest_level == "district":
        matched_field = "adcode" if la.adcode and la.adcode == rb.adcode else "district"
    elif finest_level == "township":
        matched_field = "towncode" if la.towncode and la.towncode == rb.towncode else "township"
    elif finest_level == "place":
        matched_field = "building/aoi/poi"

    return {
        "admin_sim": _weight(finest_level),
        "match_level": finest_level,
        "matched_field": matched_field,
        "city": la.city or rb.city,
        "district": la.district or rb.district,
        "adcode": la.adcode or rb.adcode,
    }
