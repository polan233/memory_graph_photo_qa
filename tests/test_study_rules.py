import json

from mgx.study.assign import assign_slots
from mgx.study.outcome import rule_outcome
from mgx.study.rubric import RUBRIC


def test_assign_is_stable_and_pairs_flip():
    for seed in (1, 42, 99999):
        for pair in range(5):
            a, b = assign_slots(seed, 2 * pair), assign_slots(seed, 2 * pair + 1)
            assert a == assign_slots(seed, 2 * pair)
            assert set(a.values()) == {"graph", "baseline"}
            assert a["left"] == b["right"] and a["right"] == b["left"]


def test_assign_is_balanced_across_seeds():
    share = sum(assign_slots(seed, 0)["left"] == "graph" for seed in range(1000)) / 1000
    assert 0.45 <= share <= 0.55


def test_rule_outcome_branches():
    s = lambda upa, upc: {"upa": upa, "upc": upc}
    assert rule_outcome(s(2, 5), s(1, 5)) == "both_bad"
    assert rule_outcome(s(2, 1), s(3, 1)) == "baseline"
    assert rule_outcome(s(4, 1), s(3, 5)) == "graph"
    assert rule_outcome(s(4, 3), s(4, 5)) == "baseline"
    assert rule_outcome(s(5, 5), s(5, 5)) == "tie"


def test_rubric_shape():
    assert list(RUBRIC["upa"]["levels"]) == ["1", "2", "3", "4", "5"]
    assert list(RUBRIC["upc"]["levels"]) == ["1", "2", "3", "4", "5"]
    assert set(RUBRIC["preference"]["options"]) == {"A", "tie", "B"}
    assert json.loads(json.dumps(RUBRIC, ensure_ascii=False)) == RUBRIC
