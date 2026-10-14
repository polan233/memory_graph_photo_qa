import json
from unittest.mock import patch

import pytest
from exifread.heic import NoParser

from mgx.photo_io import geocode
from mgx.photo_io.admin_schema import ADMIN_KEYS
from mgx.photo_io.amap_regeo import parse_regeocode_response
from mgx.photo_io.exif_meta import extract_photo_metadata
from mgx.photo_io.geocode import reverse_geocode_wgs84

KYOTO = (35.0167, 135.7085)


@pytest.fixture
def no_amap(monkeypatch):
    monkeypatch.setattr(geocode, "regeo_from_wgs84", lambda *a, **k: None)


def test_admin_keys_match_amap_parser():
    amap = parse_regeocode_response({"status": "1", "regeocode": {"addressComponent": {"province": "北京市"}}})
    assert tuple(amap) == ADMIN_KEYS


def test_amap_hit_skips_offline(monkeypatch):
    amap = {key: "" for key in ADMIN_KEYS} | {"province": "北京市", "city": "北京市"}
    monkeypatch.setattr(geocode, "regeo_from_wgs84", lambda *a, **k: amap)
    monkeypatch.setattr(geocode.rg, "search", lambda *a, **k: pytest.fail("offline called"))
    admin = reverse_geocode_wgs84(39.99, 116.48)
    assert admin["source"] == "amap"
    assert admin["province"] == "北京市"


def test_offline_used_when_amap_misses(no_amap):
    admin = reverse_geocode_wgs84(*KYOTO)
    assert set(admin) == set(ADMIN_KEYS) | {"source"}
    assert admin["source"] == "reverse_geocode"
    assert admin["country"] == "Japan"
    assert admin["province"] == "Kyoto"
    assert admin["city"] == "Kyōto Shi"
    assert admin["district"] == "Arashiyama"
    assert admin["formatted_address"] == "Kyōto Shi, Kyoto, Arashiyama, Japan"


def test_exif_meta_kyoto_falls_back_to_offline(tmp_path, no_amap):
    photo = tmp_path / "kyoto.heic"
    photo.write_bytes(b"fake")
    with patch("mgx.photo_io.exif_meta.exifread.process_file", side_effect=NoParser("hdlr")):
        with patch("mgx.photo_io.exif_meta._time_from_pil_exif", return_value="2025-04-01T10:00:00"):
            with patch("mgx.photo_io.exif_meta._gps_from_pil", return_value=KYOTO):
                meta = extract_photo_metadata(photo)
    assert meta["address_full"] == "Kyōto Shi, Kyoto, Arashiyama, Japan"
    assert json.loads(meta["address_admin_json"])["source"] == "reverse_geocode"
