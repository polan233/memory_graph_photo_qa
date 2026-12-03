"""cross_select_photos pool rules (ported from production recommend_tools)."""

from mgx.retrieve.nl import cross_select_photos, cross_select_pool


def test_cross_select_requires_nl_or_multi_optional():
    hits = {"nl": {1: 0.9, 2: 0.1}, "addr": {2: 0.8, 3: 0.7}, "people": {3: 0.6}}
    # photo 3 has 2 optional domains → in pool; 1 has nl
    got = cross_select_photos(hits, nl_key="nl", limit=10)
    assert 1 in got and 3 in got


def test_cross_select_prefers_more_domain_hits():
    domain_hits = {
        "nl": {1: 0.9, 2: 0.5, 3: 0.3},
        "people": {2: 1.0, 3: 1.0},
        "time_struct": {3: 1.0},
    }
    selected = cross_select_photos(domain_hits, nl_key="nl", limit=8)
    assert selected[0] == 3
    assert selected[1] == 2
    assert 1 in selected


def test_cross_select_excludes_single_optional_only():
    domain_hits = {
        "nl": {1: 0.9},
        "people": {5: 1.0},
    }
    selected = cross_select_photos(domain_hits, nl_key="nl", limit=8)
    assert 5 not in selected
    assert selected == [1]


def test_cross_select_pool_ignores_a_single_wide_domain():
    hits = {
        "nl": {1: 0.9},
        "addr": {2: 0.8, 3: 0.7},
        "people": {3: 0.6},
        "time_range": {2: 1.0, 4: 1.0},
    }
    pool = cross_select_pool(hits, nl_key="nl")
    assert pool == {1, 2, 3}
    assert set(cross_select_photos(hits, nl_key="nl", limit=10)) == pool
