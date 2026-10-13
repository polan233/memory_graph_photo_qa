from mgx.vlm.extractor import EMPTY_SEMANTICS, normalize_objects, parse_semantics


def test_normalize_objects():
    assert normalize_objects(["杯", "杯", "a"] + [str(i) for i in range(30)])[:2] == ["杯", "a"]
    assert len(normalize_objects(["杯", "杯"] + [str(i) for i in range(30)])) <= 20


def test_normalize_objects_strips_and_skips_blank():
    assert normalize_objects([" 桌 ", "", "  ", None, "桌"]) == ["桌"]
    assert normalize_objects("not a list") == []


def test_parse_semantics_includes_objects():
    raw = '```json\n{"caption": "c", "activity": "a", "fuzzy_time": "t", "fuzzy_location": "l", "objects": ["杯", "杯", "桌"]}\n```'
    sem = parse_semantics(raw)
    assert sem.caption == "c"
    assert sem.objects == ["杯", "桌"]


def test_parse_semantics_failure_returns_empty():
    assert parse_semantics("not json") == EMPTY_SEMANTICS
    assert EMPTY_SEMANTICS.objects == []
