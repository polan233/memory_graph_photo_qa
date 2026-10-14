from mgx.mining.segments import auto_segments, segment_report, split_points


def test_fallback_cuts_at_48h_under_30_gaps():
    assert split_points([1, 50, 2]) == ([1], "fallback")


def test_adaptive_cuts_relative_jump():
    gaps = [0.5] * 20 + [8.0] + [0.5] * 20
    assert split_points(gaps) == ([20], "adaptive")


def test_adaptive_bounds_and_uniform_gaps():
    assert split_points([0.01] * 15 + [5.0] + [0.01] * 15) == ([], "adaptive")
    assert split_points([200.0] * 31) == (list(range(31)), "adaptive")
    assert split_points([8.0] * 31) == ([], "adaptive")


def test_adaptive_respects_env(monkeypatch):
    monkeypatch.setenv("EVOLVING_SEGMENT_MIN_HOURS", "4")
    assert split_points([0.01] * 15 + [5.0] + [0.01] * 15) == ([15], "adaptive")


def test_auto_segments_name_by_top_city(tagged_graph):
    data = auto_segments(tagged_graph)
    assert data["mode"] == "fallback"
    assert [(s["name"], s["photo_ids"]) for s in data["segments"]] == [
        ("2025-07-12 厦门市", {1, 2}),
        ("2025-08-01 厦门市", {3}),
    ]
    assert segment_report(tagged_graph) == {"mode": "fallback", "segment_count": 0, "comparable_count": 0}
