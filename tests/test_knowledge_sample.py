from datetime import datetime

import pytest

from mgx.study import store
from mgx.study.knowledge_sample import (
    allocate_layer_quotas,
    cited_knowledge_ids,
    iso_time,
    largest_remainder_quotas,
    median_datetime,
    parse_exif_time,
    representative_faces,
    sample_knowledge,
    spill_excess_quotas,
)
from knowledge_factory import fill_omnis, fill_patterns, hours, write_run


def _ids(result, source=None):
    rows = result["items"]
    if source is not None:
        rows = [row for row in rows if row["source"] == source]
    return [row["knowledge_id"] for row in rows]


def _counts(result):
    return {row["subtype"]: (row["pool"], row["selected"]) for row in result["pattern"]}


def test_representative_faces_keeps_largest_per_photo_then_top_four():
    units = [
        {"unit_id": 1, "photo_id": 1, "bbox": [0, 0, 2, 5]},
        {"unit_id": 2, "photo_id": 1, "bbox": [0, 0, 10, 3]},
        {"unit_id": 3, "photo_id": 2, "bbox": [0, 0, 1, 1]},
        {"unit_id": 4, "photo_id": 3, "bbox": [0, 0, 1, 1]},
        {"unit_id": 5, "photo_id": 4, "bbox": [0, 0, 1, 1]},
        {"unit_id": 6, "photo_id": 5, "bbox": [0, 0, 1, 1]},
    ]
    picked = representative_faces(units)
    assert [unit["unit_id"] for unit in picked] == [2, 3, 4, 5]
    assert len(representative_faces(units[:3])) == 2


def test_layer_quotas_use_largest_remainder_and_spill():
    assert largest_remainder_quotas([50, 50], 4) == [2, 2]
    assert largest_remainder_quotas([1, 1, 1, 1, 1], 2) == [1, 1, 0, 0, 0]
    assert allocate_layer_quotas([487, 487, 487, 486, 561], 12) == [3, 2, 2, 2, 3]
    assert spill_excess_quotas([2, 10, 10], [5, 1, 1]) == [2, 3, 2]
    assert spill_excess_quotas([1, 1], [4, 4]) == [1, 1]


def test_median_and_exif_parse():
    start = datetime(2024, 1, 1, 0, 0, 0)
    later = datetime(2024, 1, 1, 2, 0, 0)
    assert median_datetime([later, start]) == datetime(2024, 1, 1, 1, 0, 0)
    assert parse_exif_time("2024:01:02 03:04:05") == datetime(2024, 1, 2, 3, 4, 5)
    assert parse_exif_time("2024-01-02T03:04:05Z") == datetime(2024, 1, 2, 3, 4, 5)
    assert parse_exif_time("not-a-time") is None


def test_pattern_quota_backfill_and_empty_text(tmp_path):
    patterns = fill_patterns({"stable": 2, "contextual": 10, "evolving": 1, "extra": 6})
    patterns.append({"id": "blank", "source": "stable", "summary": "  \n"})
    write_run(tmp_path, patterns=patterns, omnis=fill_omnis(12), photos=hours(12))
    result = sample_knowledge("rknow1", participant_id="P01", seed=3, data_root=tmp_path)
    counts = _counts(result)
    assert counts["stable"] == (2, 2)
    assert counts["evolving"] == (1, 1)
    assert counts["contextual"] == (10, 9)
    assert counts["other"] == (6, 0)
    assert "blank" not in _ids(result)
    assert len(result["items"]) == 24


def test_other_source_fills_when_the_three_types_are_short(tmp_path):
    patterns = fill_patterns({"stable": 2, "contextual": 2, "evolving": 2, "extra": 8})
    write_run(tmp_path, patterns=patterns, omnis=fill_omnis(12), photos=hours(12))
    result = sample_knowledge("rknow1", participant_id="P01", seed=1, data_root=tmp_path)
    counts = _counts(result)
    assert counts["stable"][1] == 2
    assert counts["contextual"][1] == 2
    assert counts["evolving"][1] == 2
    assert counts["other"] == (8, 6)
    assert sum(row["selected"] for row in result["pattern"]) == 12


def test_quartiles_take_three_from_each_rank_band(tmp_path):
    photos = hours(13)
    photos[1] = "2024:01:01 00:00:00"
    omnis = fill_omnis(12)
    omnis.append({"id": "om-dup", "summary": "用户去了两次同一处", "memory_ids": ["1", "1"]})
    omnis.append({"id": "om-none", "summary": "用户没有时间", "memory_ids": ["99"]})
    write_run(tmp_path, patterns=fill_patterns({"stable": 4, "contextual": 4, "evolving": 4}), omnis=omnis, photos=photos)
    result = sample_knowledge("rknow1", participant_id="P01", seed=5, data_root=tmp_path)
    omni = [row for row in result["items"] if row["source"] == "omniquery"]
    assert "om-none" in _ids(result)
    assert result["omniquery_without_time"] == 1
    assert result["sampler"] == "v2"
    bounds = result["quartile_bounds"]
    assert [row["quartile"] for row in bounds] == [1, 2, 3, 4, "none"]
    assert [row["size"] for row in bounds] == [4, 3, 3, 3, 1]
    assert [row["selected"] for row in bounds] == [3, 3, 3, 2, 1]
    assert bounds[4]["start_time"] is None and bounds[4]["end_time"] is None
    none_item = next(row for row in omni if row["knowledge_id"] == "om-none")
    assert none_item["time_quartile"] == "none" and none_item["median_time"] is None
    assert bounds[0]["start_time"] == "2024-01-01T00:00:00"
    assert bounds[0]["end_time"] == "2024-01-01T02:00:00"
    assert bounds[3]["start_time"] == "2024-01-01T09:00:00"
    assert bounds[3]["end_time"] == "2024-01-01T11:00:00"
    missing = {"om-dup", "om-1", "om-2", "om-3"} - set(_ids(result, "omniquery"))
    assert len(missing) == 1
    assert iso_time(datetime(2024, 1, 1)) == "2024-01-01T00:00:00"


def test_untimed_layer_gets_a_proportional_share(tmp_path):
    omnis = fill_omnis(8)
    omnis.extend(
        {"id": f"bare-{index}", "summary": f"没有时间的第{index}句", "memory_ids": ["99"]}
        for index in range(8)
    )
    write_run(
        tmp_path,
        patterns=fill_patterns({"stable": 4, "contextual": 4, "evolving": 4}),
        omnis=omnis,
        photos=hours(8),
    )
    result = sample_knowledge("rknow1", participant_id="P01", seed=2, data_root=tmp_path)
    bounds = result["quartile_bounds"]
    assert [row["size"] for row in bounds] == [2, 2, 2, 2, 8]
    assert [row["selected"] for row in bounds] == [2, 2, 1, 1, 6]
    assert sum(row["time_quartile"] == "none" for row in result["items"]) == 6


def test_short_pools_raise(tmp_path):
    write_run(
        tmp_path,
        patterns=fill_patterns({"stable": 3, "contextual": 3, "evolving": 3}),
        omnis=fill_omnis(12),
        photos=hours(12),
    )
    with pytest.raises(ValueError, match="pattern"):
        sample_knowledge("rknow1", participant_id="P01", seed=1, data_root=tmp_path)
    write_run(
        tmp_path,
        patterns=fill_patterns({"stable": 4, "contextual": 4, "evolving": 4}),
        omnis=fill_omnis(11),
        photos=hours(11),
        run_id="rknow2",
    )
    with pytest.raises(ValueError, match="omniquery"):
        sample_knowledge("rknow2", participant_id="P01", seed=1, data_root=tmp_path)


def test_seed_is_reproducible_and_changes_order(tmp_path):
    write_run(
        tmp_path,
        patterns=fill_patterns({"stable": 4, "contextual": 4, "evolving": 4}),
        omnis=fill_omnis(12),
        photos=hours(12),
    )
    first = sample_knowledge("rknow1", participant_id="P01", seed=1, data_root=tmp_path)
    again = sample_knowledge("rknow1", participant_id="P01", seed=1, data_root=tmp_path)
    other = sample_knowledge("rknow1", participant_id="P01", seed=2, data_root=tmp_path)
    assert _ids(first) == _ids(again)
    assert [row["order"] for row in first["items"]] == list(range(1, 25))
    assert _ids(first) != _ids(other)


def test_excludes_only_this_participant_and_run(tmp_path):
    patterns = fill_patterns({"stable": 4, "contextual": 5, "evolving": 4})
    omnis = fill_omnis(13)
    write_run(tmp_path, patterns=patterns, omnis=omnis, photos=hours(13))
    run_id = "rknow1"
    sid = store.create_session(run_id, "P01", "", phase="practice", data_root=tmp_path)
    store.append_event(
        sid, "answer_shown",
        {"methods": {
            "graph": {"cited_knowledge_ids": ["stable-1"]},
            "baseline": {"cited_knowledge_ids": ["om-1"]},
        }},
        data_root=tmp_path,
    )
    other = store.create_session(run_id, "P02", "", phase="free", data_root=tmp_path)
    store.append_event(
        other, "answer_shown",
        {"methods": {"graph": {"cited_knowledge_ids": ["stable-3"]}, "baseline": {"cited_knowledge_ids": []}}},
        data_root=tmp_path,
    )
    foreign = tmp_path / "study_sessions" / "P01-20200101-000000.jsonl"
    foreign.write_text(
        '{"seq":1,"ts":"t","type":"session_created","session_id":"P01-20200101-000000",'
        '"participant_id":"P01","run_id":"other-run","note":"","seed":1}\n'
        '{"seq":2,"ts":"t","type":"answer_shown","methods":{"graph":{"cited_knowledge_ids":["stable-2"]}}}\n',
        encoding="utf-8",
    )
    assert cited_knowledge_ids(tmp_path, "P01", run_id) == ["om-1", "stable-1"]
    result = sample_knowledge(run_id, participant_id="P01", seed=4, data_root=tmp_path)
    chosen = set(_ids(result))
    assert "stable-1" not in chosen and "om-1" not in chosen
    assert "stable-2" in chosen and "stable-3" in chosen
    counts = _counts(result)
    assert counts["stable"] == (3, 3)
    assert counts["contextual"] == (5, 5)
    assert counts["evolving"] == (4, 4)
    assert result["excluded_knowledge_ids"] == ["om-1", "stable-1"]


def test_person_cards_skip_missing_jpegs_and_keep_placeholders(tmp_path):
    patterns = fill_patterns(
        {"stable": 4, "contextual": 4, "evolving": 4},
        mention="人物#4、#5与人物#20 至 #21见面",
    )
    photos = hours(12)
    faces = []
    for index, source_id in enumerate(["s4a", "s4b", "s4c", "s4d", "s4e"], start=1):
        faces.append({
            "unit_id": index, "photo_id": index, "source_id": source_id,
            "bbox": [0, 0, 10, index],
        })
    faces.append({"unit_id": 6, "photo_id": 6, "source_id": "s5", "bbox": [0, 0, 8, 8]})
    faces.append({"unit_id": 7, "photo_id": 7, "source_id": "s21", "bbox": [0, 0, 8, 8]})
    persons = [
        {"id": "c4", "label": "人物#4", "source_ids": ["s4a", "s4b", "s4c", "s4d", "s4e"]},
        {"id": "c5", "label": "人物#5", "source_ids": ["s5"]},
        {"id": "c20", "label": "人物#20", "source_ids": ["missing"]},
        {"id": "c21", "label": "人物#21", "source_ids": ["s21"]},
    ]
    write_run(
        tmp_path, patterns=patterns, omnis=fill_omnis(12), photos=photos,
        persons=persons, faces=faces, jpeg_for={1, 2, 3, 4, 5, 6},
    )
    result = sample_knowledge("rknow1", participant_id="P01", seed=1, data_root=tmp_path)
    by_number = {person["number"]: person for person in result["persons"]}
    assert [person["number"] for person in result["persons"]] == [4, 5]
    assert [face["unit_id"] for face in by_number[4]["faces"]] == [5, 4, 3, 2]
    assert len(by_number[5]["faces"]) == 1
    assert 20 not in by_number and 21 not in by_number
    text = next(row["display_text"] for row in result["items"] if "见面" in row["original_text"])
    assert "人物#" not in text
    assert text.count("某位常出现的人") == 4
