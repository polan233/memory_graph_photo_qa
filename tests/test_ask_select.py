import pytest

from mgx.ask.select import select_photos


def photo_ids(photos):
    return [photo["photo_id"] for photo in photos]


def test_single_non_main_domain_enters_complete_candidate_pool():
    hits = {"main": {90: 0.9, 91: 0.8}, "event": {1: 0.7}}
    photos = select_photos(hits, limit=2)
    assert set(photo_ids(photos)) == {90, 91, 1}
    assert photos[0]["photo_id"] == 1
    assert photos[0]["matched_domains"] == {"event": 0.7}


def test_explicit_time_range_excludes_high_scoring_main_photo_outside_range():
    hits = {"main": {99: 0.99, 1: 0.2}, "time_range": {1: 1.0, 2: 1.0}}
    photos = select_photos(hits, limit=1)
    assert set(photo_ids(photos)) == {1, 2}
    assert 99 not in photo_ids(photos)


def test_explicit_time_and_location_use_their_intersection():
    hits = {
        "main": {1: 0.9, 2: 0.8, 3: 0.7},
        "location": {1: 1.0, 2: 1.0},
        "time_range": {2: 1.0, 3: 1.0},
    }
    assert photo_ids(select_photos(hits, limit=24)) == [2]


def test_empty_explicit_constraint_intersection_returns_no_photos():
    hits = {"main": {99: 0.99}, "time_range": {1: 1.0}, "location": {2: 1.0}}
    assert select_photos(hits, limit=24) == []


@pytest.mark.parametrize("count", [25, 49, 80])
@pytest.mark.parametrize("batch_size", [3, 8, 24])
def test_batch_size_never_truncates_candidates(count, batch_size):
    hits = {"main": {pid: 1.0 - pid / 1000 for pid in range(1, count + 1)}}
    photos = select_photos(hits, limit=batch_size)
    assert len(photos) == count
    assert set(photo_ids(photos)) == set(range(1, count + 1))


def test_each_domain_contributes_priority_evidence_before_global_fill():
    hits = {
        "main": {pid: 1.0 - pid / 100 for pid in range(1, 31)},
        "event": {100: 0.9, 101: 0.8},
        "text": {200: 0.95},
    }
    photos = select_photos(hits, limit=24)
    assert photo_ids(photos)[:5] == [200, 100, 101, 1, 2]
    assert len(photos) == 33
