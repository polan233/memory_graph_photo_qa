from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import tier2_seed_limit
from mgx.mining.agents.ContextualPatternMiningAgent.tools import _get_raw_findings
from mgx.mining.agents.EvolvingPatternMiningAgent import sweep_runner, tools
from mgx.mining.agents.PatternConsolidationAgent.agent import merge_patterns
import inspect


def test_tier2_seed_limit_scales_with_photos_and_caps_at_150():
    assert tier2_seed_limit(100) == 30
    assert tier2_seed_limit(700) == 100
    assert tier2_seed_limit(1068) == 150
    assert tier2_seed_limit(5000) == 150


def test_pattern_merge_threshold_is_0_92():
    assert inspect.signature(merge_patterns).parameters["similarity_threshold"].default == 0.92


def test_raw_findings_are_paged_and_compact():
    seeds = [
        {
            "seed_label": f"s{i}",
            "seed_kind": "location",
            "photo_count": 10,
            "findings": [{
                "title": f"t{i}",
                "condition_dim": "location",
                "condition_value": "京都",
                "action_dim": "activity",
                "action_value": "散步",
                "strength": "60%（6/10）",
                "summary": "摘要",
                "confidence": 0.8,
                "photo_text": "x" * 5000,
            }],
        }
        for i in range(20)
    ]
    page = _get_raw_findings(seeds, {"offset": 0, "limit": 20})
    assert page["total_seeds"] == 20
    assert page["limit"] == 16
    assert page["next_offset"] == 16
    assert len(page["findings"]) == 16
    assert "photo_text" not in page["findings"][0]["findings"][0]
    assert _get_raw_findings(seeds, {"offset": 16})["next_offset"] is None


def test_evolving_sweep_asks_for_20_pairs():
    assert inspect.signature(sweep_runner.run_sweep).parameters["max_pairs_per_batch"].default == 20
    assert "[:4]" not in inspect.getsource(sweep_runner.run_sweep)
    assert "[:20]" in inspect.getsource(tools.suggest_exploration_plan)
