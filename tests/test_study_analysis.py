import csv
import importlib.util
from pathlib import Path

import pytest

from mgx.study.analysis import (
    AnalysisError,
    cohen_kappa,
    holm_adjust,
    matched_pairs_rank_biserial,
    rq2_reference,
    run_analysis,
    signed_rank_test,
)


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _rating(**overrides) -> dict:
    row = {
        "session_id": "s",
        "participant_id": "p",
        "phase": "prompt",
        "turn": "1",
        "status": "submitted",
        "skip_reason": "",
        "graph_upa": "4",
        "graph_upc": "4",
        "baseline_upa": "3",
        "baseline_upc": "3",
        "rule_outcome": "graph",
        "graph_failed": "false",
        "baseline_failed": "false",
    }
    for key, value in overrides.items():
        row[key] = "" if value is None else str(value)
    return row


def _run(tmp_path: Path, ratings: list[dict], **kwargs) -> Path:
    ratings_path = tmp_path / "ratings.csv"
    _write(ratings_path, ratings)
    out = tmp_path / "out"
    return run_analysis(ratings_path, out, use_statsmodels=False, **kwargs)


def test_rank_biserial_and_wilcoxon_known_example():
    assert matched_pairs_rank_biserial([1, -2, 3, 0, -1]) == pytest.approx(0.1)
    result = signed_rank_test([1, -2, 3, 0, -1])
    assert result["w_plus"] == pytest.approx(5.5)
    assert result["w_minus"] == pytest.approx(4.5)
    assert result["effect"] == pytest.approx(0.1)
    assert result["statistic"] == pytest.approx(4.5)
    assert result["p"] == pytest.approx(1.0)
    assert result["zero_method"] == "wilcox"
    assert result["n_zero"] == 1
    assert result["n_nonzero"] == 4
    zeros = signed_rank_test([0, 0, 0])
    assert zeros["p"] is None
    assert zeros["effect"] is None
    assert zeros["mean"] == pytest.approx(0)
    assert zeros["median"] == pytest.approx(0)
    assert "没有非零差" in zeros["note"]


def test_holm_known_example():
    adjusted = holm_adjust({"direct": 0.04, "aggregation": 0.01, "knowledge": 0.03})
    assert adjusted["aggregation"] == pytest.approx(0.03)
    assert adjusted["knowledge"] == pytest.approx(0.06)
    assert adjusted["direct"] == pytest.approx(0.06)
    partial = holm_adjust({"direct": 0.02, "aggregation": None, "knowledge": 0.03})
    assert partial["aggregation"] is None
    assert partial["direct"] == pytest.approx(0.04)
    assert partial["knowledge"] == pytest.approx(0.04)


def test_kappa_known_example():
    result = cohen_kappa(
        ["direct", "direct", "aggregation", "knowledge", "other"],
        ["direct", "aggregation", "aggregation", "knowledge", "direct"],
    )
    assert result["n"] == 5
    assert result["p_o"] == pytest.approx(0.6)
    assert result["p_e"] == pytest.approx(0.28)
    assert result["kappa"] == pytest.approx(4 / 9)


def test_rq2_reference_needs_two_modeled_types():
    assert rq2_reference({"direct", "aggregation", "knowledge"}) == "direct"
    assert rq2_reference({"aggregation", "knowledge"}) == "aggregation"
    assert rq2_reference({"direct", "other"}) is None
    assert rq2_reference(set()) is None


def test_participant_mean_delta(tmp_path):
    report = _run(tmp_path, [
        _rating(participant_id="a", turn=1, graph_upa=4, baseline_upa=3, graph_upc=4, baseline_upc=3),
        _rating(participant_id="a", turn=2, graph_upa=2, baseline_upa=5, graph_upc=2, baseline_upc=5, rule_outcome="baseline"),
        _rating(participant_id="b", session_id="s2", turn=1, graph_upa=5, baseline_upa=4, graph_upc=5, baseline_upc=4),
    ])
    people = {row["participant_id"]: row for row in _read(report.parent / "participant_deltas.csv")}
    assert float(people["a"]["delta_upa"]) == pytest.approx(-1)
    assert float(people["a"]["delta_upc"]) == pytest.approx(-1)
    assert float(people["b"]["delta_upa"]) == pytest.approx(1)
    tests = {row["endpoint"]: row for row in _read(report.parent / "rq1_tests.csv")}
    assert float(tests["delta_upa"]["mean"]) == pytest.approx(0)
    assert float(tests["delta_upa"]["median"]) == pytest.approx(0)
    assert int(float(tests["delta_upa"]["n"])) == 2


def test_rule_rates_and_recomputed_outcome(tmp_path):
    report = _run(tmp_path, [
        _rating(turn=1, graph_upa=5, baseline_upa=3, graph_upc=5, baseline_upc=3, rule_outcome="graph"),
        _rating(turn=2, graph_upa=4, baseline_upa=2, graph_upc=4, baseline_upc=2, rule_outcome="graph"),
        _rating(turn=3, graph_upa=3, baseline_upa=4, graph_upc=3, baseline_upc=4, rule_outcome="baseline"),
        _rating(turn=4, graph_upa=4, baseline_upa=4, graph_upc=4, baseline_upc=4, rule_outcome="tie"),
        _rating(turn=5, graph_upa=2, baseline_upa=1, graph_upc=2, baseline_upc=2, rule_outcome="both_bad"),
        _rating(participant_id="b", session_id="s2", turn=1, graph_upa=5, baseline_upa=3, graph_upc=5, baseline_upc=3, rule_outcome=""),
    ])
    people = {row["participant_id"]: row for row in _read(report.parent / "participant_deltas.csv")}
    person = people["p"]
    assert float(person["rate_graph"]) == pytest.approx(0.4)
    assert float(person["rate_baseline"]) == pytest.approx(0.2)
    assert float(person["rate_tie"]) == pytest.approx(0.2)
    assert float(person["rate_both_bad"]) == pytest.approx(0.2)
    assert float(person["win_minus_loss"]) == pytest.approx(0.2)
    assert int(float(people["b"]["n_graph"])) == 1
    overview = {row["key"]: row["value"] for row in _read(report.parent / "sample_overview.csv")}
    assert overview["n_unknown_outcome"] == "0"


def test_item_accuracy(tmp_path):
    report = _run(tmp_path, [
        _rating(turn=1, graph_upa=5, baseline_upa=4, graph_upc=5, baseline_upc=4, rule_outcome="graph"),
        _rating(turn=2, graph_upa=4, baseline_upa=3, graph_upc=4, baseline_upc=3, rule_outcome="graph"),
        _rating(turn=3, graph_upa=3, baseline_upa=2, graph_upc=3, baseline_upc=2, rule_outcome="graph"),
        _rating(turn=4, graph_upa=2, baseline_upa=1, graph_upc=2, baseline_upc=1, rule_outcome="both_bad"),
    ])
    rows = _read(report.parent / "item_descriptives.csv")
    all_rows = [row for row in rows if row["slice"] == "all"]
    assert len(all_rows) == 1
    item = all_rows[0]
    assert float(item["graph_acc"]) == pytest.approx(0.5)
    assert float(item["baseline_acc"]) == pytest.approx(0.25)
    assert float(item["pct_graph"]) == pytest.approx(75)
    assert float(item["pct_both_bad"]) == pytest.approx(25)
    assert float(item["graph_upa_mean"]) == pytest.approx(3.5)
    assert float(item["baseline_upa_mean"]) == pytest.approx(2.5)


def test_missing_question_type_drops_participant(tmp_path):
    ratings = tmp_path / "ratings.csv"
    codes = tmp_path / "codes.csv"
    _write(ratings, [
        _rating(participant_id="a", session_id="sa", turn=1, graph_upa=5, baseline_upa=3),
        _rating(participant_id="b", session_id="sb", turn=1, graph_upa=3, baseline_upa=4, rule_outcome="baseline"),
    ])
    _write(codes, [
        {"session_id": "sa", "turn": "1.0", "type": "direct", "coder": "ann"},
        {"session_id": "sb", "turn": "1", "type": "aggregation", "coder": "ann"},
    ])
    report = run_analysis(ratings, tmp_path / "out", codes_path=codes, use_statsmodels=False)
    tests = _read(report.parent / "rq2_tests.csv")
    by_type = {
        (row["question_type"], row["endpoint"]): row
        for row in tests
        if row["coder_role"] == "primary"
    }
    assert int(float(by_type[("direct", "delta_upa")]["n"])) == 1
    assert int(float(by_type[("aggregation", "delta_upa")]["n"])) == 1
    assert int(float(by_type[("knowledge", "delta_upa")]["n"])) == 0
    assert by_type[("direct", "delta_upa")]["p_holm"] != ""
    assert by_type[("other", "delta_upa")]["p_holm"] == ""
    assert not (report.parent / "kappa.csv").exists()


def test_two_coders_kappa_and_sensitivity(tmp_path):
    ratings = tmp_path / "ratings.csv"
    codes = tmp_path / "codes.csv"
    _write(ratings, [
        _rating(session_id="s", turn=1),
        _rating(session_id="s", turn=2, graph_upa=3, baseline_upa=4, rule_outcome="baseline"),
    ])
    _write(codes, [
        {"session_id": "s", "turn": "1", "type": "direct", "coder": "ann"},
        {"session_id": "s", "turn": "2", "type": "aggregation", "coder": "ann"},
        {"session_id": "s", "turn": "1", "type": "direct", "coder": "bob"},
        {"session_id": "s", "turn": "2", "type": "direct", "coder": "bob"},
    ])
    report = run_analysis(ratings, tmp_path / "out", codes_path=codes, use_statsmodels=False)
    kappa = _read(report.parent / "kappa.csv")[0]
    assert kappa["coder_a"] == "ann"
    assert kappa["coder_b"] == "bob"
    assert int(float(kappa["n"])) == 2
    assert float(kappa["kappa"]) == pytest.approx(0)
    text = report.read_text(encoding="utf-8")
    assert "ann" in text and "bob" in text
    roles = {row["coder_role"] for row in _read(report.parent / "rq2_tests.csv")}
    assert roles == {"primary", "secondary"}


def test_practice_skip_and_failure_counts(tmp_path):
    report = _run(tmp_path, [
        _rating(phase="practice", turn=1, graph_upa=5, baseline_upa=1, graph_upc=5, baseline_upc=1),
        _rating(phase="prompt", turn=2, status="skipped", skip_reason="off_topic", graph_upa="", graph_upc="", baseline_upa="", baseline_upc="", rule_outcome=""),
        _rating(phase="prompt", turn=3, graph_upa=4, baseline_upa=2, graph_upc=4, baseline_upc=2, graph_failed="true"),
        _rating(phase="free", turn=4, status="submitted", graph_upa="", graph_upc="", baseline_upa="", baseline_upc="", rule_outcome="", baseline_failed="true"),
    ])
    people = _read(report.parent / "participant_deltas.csv")
    assert len(people) == 1
    assert float(people[0]["delta_upa"]) == pytest.approx(2)
    assert int(float(people[0]["n"])) == 1
    overview = {row["key"]: row["value"] for row in _read(report.parent / "sample_overview.csv")}
    assert overview["n_practice_rows"] == "1"
    assert overview["n_skipped"] == "1"
    assert overview["n_scored"] == "1"
    assert overview["n_submitted_missing_scores"] == "1"
    assert overview["phase:prompt"] == "1"
    assert overview["questions_per_participant_min"] == "1"
    assert overview["questions_per_participant_max"] == "1"
    skips = {row["skip_reason"]: row["n"] for row in _read(report.parent / "skip_reasons.csv")}
    assert skips == {"off_topic": "1"}
    failures = {row["side"]: row["n"] for row in _read(report.parent / "failure_counts.csv")}
    assert failures == {"graph": "1", "baseline": "1"}
    levels = {row["level"] for row in _read(report.parent / "item_descriptives.csv")}
    assert "practice" not in levels
    text = report.read_text(encoding="utf-8")
    assert "参与者不足 6 人，Wilcoxon 的 p 值不能作推断。" in text
    assert "off_topic" in text


def test_rq4_mean_difference(tmp_path):
    knowledge = tmp_path / "knowledge.csv"
    _write(knowledge, [
        {"participant_id": "a", "source": "pattern", "subtype": "stable", "time_quartile": "", "score": "5"},
        {"participant_id": "a", "source": "pattern", "subtype": "contextual", "time_quartile": "", "score": "4"},
        {"participant_id": "a", "source": "omniquery", "subtype": "", "time_quartile": "1", "score": "3"},
        {"participant_id": "a", "source": "omniquery", "subtype": "", "time_quartile": "2", "score": "3"},
        {"participant_id": "b", "source": "pattern", "subtype": "stable", "time_quartile": "", "score": "2"},
        {"participant_id": "b", "source": "pattern", "subtype": "evolving", "time_quartile": "", "score": "2"},
        {"participant_id": "b", "source": "omniquery", "subtype": "", "time_quartile": "1", "score": "4"},
        {"participant_id": "c", "source": "pattern", "subtype": "stable", "time_quartile": "", "score": "5"},
        {"participant_id": "a", "source": "other", "subtype": "", "time_quartile": "", "score": "1"},
    ])
    report = _run(tmp_path, [_rating()], knowledge_path=knowledge)
    deltas = {row["participant_id"]: row for row in _read(report.parent / "rq4_participant_deltas.csv")}
    assert float(deltas["a"]["delta"]) == pytest.approx(1.5)
    assert float(deltas["b"]["delta"]) == pytest.approx(-2)
    assert "c" not in deltas
    test = _read(report.parent / "rq4_tests.csv")[0]
    assert int(float(test["n"])) == 2
    subtypes = {row["subtype"]: row for row in _read(report.parent / "rq4_by_subtype.csv")}
    assert float(subtypes["stable"]["item_mean"]) == pytest.approx((5 + 2 + 5) / 3)
    assert int(float(subtypes["stable"]["n_participants"])) == 3
    assert float(subtypes["contextual"]["participant_mean"]) == pytest.approx(4)
    assert "evolving" in subtypes


def test_statsmodels_missing_writes_long_table_only(tmp_path):
    report = _run(tmp_path, [
        _rating(session_id="s", turn=1, phase="prompt"),
        _rating(session_id="s", turn=2, phase="free", graph_upa=5, baseline_upa=4),
    ])
    text = report.read_text(encoding="utf-8")
    assert "未运行：缺 statsmodels" in text
    assert not (report.parent / "sensitivity_coefficients.csv").exists()
    assert not list(report.parent.glob("*.R"))
    long_rows = _read(report.parent / "score_long.csv")
    assert len(long_rows) == 4
    assert {row["method"] for row in long_rows} == {"baseline", "graph"}
    assert {row["question_id"] for row in long_rows} == {"s:1", "s:2"}
    assert long_rows[0]["method"] == "baseline"


def test_rq3_segments_association_and_length(tmp_path):
    rq3 = tmp_path / "rq3.csv"
    _write(rq3, [
        {
            "session_id": "s", "participant_id": "a", "phase": "prompt", "turn": "5",
            "status": "submitted", "question_type": "aggregation",
            "graph_cited_segments": "3", "baseline_cited_segments": "1",
            "graph_upa": "4", "graph_upc": "4", "baseline_upa": "3", "baseline_upc": "3",
            "has_unique_assoc_cited": "1",
            "graph_answer_chars": "80", "baseline_answer_chars": "160",
        },
        {
            "session_id": "s", "participant_id": "a", "phase": "practice", "turn": "1",
            "status": "submitted", "question_type": "aggregation",
            "graph_cited_segments": "9", "baseline_cited_segments": "0",
            "graph_upa": "5", "graph_upc": "5", "baseline_upa": "1", "baseline_upc": "1",
            "has_unique_assoc_cited": "1",
            "graph_answer_chars": "999", "baseline_answer_chars": "999",
        },
        {
            "session_id": "sb", "participant_id": "b", "phase": "free", "turn": "5",
            "status": "submitted", "question_type": "aggregation",
            "graph_cited_segments": "2", "baseline_cited_segments": "2",
            "graph_upa": "3", "graph_upc": "3", "baseline_upa": "4", "baseline_upc": "4",
            "has_unique_assoc_cited": "0",
            "graph_answer_chars": "200", "baseline_answer_chars": "100",
        },
        {
            "session_id": "s", "participant_id": "a", "phase": "prompt", "turn": "1",
            "status": "skipped", "question_type": "direct",
            "graph_cited_segments": "1", "baseline_cited_segments": "1",
            "graph_upa": "", "graph_upc": "", "baseline_upa": "", "baseline_upc": "",
            "has_unique_assoc_cited": "0",
            "graph_answer_chars": "10", "baseline_answer_chars": "10",
        },
    ])
    report = _run(tmp_path, [_rating(participant_id="a")], rq3_path=rq3)
    deltas = {row["participant_id"]: row for row in _read(report.parent / "rq3_segment_deltas.csv")}
    assert set(deltas) == {"a", "b"}
    assert float(deltas["a"]["delta"]) == pytest.approx(2)
    assert float(deltas["b"]["delta"]) == pytest.approx(0)
    assoc = _read(report.parent / "rq3_assoc_descriptives.csv")
    keyed = {(row["question_type"], row["has_unique_assoc_cited"]): row for row in assoc}
    assert int(float(keyed[("aggregation", "1")]["n"])) == 1
    assert float(keyed[("aggregation", "1")]["delta_upa_mean"]) == pytest.approx(1)
    assert int(float(keyed[("aggregation", "0")]["n"])) == 1
    assert float(keyed[("aggregation", "0")]["delta_upa_mean"]) == pytest.approx(-1)
    length = {row["method"]: row for row in _read(report.parent / "rq3_answer_length.csv")}
    assert float(length["graph"]["median"]) == pytest.approx(140)
    assert float(length["graph"]["prop_over_150"]) == pytest.approx(0.5)
    assert float(length["baseline"]["prop_over_150"]) == pytest.approx(0.5)


def test_rq3_missing_column_skips(tmp_path):
    rq3 = tmp_path / "rq3.csv"
    _write(rq3, [{
        "participant_id": "a", "question_type": "aggregation", "status": "submitted",
        "baseline_cited_segments": "1", "graph_answer_chars": "10",
    }])
    report = _run(tmp_path, [_rating()], rq3_path=rq3)
    text = report.read_text(encoding="utf-8")
    assert "跳过" in text
    assert "graph_cited_segments" in text
    assert not (report.parent / "rq3_segment_tests.csv").exists()
    assert (report.parent / "rq3_answer_length.csv").exists()


def test_report_marks_endpoint_roles(tmp_path):
    report = _run(tmp_path, [_rating(), _rating(turn=2, phase="free")])
    text = report.read_text(encoding="utf-8")
    assert "## 样本" in text
    assert "主终点" in text
    assert "次要" in text
    assert "探索性" in text
    assert "## 分析层级" in text
    assert "zero_method=wilcox" in text
    overview = {row["key"]: row["value"] for row in _read(report.parent / "sample_overview.csv")}
    assert overview["n_participants"] == "1"
    assert overview["phase:prompt"] == "1"
    assert overview["phase:free"] == "1"


def test_ordinal_uses_cluster_covariance(tmp_path):
    pytest.importorskip("statsmodels")
    ratings = []
    for index in range(6):
        ratings.append(_rating(
            participant_id=f"p{index}",
            session_id=f"s{index}",
            turn=1,
            graph_upa=5 if index % 2 == 0 else 2,
            baseline_upa=3,
            graph_upc=4,
            baseline_upc=2,
            rule_outcome="graph" if index % 2 == 0 else "baseline",
        ))
        ratings.append(_rating(
            participant_id=f"p{index}",
            session_id=f"s{index}",
            turn=2,
            graph_upa=4,
            baseline_upa=1 if index % 2 else 5,
            graph_upc=3,
            baseline_upc=4,
            rule_outcome="graph",
        ))
    ratings_path = tmp_path / "ratings.csv"
    _write(ratings_path, ratings)
    out = tmp_path / "out"
    run_analysis(ratings_path, out)
    rows = [row for row in _read(out / "sensitivity_coefficients.csv") if row["model"] == "ordinal"]
    slopes = [row for row in rows if row["term"] == "method_graph"]
    assert slopes
    assert {row["se_type"] for row in slopes} == {"cluster"}
    assert all("拟合失败" not in row["note"] for row in rows)
    assert any(row["term"].startswith("cut:") for row in rows)
    assert all("/" not in row["term"] for row in rows)


def test_unknown_code_and_cli_exit(tmp_path, capsys):
    ratings = tmp_path / "ratings.csv"
    codes = tmp_path / "codes.csv"
    _write(ratings, [_rating()])
    _write(codes, [{"session_id": "s", "turn": "1", "type": "nope", "coder": "ann"}])
    with pytest.raises(AnalysisError):
        run_analysis(ratings, tmp_path / "out", codes_path=codes, use_statsmodels=False)
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "analyze_study.py"
    spec = importlib.util.spec_from_file_location("analyze_study_cli", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    code = module.main([
        "--ratings", str(ratings),
        "--codes", str(codes),
        "--out-dir", str(tmp_path / "cli-out"),
    ])
    assert code == 2
    assert "nope" in capsys.readouterr().err
