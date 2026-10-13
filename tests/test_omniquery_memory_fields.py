from mgx.baseline.memories import info_to_memory, sort_memories


def test_memory_uses_exif_and_amap_not_vlm_time():
    info = {
        "caption": "合影",
        "objects": "学位服",
        "environment": "操场",
        "activity": "毕业",
        "emotion": "高兴",
        "all_text": "",
        "fuzzy_time": "白天",
        "fuzzy_location": "校园",
        "time": "1999-01-01T00:00:00",
        "address_full": "模型编造地址",
    }
    memory = info_to_memory(info, photo_id=16, exif_time="2022-01-25T19:14:42", address_full="云南省昆明市五华区")
    assert memory["memory_id"] == "16"
    assert memory["time"] == "2022-01-25T19:14:42"
    assert memory["address_full"] == "云南省昆明市五华区"
    assert memory["caption"] == "合影"
    assert memory["objects"] == "学位服"
    assert "theme_tag" not in memory
    assert memory["people"] == ""
    assert memory["note"] == ""
    assert set(memory) == {
        "memory_id", "time", "address_full", "fuzzy_time", "fuzzy_location",
        "caption", "note", "objects", "people", "environment", "activity",
        "emotion", "all_text",
    }


def test_missing_exif_sorts_last():
    memories = [
        {"memory_id": "2", "time": ""},
        {"memory_id": "1", "time": "2022-01-25T19:14:42"},
    ]
    ordered = sort_memories(memories)
    assert [m["memory_id"] for m in ordered] == ["1", "2"]
