from mgx.photo_io.amap_regeo import admin_to_address_dict, parse_regeocode_response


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
