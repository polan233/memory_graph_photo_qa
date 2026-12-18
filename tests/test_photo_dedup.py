import math

import pytest

from mgx.photo_io.dedup import PHOTO_DEDUP_THRESHOLD, deduplicate_embeddings


def unit(angle_cos: float) -> list[float]:
    return [angle_cos, math.sqrt(1.0 - angle_cos * angle_cos)]


def test_empty_input_returns_empty_results():
    assert deduplicate_embeddings([]) == ([], [])


def test_threshold_is_inclusive_and_records_representative():
    kept, duplicates = deduplicate_embeddings([
        (1, [1.0, 0.0]),
        (2, unit(0.9)),
    ])

    assert PHOTO_DEDUP_THRESHOLD == 0.9
    assert kept == [1]
    assert len(duplicates) == 1
    assert duplicates[0]["photo_id"] == 2
    assert duplicates[0]["kept_photo_id"] == 1
    assert duplicates[0]["similarity"] == pytest.approx(0.9)


def test_below_threshold_is_kept():
    kept, duplicates = deduplicate_embeddings([
        (1, [1.0, 0.0]),
        (2, unit(0.899)),
    ])

    assert kept == [1, 2]
    assert duplicates == []


def test_removed_photo_is_not_used_as_representative():
    kept, duplicates = deduplicate_embeddings([
        (1, [1.0, 0.0]),
        (2, unit(0.95)),
        (3, unit(0.86)),
    ])

    assert kept == [1, 3]
    assert [item["photo_id"] for item in duplicates] == [2]


def test_missing_embeddings_are_kept():
    kept, duplicates = deduplicate_embeddings([
        (1, None),
        (2, None),
        (3, [1.0, 0.0]),
    ])

    assert kept == [1, 2, 3]
    assert duplicates == []
