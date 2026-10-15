from mgx.photo_io.admin_schema import ADMIN_KEYS, admin_address_text, canonical_admin
from mgx.photo_io import geocode
from mgx.photo_io.amap_regeo import parse_regeocode_response

AMAP_RAW = {
    "status": "1",
    "regeocode": {
        "formatted_address": "上海市黄浦区南京东路街道南京东路100号",
        "addressComponent": {
            "country": "中国", "province": "上海市", "city": [], "district": "黄浦区", "adcode": "310101",
            "township": "南京东路街道", "towncode": "310101002000",
            "streetNumber": {"street": "南京东路", "number": "100号"},
        },
        "pois": [{"name": "永安百货"}],
    },
}

def test_canonical_admin_fills_keys_and_drops_unknown():
    admin = canonical_admin({"province": " 上海市 ", "foo": "bar", "adcode": 310101}, "amap")
    assert tuple(k for k in admin if k != "source") == ADMIN_KEYS
    assert admin["province"] == "上海市" and admin["adcode"] == "310101" and admin["street"] == ""
    assert "foo" not in admin and admin["source"] == "amap"


def test_country_default_only_for_amap():
    assert canonical_admin({"province": "上海市"}, "amap")["country"] == "中国"
    assert canonical_admin({"province": "Kyoto"}, "reverse_geocode")["country"] == ""


def test_province_from_city_when_empty():
    admin = canonical_admin({"city": "Singapore", "country": "Singapore"}, "reverse_geocode")
    assert admin["province"] == "Singapore" and admin["city"] == "Singapore"


def test_name_en_survives_canonicalization():
    name_en = {"country": "Japan", "province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama", "township": ""}
    admin = canonical_admin({"province": "京都府", "name_en": {**name_en, "foo": "bar"}}, "reverse_geocode")
    assert admin["name_en"] == name_en
    assert "name_en" not in canonical_admin({"province": "上海市"}, "amap")


def test_amap_levels():
    admin = canonical_admin(parse_regeocode_response(AMAP_RAW), "amap")
    assert [admin[k] for k in ("country", "province", "city", "district", "adcode", "township", "towncode", "street")] == [
        "中国", "上海市", "上海市", "黄浦区", "310101", "南京东路街道", "310101002000", "南京东路",
    ]
    assert admin["poi_name"] == "永安百货"


def test_offline_levels(monkeypatch):
    hit = {"city": "Arashiyama", "state": "Kyoto", "county": "Kyōto Shi", "country": "Japan"}
    monkeypatch.setattr(geocode.rg, "search", lambda coords: [hit])
    admin = canonical_admin(geocode.offline_regeo(35.0, 135.7), "reverse_geocode")
    assert tuple(admin[k] for k in ("country", "province", "city", "district", "township")) == (
        "Japan", "Kyoto", "Kyōto Shi", "", "Arashiyama",
    )


def test_offline_without_county_leaves_city_empty(monkeypatch):
    monkeypatch.setattr(geocode.rg, "search", lambda coords: [{"city": "Nice", "state": "Provence", "county": "", "country": "France"}])
    admin = canonical_admin(geocode.offline_regeo(43.7, 7.3), "reverse_geocode")
    assert (admin["province"], admin["city"], admin["district"], admin["township"]) == ("Provence", "", "", "Nice")


def test_address_text_formatted_or_joined_levels():
    assert admin_address_text(canonical_admin({"formatted_address": "上海市黄浦区", "province": "上海市"}, "amap")) == "上海市黄浦区"
    admin = canonical_admin({"province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama", "country": "Japan"}, "reverse_geocode")
    assert admin_address_text(admin) == "Japan Kyoto Kyōto Shi Arashiyama"
    assert admin_address_text({}) == ""
