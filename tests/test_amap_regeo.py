import pytest
import requests

from mgx.photo_io import amap_regeo
from mgx.photo_io.amap_regeo import admin_to_address_dict, parse_regeocode_response, regeo_from_wgs84


SAMPLE = {
    "status": "1",
    "regeocode": {
        "formatted_address": "北京市朝阳区望京街道方恒国际中心B座",
        "addressComponent": {
            "city": [],
            "province": "北京市",
            "adcode": "110105",
            "district": "朝阳区",
            "towncode": "110105026000",
            "township": "望京街道",
            "streetNumber": {"street": "阜通东大街", "number": "6号"},
            "country": "中国",
            "building": {"name": "方恒国际中心B座"},
            "businessAreas": [{"name": "望京"}],
        },
        "aois": [{"name": "方恒国际中心B座", "id": "B000A7HFVV", "distance": "0"}],
        "pois": [{"name": "方恒国际中心B座"}],
    },
}

BEIJING = (39.99, 116.48)


def test_parse_regeocode_response_beijing():
    admin = parse_regeocode_response(SAMPLE)
    assert admin is not None
    assert admin["province"] == "北京市"
    assert admin["city"] == "北京市"
    assert admin["district"] == "朝阳区"
    assert admin["adcode"] == "110105"
    addr = admin_to_address_dict(admin)
    assert addr["address_full"].startswith("北京市朝阳区")
    assert addr["address_nearest_poi"] == "方恒国际中心B座"


class FakeResponse:
    def __init__(self, status_code=200, data=None):
        self.status_code = status_code
        self._data = data

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def _error(infocode: str) -> FakeResponse:
    return FakeResponse(data={"status": "0", "info": "ERR", "infocode": infocode})


@pytest.fixture
def fake_get(monkeypatch):
    monkeypatch.setenv("AMAP_WEB_KEY", "test-key")
    calls = []

    def install(*replies):
        queue = list(replies)

        def get(*args, **kwargs):
            calls.append(kwargs)
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(amap_regeo.requests, "get", get)
        return calls

    return install


def _regeo(lat_lon=BEIJING, **kwargs):
    sleeps = []
    return regeo_from_wgs84(*lat_lon, sleep=sleeps.append, **kwargs), sleeps


def test_rate_limit_retried_then_ok(fake_get):
    calls = fake_get(_error("10021"), _error("10021"), FakeResponse(data=SAMPLE))
    admin, sleeps = _regeo()
    assert admin["province"] == "北京市"
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]


def test_connection_error_retried(fake_get):
    calls = fake_get(requests.ConnectionError("boom"), FakeResponse(data=SAMPLE))
    admin, sleeps = _regeo()
    assert admin["province"] == "北京市"
    assert len(calls) == 2
    assert sleeps == [1.0]


def test_http_503_retried(fake_get):
    calls = fake_get(FakeResponse(status_code=503), FakeResponse(data=SAMPLE))
    admin, sleeps = _regeo()
    assert admin["province"] == "北京市"
    assert len(calls) == 2


def test_non_json_body_retried(fake_get):
    calls = fake_get(FakeResponse(data=requests.JSONDecodeError("x", "doc", 0)), FakeResponse(data=SAMPLE))
    admin, sleeps = _regeo()
    assert admin["province"] == "北京市"
    assert len(calls) == 2
    assert sleeps == [1.0]


def test_non_dict_json_returns_none(fake_get):
    calls = fake_get(FakeResponse(data=["not", "a", "dict"]))
    admin, sleeps = _regeo()
    assert admin is None
    assert len(calls) == 1
    assert sleeps == []


def test_http_403_not_retried(fake_get):
    calls = fake_get(FakeResponse(status_code=403))
    admin, sleeps = _regeo()
    assert admin is None
    assert len(calls) == 1
    assert sleeps == []


@pytest.mark.parametrize("infocode", ["10003", "10001"])
def test_definitive_error_not_retried(fake_get, infocode):
    calls = fake_get(_error(infocode))
    admin, sleeps = _regeo()
    assert admin is None
    assert len(calls) == 1
    assert sleeps == []


def test_valid_empty_result_not_retried(fake_get):
    empty = {"status": "1", "infocode": "10000", "regeocode": {"addressComponent": {"province": [], "city": []}}}
    calls = fake_get(FakeResponse(data=empty))
    admin, sleeps = _regeo()
    assert admin is None
    assert len(calls) == 1
    assert sleeps == []


def test_gives_up_after_ten_attempts(fake_get):
    calls = fake_get(*[_error("10004") for _ in range(10)])
    admin, sleeps = _regeo(max_wait=1000)
    assert admin is None
    assert len(calls) == 10
    assert sleeps == [1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_outside_china_skips_request(fake_get):
    calls = fake_get()
    admin, sleeps = _regeo((48.85, 2.35))
    assert admin is None
    assert calls == []
