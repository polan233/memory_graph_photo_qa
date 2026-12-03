import importlib.util
import json
import re
from pathlib import Path

import pytest

from mgx.graph.schema import connect_graph_db
from mgx.mining.knowledge.plain_text import (
    INTERNAL_PHRASES,
    INTERNAL_TERMS,
    PARTICIPANT_TEXT_RULE,
    count_half_year_patterns,
    find_pattern_hits,
    internal_terms,
    normalize_half_years,
    rewrite_pattern_text,
    same_figures,
)

ROOT = Path(__file__).resolve().parents[1]


def test_lexicon_lists_the_required_words():
    assert {"标签", "种子", "维度"} <= set(INTERNAL_PHRASES)
    for term in (
        "ai_event", "location_alias", "fuzzy_time", "person",
        "cross_analyze", "compare_segments", "seed", "alias",
    ):
        assert term in INTERNAL_TERMS


@pytest.mark.parametrize("text,terms", [
    ("ai_event中学术讲座、学术会议各占11.8%", ("ai_event",)),
    ("春季 542 张，占季节标签 813 张的 66.7%", ("标签",)),
    ("这是一个 seed", ("seed",)),
    ("时间维度上的变化", ("维度",)),
    ("location_alias 占 10%", ("location_alias",)),
    ("compare_segments(ai_event)", ("compare_segments", "ai_event")),
    ("source_seeds", ("source_seeds",)),
    ("seeds", ("seed",)),
])
def test_internal_terms_hit(text, terms):
    assert internal_terms(text) == terms


@pytest.mark.parametrize("text", [
    "人物#1 出现 345 张，占 28%",
    "夏季 450 张/37.5%",
    "personal",
    "seedling",
    "2025_H1→2025_H2：出行重心变化",
    "CHI学术会议，穿着 cosplay",
    "Kyōto-shi 1 张",
    "",
])
def test_internal_terms_miss(text):
    assert internal_terms(text) == ()


def test_same_figures_canonicalizes_zeros_and_keeps_percent():
    assert same_figures("占 11.80%", "占 11.8%")
    assert same_figures("07 张", "7 张")
    assert not same_figures("占 11.8%", "占 11.8")
    assert not same_figures("各占 11.8%", "各占 12%")
    assert same_figures("人物#1、#2", "人物#2、人物#1")
    assert not same_figures("人物#1 占 10%", "人物#2 占 10%")


class _Engine:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def generate(self, text, image=None):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _insert(path, *, kid, knowledge_type, title, summary, knowledge=None, title_vec=None, summary_vec=None):
    conn = connect_graph_db(path)
    conn.execute(
        "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, "
        "title_embedding_json, summary_embedding_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))",
        (
            kid, knowledge_type, title, summary,
            json.dumps(knowledge or {}, ensure_ascii=False),
            None if title_vec is None else json.dumps(title_vec),
            None if summary_vec is None else json.dumps(summary_vec),
        ),
    )
    conn.commit()
    conn.close()


def _row(path, kid):
    conn = connect_graph_db(path)
    row = conn.execute(
        "SELECT knowledge_type, title, summary, knowledge_json, title_embedding_json, summary_embedding_json "
        "FROM akb_knowledge WHERE id=?",
        (kid,),
    ).fetchone()
    conn.close()
    data = dict(row)
    data["knowledge_json"] = json.loads(data["knowledge_json"])
    return data


def _graph(tmp_path):
    path = tmp_path / "graph.db"
    connect_graph_db(path).close()
    return path


def test_rewrite_success_stores_original_and_refreshes_embeddings(monkeypatch, tmp_path):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    from mgx.graph.common import TEXT_EMBED_MODEL, embed_texts
    from mgx.graph.context_units import text_hash

    path = _graph(tmp_path)
    old_title = "ai_event里学术讲座占11.8%"
    old_summary = "季节标签共 10 张，人物#1 占 28%"
    new_title = "学术讲座占11.8%"
    new_summary = "这类活动共 10 张，人物#1 占 28%"
    _insert(
        path, kid="p1", knowledge_type="pattern", title=old_title, summary=old_summary,
        knowledge={"source": "evolving", "evidence": "compare_segments(ai_event)"},
        title_vec=embed_texts([old_title])[0], summary_vec=None,
    )
    conn = connect_graph_db(path)
    combined = f"{old_title}\n{old_summary}".strip()
    conn.execute(
        "INSERT INTO knowledge_embeddings (knowledge_id, model, text_hash, embedding_json, updated_at) "
        "VALUES (?, ?, ?, ?, datetime('now'))",
        ("p1", TEXT_EMBED_MODEL, text_hash(combined), json.dumps(embed_texts([combined])[0])),
    )
    conn.commit()
    conn.close()

    engine = _Engine(["不是 json", json.dumps({"title": new_title, "summary": new_summary}, ensure_ascii=False)])
    stats = rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)

    assert engine.calls == 2
    assert stats == {"scanned": 1, "rewritten": 1, "failed": 0, "skipped": 0}
    row = _row(path, "p1")
    assert row["title"] == new_title
    assert row["summary"] == new_summary
    assert row["knowledge_json"]["original_title"] == old_title
    assert row["knowledge_json"]["original_summary"] == old_summary
    assert row["knowledge_json"]["source"] == "evolving"
    assert row["knowledge_json"]["evidence"] == "compare_segments(ai_event)"
    assert "plain_rewrite_failed" not in row["knowledge_json"]
    assert json.loads(row["title_embedding_json"]) == embed_texts([new_title])[0]
    assert row["summary_embedding_json"] is None
    conn = connect_graph_db(path)
    digest, vec = conn.execute(
        "SELECT text_hash, embedding_json FROM knowledge_embeddings WHERE knowledge_id='p1'"
    ).fetchone()
    conn.close()
    new_combined = f"{new_title}\n{new_summary}".strip()
    assert digest == text_hash(new_combined)
    assert json.loads(vec) == embed_texts([new_combined])[0]


def test_rewrite_still_internal_rolls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    from mgx.graph.common import embed_texts

    path = _graph(tmp_path)
    title = "从观光改为开会"
    summary = "ai_event中学术讲座各占11.8%"
    vec = embed_texts([title])[0]
    _insert(
        path, kid="p1", knowledge_type="pattern", title=title, summary=summary,
        knowledge={"source": "evolving"}, title_vec=vec,
    )
    engine = _Engine([json.dumps({
        "title": title,
        "summary": "活动标签里学术讲座各占11.8%",
    }, ensure_ascii=False)])
    stats = rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)

    assert stats["rewritten"] == 0 and stats["failed"] == 1
    row = _row(path, "p1")
    assert row["title"] == title
    assert row["summary"] == summary
    assert json.loads(row["title_embedding_json"]) == vec
    assert row["knowledge_json"]["original_title"] == title
    assert row["knowledge_json"]["original_summary"] == summary
    assert row["knowledge_json"]["plain_rewrite_failed"] is True


def test_rewrite_number_mismatch_rolls_back(tmp_path):
    path = _graph(tmp_path)
    title = "从观光改为开会"
    summary = "学术讲座各占11.8%"
    _insert(path, kid="p1", knowledge_type="pattern", title=title, summary="ai_event中" + summary)
    engine = _Engine([json.dumps({"title": title, "summary": "学术讲座各占12%"}, ensure_ascii=False)])
    rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)
    row = _row(path, "p1")
    assert row["summary"] == "ai_event中" + summary
    assert row["knowledge_json"]["plain_rewrite_failed"] is True
    assert row["knowledge_json"]["original_summary"] == "ai_event中" + summary


def test_person_id_mismatch_rolls_back(tmp_path):
    path = _graph(tmp_path)
    title = "人物#1常一起出现"
    summary = "标签显示人物#1占 10%"
    _insert(path, kid="p1", knowledge_type="pattern", title=title, summary=summary)
    engine = _Engine([json.dumps({
        "title": "人物#2常一起出现",
        "summary": "照片里人物#1占 10%",
    }, ensure_ascii=False)])
    rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)
    row = _row(path, "p1")
    assert row["title"] == title
    assert row["summary"] == summary
    assert row["knowledge_json"]["plain_rewrite_failed"] is True


def test_rewrite_without_json_rolls_back(tmp_path):
    path = _graph(tmp_path)
    _insert(path, kid="p1", knowledge_type="pattern", title="t", summary="季节标签 10 张")
    engine = _Engine(["不是 json"] * 10)
    stats = rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)
    assert engine.calls == 7
    assert stats["failed"] == 1
    row = _row(path, "p1")
    assert row["summary"] == "季节标签 10 张"
    assert row["knowledge_json"]["plain_rewrite_failed"] is True
    assert row["knowledge_json"]["original_summary"] == "季节标签 10 张"


def test_rewrite_only_pattern_rows_that_hit(tmp_path):
    path = _graph(tmp_path)
    _insert(path, kid="base", knowledge_type="baseline", title="事件标签", summary="ai_event 占 10%")
    _insert(path, kid="clean", knowledge_type="pattern", title="夏季占比最高", summary="夏季 450 张，占 37.5%")
    _insert(path, kid="dirty", knowledge_type="pattern", title="观光为主", summary="事件标签 10 条，占 33.7%")
    engine = _Engine([json.dumps({
        "title": "观光为主",
        "summary": "观光活动 10 条，占 33.7%",
    }, ensure_ascii=False)])
    stats = rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)

    assert engine.calls == 1
    assert stats == {"scanned": 2, "rewritten": 1, "failed": 0, "skipped": 1}
    assert _row(path, "base")["title"] == "事件标签"
    assert _row(path, "clean")["summary"] == "夏季 450 张，占 37.5%"
    assert "plain_rewrite_failed" not in _row(path, "clean")["knowledge_json"]
    assert _row(path, "dirty")["summary"] == "观光活动 10 条，占 33.7%"


def test_normalize_half_years_replaces_only_whole_tokens():
    assert normalize_half_years("2025_H1→2025_H2") == "2025年上半年→2025年下半年"
    unchanged = "CHI学术会议，看到 H5 和 2025_H5、2025_H12、2025_h1"
    assert normalize_half_years(unchanged) == unchanged


def test_half_year_rewrite_stores_original_and_leaves_other_spellings(monkeypatch, tmp_path):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    from mgx.graph.common import embed_texts

    path = _graph(tmp_path)
    old_title = "2025_H1→2025_H2：出行重心变化"
    _insert(
        path, kid="half", knowledge_type="pattern", title=old_title, summary="两段都在出行",
        knowledge={"source": "evolving"}, title_vec=embed_texts([old_title])[0],
    )
    _insert(path, kid="other", knowledge_type="pattern", title="CHI学术会议", summary="看到 H5 和 2025_H12")
    _insert(path, kid="base", knowledge_type="baseline", title="2025_H1", summary="2025_H2")
    conn = connect_graph_db(path)
    assert count_half_year_patterns(conn) == 1
    conn.close()
    engine = _Engine([])
    stats = rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)

    assert engine.calls == 0
    assert stats["rewritten"] == 1 and stats["failed"] == 0
    row = _row(path, "half")
    assert row["title"] == "2025年上半年→2025年下半年：出行重心变化"
    assert row["summary"] == "两段都在出行"
    assert row["knowledge_json"]["original_title"] == old_title
    assert row["knowledge_json"]["original_summary"] == "两段都在出行"
    assert row["knowledge_json"]["source"] == "evolving"
    assert "plain_rewrite_failed" not in row["knowledge_json"]
    assert json.loads(row["title_embedding_json"]) == embed_texts([row["title"]])[0]
    assert _row(path, "other")["summary"] == "看到 H5 和 2025_H12"
    assert "original_title" not in _row(path, "other")["knowledge_json"]
    assert _row(path, "base")["title"] == "2025_H1"


def test_half_year_normalization_does_not_fail_the_number_check(tmp_path):
    path = _graph(tmp_path)
    _insert(
        path, kid="p1", knowledge_type="pattern",
        title="2025_H1→2025_H2", summary="季节标签占 11.8%",
    )
    engine = _Engine([json.dumps({
        "title": "2025年上半年→2025年下半年",
        "summary": "这个季节占 11.8%",
    }, ensure_ascii=False)])
    stats = rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)
    row = _row(path, "p1")
    assert engine.calls == 1
    assert stats["rewritten"] == 1 and stats["failed"] == 0
    assert row["title"] == "2025年上半年→2025年下半年"
    assert row["summary"] == "这个季节占 11.8%"
    assert row["knowledge_json"]["original_title"] == "2025_H1→2025_H2"
    assert "plain_rewrite_failed" not in row["knowledge_json"]


def test_failed_model_rewrite_keeps_half_year_normalization(tmp_path):
    path = _graph(tmp_path)
    _insert(path, kid="p1", knowledge_type="pattern", title="2025_H1", summary="季节标签 10 张")
    engine = _Engine([json.dumps({
        "title": "2025年上半年",
        "summary": "季节标签 10 张",
    }, ensure_ascii=False)])
    rewrite_pattern_text(path, engine=engine, sleep=lambda _s: None)
    row = _row(path, "p1")
    assert row["title"] == "2025年上半年"
    assert row["summary"] == "季节标签 10 张"
    assert row["knowledge_json"]["original_title"] == "2025_H1"
    assert row["knowledge_json"]["plain_rewrite_failed"] is True


def _example_texts(prompt: str) -> list[str]:
    found = []
    found.extend(re.findall(r'output_(?:stable|contextual|evolving)_pattern\(\s*"([^"]*)"\s*,\s*"([^"]*)"', prompt))
    found.extend(re.findall(r'(?:title|summary)\s*=\s*"([^"]*)"', prompt))
    found.extend(re.findall(r'"(?:title|summary)"\s*:\s*"([^"]*)"', prompt))
    texts = []
    for item in found:
        texts.extend(item if isinstance(item, tuple) else (item,))
    return [text for text in texts if text and set(text) != {".", " "}]


def test_prompt_examples_and_rule():
    from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import _PER_SEED_PROMPT
    from mgx.mining.agents.ContextualPatternMiningAgent.prompts import CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT
    from mgx.mining.agents.EvolvingPatternMiningAgent.prompts import EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
    from mgx.mining.agents.EvolvingPatternMiningAgent.sweep_runner import batch_focus
    from mgx.mining.agents.StablePatternMiningAgent.prompts import STABLE_PATTERN_MINING_SYSTEM_PROMPT

    prompts = [
        STABLE_PATTERN_MINING_SYSTEM_PROMPT,
        CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT,
        EVOLVING_PATTERN_MINING_SYSTEM_PROMPT,
        _PER_SEED_PROMPT,
        batch_focus("中段", "2025-07 → 2025-08", 1),
    ]
    assert "2025年上半年" in PARTICIPANT_TEXT_RULE and "2025_H1" in PARTICIPANT_TEXT_RULE
    for prompt in prompts:
        assert PARTICIPANT_TEXT_RULE.strip() in prompt
        for text in _example_texts(prompt):
            assert internal_terms(text) == (), text
    focus = batch_focus("中段", "一对", 2)
    assert "compare_segments" in focus and "ai_event" in focus


def test_triple_rewrites_after_consolidation(monkeypatch, tmp_path):
    db = _graph(tmp_path)
    order = []

    class Stable:
        def __init__(self, *_args, **_kwargs):
            order.append("stable")

        def run(self):
            return {}

    class Synth:
        def __init__(self, *_args, **_kwargs):
            order.append("synth")

        def run(self):
            return {}

    class Evo:
        def __init__(self, *_args, **_kwargs):
            order.append("evo")

        def run(self):
            return {}

    class Cons:
        def __init__(self, *_args, **_kwargs):
            order.append("cons")

        def merge(self, _patterns):
            order.append("merge")
            return {"merged": 0, "new": 0, "superseded": 0, "kept": 0}

    async def per_seed(*_args, **_kwargs):
        order.append("per_seed")
        return []

    async def sweep(*_args, **_kwargs):
        order.append("sweep")

    def rewrite(path):
        order.append("plain")
        assert Path(path) == db
        return {"scanned": 0, "rewritten": 0, "failed": 0, "skipped": 0}

    monkeypatch.setattr("mgx.mining.triple.StablePatternMiningAgent", Stable)
    monkeypatch.setattr("mgx.mining.triple.ContextualSynthesisAgent", Synth)
    monkeypatch.setattr("mgx.mining.triple.EvoConsolidationAgent", Evo)
    monkeypatch.setattr("mgx.mining.triple.PatternConsolidationAgent", Cons)
    monkeypatch.setattr("mgx.mining.triple.run_per_seed_phase", per_seed)
    monkeypatch.setattr("mgx.mining.triple.run_sweep", sweep)
    monkeypatch.setattr("mgx.mining.triple.rewrite_pattern_text", rewrite)
    from mgx.mining.triple import run_triple_pattern_mining

    result = run_triple_pattern_mining(str(db))
    assert order.index("merge") < order.index("plain")
    assert result["plain_text"]["scanned"] == 0


def test_check_script_is_read_only(tmp_path, capsys):
    path = _graph(tmp_path)
    _insert(path, kid="p1", knowledge_type="pattern", title="t", summary="季节标签 3 张")
    _insert(path, kid="p2", knowledge_type="pattern", title="夏季", summary="夏季 10 张")
    before = path.read_bytes()
    spec = importlib.util.spec_from_file_location(
        "check_pattern_text", ROOT / "scripts" / "check_pattern_text.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    code = module.main(["--graph-db", str(path)])
    assert code == 0
    assert path.read_bytes() == before
    out = capsys.readouterr().out
    assert "pattern_count=2" in out
    assert "hit_count=1" in out
    assert "half_year_count=0" in out
    assert "p1" in out and "标签" in out
    conn = connect_graph_db(path)
    try:
        assert find_pattern_hits(conn)[0]["id"] == "p1"
    finally:
        conn.close()
