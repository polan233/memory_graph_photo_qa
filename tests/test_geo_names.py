import json
import threading
import time

import pytest

from mgx.photo_io import geo_names
from mgx.photo_io.admin_schema import canonical_admin
from mgx.photo_io.geo_names import localize_admin

KYOTO = canonical_admin(
    {"formatted_address": "Kyōto Shi, Kyoto, Arashiyama, Japan", "country": "Japan",
     "province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama"},
    "reverse_geocode",
)
KYOTO_ZH = {"country": "日本", "province": "京都府", "city": "京都市", "district": "岚山"}


class Stub:
    def __init__(self, reply, delay=0.0):
        self.reply, self.delay, self.prompts = reply, delay, []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        time.sleep(self.delay)
        return self.reply


@pytest.fixture(autouse=True)
def cache_file(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    path = tmp_path / "cache" / "geo_names_zh.json"
    monkeypatch.setattr(geo_names, "cache_path", lambda: path)
    return path


def test_translates_names_and_keeps_romanized():
    stub = Stub(KYOTO_ZH)
    out = localize_admin(KYOTO, invoke=stub)
    assert {k: out[k] for k in KYOTO_ZH} == KYOTO_ZH
    assert out["formatted_address"] == "日本京都府京都市岚山"
    assert out["name_en"] == {"country": "Japan", "province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama"}
    assert out["source"] == "reverse_geocode"
    assert len(stub.prompts) == 1 and "Kyōto Shi" in stub.prompts[0]


def test_cache_shared_through_file(cache_file):
    localize_admin(KYOTO, invoke=Stub(KYOTO_ZH))
    assert json.loads(cache_file.read_text(encoding="utf-8")) == {"Japan|Kyoto|Kyōto Shi|Arashiyama": KYOTO_ZH}
    out = localize_admin(KYOTO, invoke=lambda p: pytest.fail("cache miss"))
    assert out["city"] == "京都市"


def test_cache_used_without_api_key(monkeypatch):
    localize_admin(KYOTO, invoke=Stub(KYOTO_ZH))
    monkeypatch.delenv("DASHSCOPE_API_KEY")
    assert localize_admin(KYOTO, invoke=lambda p: pytest.fail("called"))["city"] == "京都市"


@pytest.mark.parametrize("reply", [None, {"country": "日本", "province": "京都府", "city": "京都市"}, ["日本"]])
def test_failed_reply_leaves_admin_and_cache_untouched(cache_file, reply):
    assert localize_admin(KYOTO, invoke=Stub(reply)) == KYOTO
    assert not cache_file.exists()


def test_no_api_key_skips_model(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY")
    assert localize_admin(KYOTO, invoke=lambda p: pytest.fail("called")) == KYOTO


def test_amap_admin_untouched():
    amap = canonical_admin({"province": "上海市", "city": "上海市", "district": "黄浦区"}, "amap")
    assert localize_admin(amap, invoke=lambda p: pytest.fail("called")) == amap


def test_concurrent_same_tuple_calls_model_once(cache_file):
    stub = Stub(KYOTO_ZH, delay=0.05)
    results = []
    threads = [threading.Thread(target=lambda: results.append(localize_admin(KYOTO, invoke=stub))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(stub.prompts) == 1
    assert [r["city"] for r in results] == ["京都市"] * 8
    assert json.loads(cache_file.read_text(encoding="utf-8"))
