from datetime import datetime

import pytest

from mgx.study import knowledge_store
from mgx.study.knowledge_view import participant_view, step_of
from knowledge_factory import fill_omnis, fill_patterns, hours, write_run

T0 = "2026-01-01T00:00:00.000+00:00"


def _at(seconds, ms=0):
    return f"2026-01-01T00:00:{seconds:02d}.{ms:03d}+00:00"


def _item(order, text="原文", source="pattern", subtype="stable"):
    return {
        "order": order,
        "knowledge_id": f"k{order}",
        "source": source,
        "subtype": subtype,
        "time_quartile": None,
        "median_time": None,
        "original_text": text,
        "display_text": text,
    }


def _events():
    return [
        {
            "seq": 1, "ts": T0, "type": "session_created",
            "session_id": "P01-20260101-000000", "participant_id": "P01", "run_id": "rknow1",
            "note": "", "phase": "knowledge", "seed": 7,
            "open_qa_session_ids": [],
            "sample": {"items": [_item(1, "人物#4在"), _item(2, "另一句", "omniquery", None)]},
            "persons": [{
                "p": 1, "cluster_id": "c4", "canonical_label": "人物#4", "number": 4,
                "faces": [{"unit_id": 3, "photo_id": 1, "bbox": [1, 2, 3, 4]}],
            }],
        },
        {"seq": 2, "ts": _at(1), "type": "session_started"},
        {
            "seq": 3, "ts": _at(2), "type": "persons_named",
            "persons": [{"p": 1, "cluster_id": "c4", "number": 4, "canonical_label": "人物#4", "name": "小李"}],
            "items": [{"order": 1, "display_text": "小李在"}, {"order": 2, "display_text": "另一句"}],
        },
        {"seq": 4, "ts": _at(3), "type": "item_shown", "order": 1},
        {"seq": 5, "ts": _at(8), "type": "rating_changed", "order": 1, "score": 2},
        {"seq": 6, "ts": _at(8), "type": "item_shown", "order": 2},
        {"seq": 7, "ts": _at(11), "type": "rating_changed", "order": 2, "score": 4},
        {"seq": 8, "ts": _at(11), "type": "item_shown", "order": 1},
        {"seq": 9, "ts": _at(12), "type": "rating_changed", "order": 1, "score": 5},
        {"seq": 10, "ts": _at(12, 500), "type": "ratings_submitted", "scores": []},
        {"seq": 11, "ts": _at(13), "type": "session_ended", "by": "participant"},
        {"seq": 12, "ts": _at(14), "type": "rating_changed", "order": 1, "score": 1},
        {"seq": 13, "ts": _at(14), "type": "ignored", "order": 1},
    ]


def test_fold_steps_scores_and_dwell():
    created = knowledge_store.fold(_events()[:1])
    assert created["status"] == "created" and created["named"] is False
    assert step_of(created) == "intro"
    assert participant_view(created)["items"] == [] and participant_view(created)["persons"] == []

    naming = knowledge_store.fold(_events()[:2])
    assert step_of(naming) == "naming"
    view = participant_view(naming)
    assert view["persons"] == [{"p": 1, "faces": ["/media/rknow1/face/3"]}]
    assert view["items"] == []
    assert "knowledge_id" not in str(view)

    state = knowledge_store.fold(_events())
    assert state["status"] == "ended" and state["submitted"] is True and state["ended_by"] == "participant"
    assert step_of(state) == "done"
    assert state["named"] is True and state["persons"][0]["name"] == "小李"
    first, second = state["items"]
    assert first["display_text"] == "小李在" and first["score"] == 5 and first["rated_at"] == _at(12)
    assert second["score"] == 4 and second["rated_at"] == _at(11)
    assert first["rate_ms"] == 5000 + 1500
    assert second["rate_ms"] == 3000
    assert state["cursor"] == 1
    done = participant_view(state)
    assert done["step"] == "done" and done["items"] == [] and done["submitted"] is True


def test_admin_end_and_open_interval_and_no_persons():
    base = _events()[:4]
    base.append({"seq": 5, "ts": _at(7), "type": "rating_changed", "order": 1, "score": 3})
    partial = knowledge_store.fold(base)
    assert partial["items"][0]["score"] == 3
    assert partial["items"][0]["rate_ms"] == 4000
    ended = knowledge_store.fold([*base, {"seq": 6, "ts": _at(9), "type": "session_ended", "by": "admin"}])
    assert ended["submitted"] is False and ended["ended_by"] == "admin"
    assert step_of(ended) == "done"
    assert ended["items"][0]["rate_ms"] == 6000

    bare = _events()[:1]
    bare[0] = {**bare[0], "persons": []}
    state = knowledge_store.fold([*bare, {"seq": 2, "ts": _at(1), "type": "session_started"}])
    assert state["named"] is True and step_of(state) == "rating"


def test_bad_seed_and_duplicate_id(tmp_path):
    with pytest.raises(ValueError, match="seed"):
        knowledge_store.create_session("rknow1", "P01", "", data_root=tmp_path, seed=2**31)
    with pytest.raises(ValueError, match="participant"):
        knowledge_store.create_session("rknow1", "a b", "", data_root=tmp_path, seed=1)
    write_run(
        tmp_path,
        patterns=fill_patterns({"stable": 4, "contextual": 4, "evolving": 4}),
        omnis=fill_omnis(12),
        photos=hours(12),
    )
    when = datetime(2026, 3, 4, 5, 6, 7)
    sid = knowledge_store.create_session("rknow1", "P01", "", data_root=tmp_path, seed=1, now=when)
    assert sid == "P01-20260304-050607"
    with pytest.raises(FileExistsError):
        knowledge_store.create_session("rknow1", "P01", "", data_root=tmp_path, seed=1, now=when)
    created = knowledge_store.read_events(sid, data_root=tmp_path)[0]
    assert created["phase"] == "knowledge" and created["seed"] == 1
    assert created["sample"]["sampler"] == "v1"
    assert len(created["sample"]["items"]) == 24
