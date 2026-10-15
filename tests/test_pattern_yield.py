from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import tier2_seed_limit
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


def test_evolving_sweep_asks_for_20_pairs():
    assert inspect.signature(sweep_runner.run_sweep).parameters["max_pairs_per_batch"].default == 20
    assert "[:4]" not in inspect.getsource(sweep_runner.run_sweep)
    assert "[:20]" in inspect.getsource(tools.suggest_exploration_plan)
