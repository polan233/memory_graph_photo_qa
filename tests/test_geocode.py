import json
from unittest.mock import patch

import pytest
from exifread.heic import NoParser

from mgx.photo_io import baidu_regeo, geocode
from mgx.photo_io.amap_regeo import ADMIN_KEYS, parse_regeocode_response
from mgx.photo_io.baidu_regeo import regeo_baidu
from mgx.photo_io.exif_meta import extract_photo_metadata
from mgx.photo_io.geocode import reverse_geocode_wgs84

KYOTO = (35.0167, 135.7085)
BAIDU_OK = {
    "status": 0,
    "result": {
        "formatted_address": "北京市朝阳区阜通东大街6号",
        "addressComponent": {
            "country": "中国",
            "province": "北京市",
            "city": "北京市",
            "district": "朝阳区",
            "town": "望京街道",
            "street": "阜通东大街",
            "street_number": "6号",
        },
        "pois": [{"name": "方恒国际中心"}, {"name": "望京SOHO"}],
    },
}


class FakeResponse:
    def __init__(self, status_code=200, data=None):
        self.status_code = status_code
        self._data = data

    def json(self):
        return self._data


@pytest.fixture
def baidu(monkeypatch):
    monkeypatch.setenv("BAIDU_AK", "test-ak")
    calls = []

    def install(*replies):
        queue = list(replies)

        def get(*args, **kwargs):
            calls.append(kwargs)
            return queue.pop(0)

        monkeypatch.setattr(baidu_regeo.requests, "get", get)
        return calls

    return install


@pytest.fixture
def no_amap(monkeypatch):
    monkeypatch.setattr(geocode, "regeo_from_wgs84", lambda *a, **k: None)


def test_admin_keys_match_amap_parser():
    amap = parse_regeocode_response({"status": "1", "regeocode": {"addressComponent": {"province": "北京市"}}})
    assert tuple(amap) == ADMIN_KEYS


def test_amap_hit_skips_other_sources(monkeypatch):
    amap = {key: "" for key in ADMIN_KEYS} | {"province": "北京市", "city": "北京市"}
    monkeypatch.setattr(geocode, "regeo_from_wgs84", lambda *a, **k: amap)
    monkeypatch.setattr(geocode, "regeo_baidu", lambda *a, **k: pytest.fail("baidu called"))
    monkeypatch.setattr(geocode.rg, "search", lambda *a, **k: pytest.fail("offline called"))
    admin = reverse_geocode_wgs84(39.99, 116.48)
    assert admin["source"] == "amap"
    assert admin["province"] == "北京市"


def test_offline_used_without_baidu_ak(monkeypatch, no_amap):
    monkeypatch.delenv("BAIDU_AK", raising=False)
    monkeypatch.setattr(baidu_regeo.requests, "get", lambda *a, **k: pytest.fail("baidu requested"))
    admin = reverse_geocode_wgs84(*KYOTO)
    assert set(admin) == set(ADMIN_KEYS) | {"source"}
    assert admin["source"] == "reverse_geocode"
    assert admin["country"] == "Japan"
    assert admin["province"] == "Kyoto"
    assert admin["city"] == "Kyōto Shi"
    assert admin["district"] == "Arashiyama"
    assert admin["formatted_address"] == "Kyōto Shi, Kyoto, Arashiyama, Japan"


def test_baidu_foreign_coords_falls_back_to_offline(baidu, no_amap):
    calls = baidu(FakeResponse(data={"status": 240, "message": "APP 服务被禁用"}))
    sleeps = []
    admin = reverse_geocode_wgs84(*KYOTO, sleep=sleeps.append)
    assert admin["source"] == "reverse_geocode"
    assert len(calls) == 1
    assert sleeps == []


def test_baidu_success_mapped(baidu, no_amap):
    calls = baidu(FakeResponse(data=BAIDU_OK))
    admin = reverse_geocode_wgs84(39.99, 116.48, sleep=lambda s: None)
    assert set(admin) == set(ADMIN_KEYS) | {"source"}
    assert admin["source"] == "baidu"
    assert admin["province"] == "北京市"
    assert admin["district"] == "朝阳区"
    assert admin["township"] == "望京街道"
    assert admin["street_number"] == "6号"
    assert admin["poi_name"] == "方恒国际中心"
    assert admin["formatted_address"] == "北京市朝阳区阜通东大街6号"
    assert calls[0]["params"]["coordtype"] == "wgs84ll"
    assert calls[0]["params"]["location"] == "39.99,116.48"


def test_baidu_concurrency_quota_retried(baidu):
    calls = baidu(FakeResponse(data={"status": 401}), FakeResponse(data=BAIDU_OK))
    sleeps = []
    admin = regeo_baidu(39.99, 116.48, sleep=sleeps.append)
    assert admin["province"] == "北京市"
    assert len(calls) == 2
    assert sleeps == [1.0]


def test_baidu_daily_quota_not_retried(baidu):
    calls = baidu(FakeResponse(data={"status": 302}))
    sleeps = []
    assert regeo_baidu(39.99, 116.48, sleep=sleeps.append) is None
    assert len(calls) == 1
    assert sleeps == []


def test_exif_meta_kyoto_falls_back_to_offline(tmp_path, monkeypatch, no_amap):
    monkeypatch.delenv("BAIDU_AK", raising=False)
    photo = tmp_path / "kyoto.heic"
    photo.write_bytes(b"fake")
    with patch("mgx.photo_io.exif_meta.exifread.process_file", side_effect=NoParser("hdlr")):
        with patch("mgx.photo_io.exif_meta._time_from_pil_exif", return_value="2025-04-01T10:00:00"):
            with patch("mgx.photo_io.exif_meta._gps_from_pil", return_value=KYOTO):
                meta = extract_photo_metadata(photo)
    assert meta["address_full"] == "Kyōto Shi, Kyoto, Arashiyama, Japan"
    assert json.loads(meta["address_admin_json"])["source"] == "reverse_geocode"
