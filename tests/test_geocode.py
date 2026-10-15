import json
from functools import partial
from unittest.mock import patch

import pytest
from exifread.heic import NoParser

from mgx.graph.address_similarity import admin_similarity
from mgx.photo_io import geo_names, geocode
from mgx.photo_io.admin_schema import ADMIN_KEYS
from mgx.photo_io.amap_regeo import parse_regeocode_response
from mgx.photo_io.exif_meta import extract_photo_metadata
from mgx.photo_io.geocode import reverse_geocode_wgs84

KYOTO = (35.0167, 135.7085)
KORAKU = {"city": "Kōraku", "state": "Tokyo", "county": "Bunkyō-ku", "country": "Japan"}
SHIBUYA = {"city": "Shibuya", "state": "Tokyo", "county": "Shibuya-ku", "country": "Japan"}
HACHIOJI = {"city": "Hachiōji", "state": "Tokyo", "county": "Hachiōji Shi", "country": "Japan"}
UMEDA = {"city": "Umeda", "state": "Osaka", "county": "Osaka-shi", "country": "Japan"}
ARASHIYAMA = {"city": "Arashiyama", "state": "Kyoto", "county": "Kyōto Shi", "country": "Japan"}


@pytest.fixture(autouse=True)
def isolated_geo_names(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setattr(geo_names, "cache_path", lambda: tmp_path / "geo_names_zh.json")


@pytest.fixture
def no_amap(monkeypatch):
    monkeypatch.setattr(geocode, "regeo_from_wgs84", lambda *a, **k: None)


def _offline_hit(monkeypatch, hit):
    monkeypatch.setattr(geocode.rg, "search", lambda coords: [hit])


def _model_reply(monkeypatch, reply):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    monkeypatch.setattr(geocode, "localize_admin", partial(geo_names.localize_admin, invoke=lambda p: reply))


def test_admin_keys_match_amap_parser():
    amap = parse_regeocode_response({"status": "1", "regeocode": {"addressComponent": {"province": "北京市"}}})
    assert tuple(amap) == ADMIN_KEYS


def test_amap_hit_skips_offline(monkeypatch):
    amap = {key: "" for key in ADMIN_KEYS} | {"province": "北京市", "city": "北京市"}
    monkeypatch.setattr(geocode, "regeo_from_wgs84", lambda *a, **k: amap)
    monkeypatch.setattr(geocode.rg, "search", lambda *a, **k: pytest.fail("offline called"))
    _model_reply(monkeypatch, {"country": "x", "province": "x", "city": "x", "district": "x", "township": "x"})
    admin = reverse_geocode_wgs84(39.99, 116.48)
    assert admin == {**amap, "country": "中国", "province": "北京市", "source": "amap"}


def test_offline_used_when_amap_misses(no_amap):
    admin = reverse_geocode_wgs84(*KYOTO)
    assert set(admin) == set(ADMIN_KEYS) | {"source"}
    assert admin["source"] == "reverse_geocode"
    assert admin["country"] == "Japan"
    assert admin["province"] == "Kyoto"
    assert admin["city"] == "Kyōto Shi"
    assert (admin["district"], admin["township"]) == ("", "Arashiyama")
    assert admin["formatted_address"] == "Kyōto Shi, Kyoto, Arashiyama, Japan"


def test_offline_localized_to_chinese(no_amap, monkeypatch):
    _model_reply(monkeypatch, {"country": "日本", "province": "京都府", "city": "京都市", "district": "", "township": "岚山"})
    admin = reverse_geocode_wgs84(*KYOTO)
    assert set(admin) == set(ADMIN_KEYS) | {"source", "name_en"}
    levels = tuple(admin[k] for k in ("country", "province", "city", "district", "township"))
    assert levels == ("日本", "京都府", "京都市", "", "岚山")
    assert admin["formatted_address"] == "日本京都府京都市岚山"
    assert admin["name_en"]["city"] == "Kyōto Shi" and admin["source"] == "reverse_geocode"


@pytest.mark.parametrize("hit, levels", [
    (KORAKU, ("Japan", "Tokyo", "Tokyo", "Bunkyō-ku", "Kōraku")),
    (HACHIOJI, ("Japan", "Tokyo", "Tokyo", "Hachiōji Shi", "Hachiōji")),
    (UMEDA, ("Japan", "Osaka", "Osaka-shi", "", "Umeda")),
    (ARASHIYAMA, ("Japan", "Kyoto", "Kyōto Shi", "", "Arashiyama")),
    ({"city": "Manhattan", "state": "New York", "county": "New York County", "country": "United States"},
     ("United States", "New York", "New York County", "", "Manhattan")),
    ({"city": "Paris", "state": "Île-de-France", "county": None, "country": "France"},
     ("France", "Île-de-France", "", "", "Paris")),
])
def test_offline_levels(monkeypatch, hit, levels):
    _offline_hit(monkeypatch, hit)
    raw = geocode.offline_regeo(35.7, 139.77)
    assert tuple(raw[k] for k in ("country", "province", "city", "district", "township")) == levels


def test_tokyo_ward_localized_with_township(no_amap, monkeypatch):
    _offline_hit(monkeypatch, KORAKU)
    _model_reply(monkeypatch, {"country": "日本", "province": "东京都", "city": "东京都", "district": "文京区", "township": "后乐"})
    admin = reverse_geocode_wgs84(35.7, 139.77)
    assert (admin["city"], admin["district"], admin["township"]) == ("东京都", "文京区", "后乐")
    assert admin["formatted_address"] == "日本东京都文京区后乐"
    assert admin["name_en"] == {
        "country": "Japan", "province": "Tokyo", "city": "Tokyo", "district": "Bunkyō-ku", "township": "Kōraku",
    }


@pytest.mark.parametrize("left, right, expected", [
    (KORAKU, SHIBUYA, (0.70, "city")),
    (KORAKU, HACHIOJI, (0.70, "city")),
    (KORAKU, {**KORAKU, "city": "Yushima"}, (0.85, "district")),
    (KORAKU, KORAKU, (0.90, "township")),
    (ARASHIYAMA, ARASHIYAMA, (0.90, "township")),
    (UMEDA, {**UMEDA, "city": "Namba"}, (0.70, "city")),
])
def test_offline_similarity(no_amap, monkeypatch, left, right, expected):
    admins = []
    for hit in (left, right):
        _offline_hit(monkeypatch, hit)
        admins.append(reverse_geocode_wgs84(35.7, 139.7))
    out = admin_similarity(*admins)
    assert (out["admin_sim"], out["match_level"]) == expected


def test_exif_meta_kyoto_falls_back_to_offline(tmp_path, no_amap):
    photo = tmp_path / "kyoto.heic"
    photo.write_bytes(b"fake")
    with patch("mgx.photo_io.exif_meta.exifread.process_file", side_effect=NoParser("hdlr")):
        with patch("mgx.photo_io.exif_meta._time_from_pil_exif", return_value="2025-04-01T10:00:00"):
            with patch("mgx.photo_io.exif_meta._gps_from_pil", return_value=KYOTO):
                meta = extract_photo_metadata(photo)
    assert meta["address_full"] == "Kyōto Shi, Kyoto, Arashiyama, Japan"
    assert json.loads(meta["address_admin_json"])["source"] == "reverse_geocode"
