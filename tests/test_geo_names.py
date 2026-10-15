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
KYOTO_ZH = {"country": "日本", "province": "京都府", "city": "京都市", "district": "岚山", "township": ""}
KYOTO_KEY = "v2|Japan|Kyoto|Kyōto Shi|Arashiyama|"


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
    assert out["name_en"] == {"country": "Japan", "province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama", "township": ""}
    assert out["source"] == "reverse_geocode"
    assert len(stub.prompts) == 1 and "Kyōto Shi" in stub.prompts[0]


def test_cache_shared_through_file(cache_file):
    localize_admin(KYOTO, invoke=Stub(KYOTO_ZH))
    assert json.loads(cache_file.read_text(encoding="utf-8")) == {KYOTO_KEY: KYOTO_ZH}
    out = localize_admin(KYOTO, invoke=lambda p: pytest.fail("cache miss"))
    assert out["city"] == "京都市"


def test_other_version_misses_cache(monkeypatch):
    localize_admin(KYOTO, invoke=Stub(KYOTO_ZH))
    monkeypatch.setattr(geo_names, "GEO_NAMES_VERSION", geo_names.GEO_NAMES_VERSION + 1)
    stub = Stub(KYOTO_ZH)
    localize_admin(KYOTO, invoke=stub)
    assert len(stub.prompts) == 1


def test_corrupt_cache_is_rewritten(cache_file):
    cache_file.parent.mkdir(parents=True)
    cache_file.write_text('{"v1|Japan', encoding="utf-8")
    assert localize_admin(KYOTO, invoke=Stub(KYOTO_ZH))["city"] == "京都市"
    assert json.loads(cache_file.read_text(encoding="utf-8")) == {KYOTO_KEY: KYOTO_ZH}
    assert not list(cache_file.parent.glob("*.tmp"))


def test_formatted_address_skips_repeated_level():
    sg = canonical_admin({"country": "Singapore", "city": "Singapore", "district": "Bukit Timah"}, "reverse_geocode")
    out = localize_admin(sg, invoke=Stub({"country": "新加坡", "province": "新加坡", "city": "新加坡", "district": "武吉知马", "township": ""}))
    assert out["formatted_address"] == "新加坡武吉知马"


def test_level_named_like_parent_reuses_parent_translation():
    tokyo = canonical_admin(
        {"country": "Japan", "province": "Tokyo", "city": "Tokyo", "district": "Bunkyō-ku", "township": "Yushima"},
        "reverse_geocode",
    )
    out = localize_admin(tokyo, invoke=Stub(
        {"country": "日本", "province": "东京都", "city": "东京", "district": "文京区", "township": "汤岛"}
    ))
    assert (out["province"], out["city"], out["formatted_address"]) == ("东京都", "东京都", "日本东京都文京区汤岛")


def test_prompt_keeps_each_name_on_its_level():
    stub = Stub(KYOTO_ZH)
    localize_admin(KYOTO, invoke=stub)
    assert "直辖市" not in stub.prompts[0] and "东京" not in stub.prompts[0]


def test_cache_used_without_api_key(monkeypatch):
    localize_admin(KYOTO, invoke=Stub(KYOTO_ZH))
    monkeypatch.delenv("DASHSCOPE_API_KEY")
    assert localize_admin(KYOTO, invoke=lambda p: pytest.fail("called"))["city"] == "京都市"


@pytest.mark.parametrize("reply", [
    None,
    ["日本"],
    {"country": "日本", "province": "京都府", "city": "京都市", "district": "岚山"},
    {**KYOTO_ZH, "district": ""},
    {**KYOTO_ZH, "city": "  "},
    {**KYOTO_ZH, "township": "嵯峨"},
])
def test_failed_reply_leaves_admin_and_cache_untouched(cache_file, reply):
    assert localize_admin(KYOTO, invoke=Stub(reply)) == KYOTO
    assert not cache_file.exists()


def test_reply_filling_empty_input_level_is_failure(cache_file):
    no_district = canonical_admin({"country": "Japan", "province": "Osaka", "city": "Ōsaka Shi"}, "reverse_geocode")
    assert localize_admin(no_district, invoke=Stub({"country": "日本", "province": "大阪府", "city": "大阪市", "district": "北区", "township": ""})) == no_district
    assert not cache_file.exists()


def test_no_api_key_skips_model(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY")
    assert localize_admin(KYOTO, invoke=lambda p: pytest.fail("called")) == KYOTO


def test_amap_admin_untouched():
    amap = canonical_admin({"province": "上海市", "city": "上海市", "district": "黄浦区"}, "amap")
    assert localize_admin(amap, invoke=lambda p: pytest.fail("called")) == amap


def _run_threads(targets):
    threads = [threading.Thread(target=t) for t in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in threads)


def test_concurrent_same_tuple(cache_file):
    stub = Stub(KYOTO_ZH, delay=0.05)
    results = []
    _run_threads([lambda: results.append(localize_admin(KYOTO, invoke=stub))] * 8)
    assert 1 <= len(stub.prompts) <= 8
    assert [r["city"] for r in results] == ["京都市"] * 8
    assert json.loads(cache_file.read_text(encoding="utf-8")) == {KYOTO_KEY: KYOTO_ZH}


def test_model_call_outside_lock(cache_file):
    barrier = threading.Barrier(2, timeout=5)
    osaka = canonical_admin({"country": "Japan", "province": "Osaka", "city": "Ōsaka Shi"}, "reverse_geocode")
    osaka_zh = {"country": "日本", "province": "大阪府", "city": "大阪市", "district": "", "township": ""}

    def invoke_for(reply):
        def invoke(prompt):
            barrier.wait()
            return reply
        return invoke

    results = {}
    _run_threads([
        lambda: results.update(kyoto=localize_admin(KYOTO, invoke=invoke_for(KYOTO_ZH))),
        lambda: results.update(osaka=localize_admin(osaka, invoke=invoke_for(osaka_zh))),
    ])
    assert (results["kyoto"]["city"], results["osaka"]["city"]) == ("京都市", "大阪市")
    assert set(json.loads(cache_file.read_text(encoding="utf-8"))) == {
        KYOTO_KEY, "v2|Japan|Osaka|Ōsaka Shi||",
    }
