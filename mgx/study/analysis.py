"""Participant-level analysis of the single-blind photo study.

Spec: docs/superpowers/specs/2026-12-03-study-analysis-design.md
"""

from __future__ import annotations

import csv
import importlib.util
import inspect
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from scipy import stats

from mgx.study.outcome import rule_outcome

REQUIRED_RATINGS = (
    "session_id",
    "participant_id",
    "phase",
    "turn",
    "status",
    "skip_reason",
    "graph_upa",
    "graph_upc",
    "baseline_upa",
    "baseline_upc",
    "rule_outcome",
    "graph_failed",
    "baseline_failed",
)
REQUIRED_KNOWLEDGE = ("participant_id", "source", "subtype", "time_quartile", "score")
OUTCOMES = ("graph", "baseline", "tie", "both_bad")
QUESTION_TYPES = ("direct", "aggregation", "knowledge", "other")
MODELED_TYPES = ("direct", "aggregation", "knowledge")
ENDPOINTS = ("delta_upa", "delta_upc", "win_minus_loss")
TEST_FIELDS = (
    "endpoint",
    "n",
    "n_zero",
    "n_nonzero",
    "median",
    "mean",
    "w_plus",
    "w_minus",
    "statistic",
    "p",
    "effect",
    "zero_method",
    "small_sample",
)
ZERO_METHOD = inspect.signature(stats.wilcoxon).parameters["zero_method"].default
SMALL_SAMPLE = "参与者不足 6 人，Wilcoxon 的 p 值不能作推断。"
MISSING_STATSMODELS = "未运行：缺 statsmodels"


class AnalysisError(Exception):
    pass


def load_table(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def rq2_reference(types_present: set[str]) -> str | None:
    present = [name for name in MODELED_TYPES if name in types_present]
    if len(present) < 2:
        return None
    return present[0]


def matched_pairs_rank_biserial(values) -> float | None:
    diffs = _nonzero(values)
    if diffs.size == 0:
        return None
    w_plus, w_minus = _signed_ranks(diffs)
    total = w_plus + w_minus
    if total == 0:
        return None
    return (w_plus - w_minus) / total


def signed_rank_test(values) -> dict:
    arr = _finite(values)
    n = int(arr.size)
    n_zero = int(np.sum(arr == 0)) if n else 0
    n_nonzero = n - n_zero
    result = {
        "n": n,
        "n_zero": n_zero,
        "n_nonzero": n_nonzero,
        "median": float(np.median(arr)) if n else None,
        "mean": float(np.mean(arr)) if n else None,
        "w_plus": None,
        "w_minus": None,
        "statistic": None,
        "p": None,
        "effect": None,
        "zero_method": str(ZERO_METHOD),
        "small_sample": n < 6,
        "note": "",
    }
    if n_nonzero == 0:
        result["note"] = "没有参与者" if n == 0 else "没有非零差，Wilcoxon 未计算"
        return result
    w_plus, w_minus = _signed_ranks(arr[arr != 0])
    result["w_plus"] = w_plus
    result["w_minus"] = w_minus
    result["effect"] = (w_plus - w_minus) / (w_plus + w_minus)
    tested = stats.wilcoxon(arr, alternative="two-sided", zero_method=ZERO_METHOD)
    result["statistic"] = float(tested.statistic)
    p_value = float(tested.pvalue)
    result["p"] = p_value if math.isfinite(p_value) else None
    return result


def holm_adjust(p_by_label: dict[str, float | None]) -> dict[str, float | None]:
    present = [(label, p_value) for label, p_value in p_by_label.items() if p_value is not None]
    present.sort(key=lambda item: (item[1], item[0]))
    adjusted = {label: None for label in p_by_label}
    running = 0.0
    m = len(present)
    for index, (label, p_value) in enumerate(present, start=1):
        running = max(running, min(1.0, (m - index + 1) * p_value))
        adjusted[label] = running
    return adjusted


def cohen_kappa(y1: list[str], y2: list[str]) -> dict:
    if len(y1) != len(y2):
        raise AnalysisError("两位编码者的题数不一致")
    n = len(y1)
    if n == 0:
        return {"n": 0, "n_agree": 0, "p_o": None, "p_e": None, "kappa": None}
    n_agree = sum(left == right for left, right in zip(y1, y2))
    p_o = n_agree / n
    labels = sorted(set(y1) | set(y2))
    p_e = sum((y1.count(label) / n) * (y2.count(label) / n) for label in labels)
    if importlib.util.find_spec("sklearn") is not None:
        from sklearn.metrics import cohen_kappa_score

        score = float(cohen_kappa_score(y1, y2, labels=labels))
        kappa = None if math.isnan(score) else score
    else:
        kappa = None if p_e == 1 else (p_o - p_e) / (1 - p_e)
    return {"n": n, "n_agree": n_agree, "p_o": p_o, "p_e": p_e, "kappa": kappa}


def run_analysis(
    ratings_path: Path,
    out_dir: Path,
    knowledge_path: Path | None = None,
    codes_path: Path | None = None,
    rq3_path: Path | None = None,
    primary_coder: str | None = None,
    use_statsmodels: bool | None = None,
) -> Path:
    rating_fields, rating_rows = load_table(ratings_path)
    prepared = prepare_ratings(rating_fields, rating_rows)
    codes, coder_info = _load_codes(codes_path, primary_coder)
    knowledge = _load_knowledge(knowledge_path)
    rq3_fields, rq3_rows = load_table(rq3_path) if rq3_path else ([], [])

    scored = prepared["scored"]
    summaries = participant_summaries(scored)
    rq1 = {endpoint: _column_test(summaries, endpoint) for endpoint in ENDPOINTS}
    primary = coder_info["primary"]
    type_map = _type_map(codes, primary) if primary else None
    items = item_descriptives(scored, type_map)
    rq2_rows = []
    kappa = None
    if primary:
        rq2_rows.extend(_rq2_block(scored, codes, primary, "primary"))
        secondary = coder_info["secondary"]
        if secondary:
            rq2_rows.extend(_rq2_block(scored, codes, secondary, "secondary"))
            left, right = _kappa_labels(codes, primary, secondary)
            kappa = cohen_kappa(left, right)
            kappa["coder_a"] = primary
            kappa["coder_b"] = secondary
    long_rows = score_long(scored, type_map)
    enabled = _statsmodels_enabled(use_statsmodels)
    coefficients = fit_sensitivity(long_rows, enabled) if enabled else None
    rq3 = analyze_rq3(rq3_fields, rq3_rows) if rq3_path else None
    rq4 = analyze_rq4(knowledge) if knowledge_path else None

    out_dir.mkdir(parents=True, exist_ok=True)
    _write_core_tables(out_dir, prepared, summaries, rq1, items, rq2_rows, kappa, long_rows)
    if coefficients is not None:
        _write_coefficients(out_dir / "sensitivity_coefficients.csv", coefficients)
    if rq3 is not None:
        _write_rq3(out_dir, rq3)
    if rq4 is not None:
        _write_rq4(out_dir, rq4)
    report = out_dir / "analysis_report.md"
    report.write_text(
        render_report(
            prepared=prepared,
            summaries=summaries,
            rq1=rq1,
            items=items,
            coder_info=coder_info,
            rq2_rows=rq2_rows,
            kappa=kappa,
            codes=codes,
            scored=scored,
            coefficients=coefficients,
            statsmodels_enabled=enabled,
            rq2_model_note=_rq2_model_note(long_rows) if enabled else "",
            rq3=rq3,
            rq3_provided=rq3_path is not None,
            rq4=rq4,
            rq4_provided=knowledge_path is not None,
        ),
        encoding="utf-8",
    )
    return report


def prepare_ratings(fields: list[str], rows: list[dict]) -> dict:
    missing = [name for name in REQUIRED_RATINGS if name not in fields]
    if missing:
        raise AnalysisError("ratings.csv 缺少列：" + "、".join(missing))
    scored = []
    skip_counts: Counter[str] = Counter()
    failures = {"graph": 0, "baseline": 0}
    n_practice = 0
    n_missing_scores = 0
    n_other_status = 0
    n_unknown_outcome = 0
    n_id_from_session = 0
    n_out_of_range = 0
    nonpractice_ids: set[str] = set()
    for row in rows:
        phase = row["phase"].strip()
        if phase == "practice":
            n_practice += 1
            if row["participant_id"].strip() == "":
                n_id_from_session += 1
            continue
        participant_id, replaced = _participant_id(row)
        if replaced:
            n_id_from_session += 1
        nonpractice_ids.add(participant_id)
        status = row["status"].strip()
        if status == "skipped":
            reason = row["skip_reason"].strip() or "(empty)"
            skip_counts[reason] += 1
            continue
        if status != "submitted":
            n_other_status += 1
            continue
        if _flag(row["graph_failed"]):
            failures["graph"] += 1
        if _flag(row["baseline_failed"]):
            failures["baseline"] += 1
        scores = {
            "graph_upa": _number(row["graph_upa"]),
            "graph_upc": _number(row["graph_upc"]),
            "baseline_upa": _number(row["baseline_upa"]),
            "baseline_upc": _number(row["baseline_upc"]),
        }
        if any(value is None for value in scores.values()):
            n_missing_scores += 1
            continue
        if any(value < 1 or value > 5 for value in scores.values()):
            n_out_of_range += 1
        outcome, unknown = _resolve_outcome(row["rule_outcome"], scores)
        if unknown:
            n_unknown_outcome += 1
        turn = _turn(row["turn"])
        session_id = row["session_id"].strip()
        scored.append({
            "session_id": session_id,
            "participant_id": participant_id,
            "phase": phase,
            "turn": turn,
            "question_id": f"{session_id}:{turn}",
            **scores,
            "delta_upa": scores["graph_upa"] - scores["baseline_upa"],
            "delta_upc": scores["graph_upc"] - scores["baseline_upc"],
            "rule_outcome": outcome,
        })
    scored_ids = {question["participant_id"] for question in scored}
    per_person = Counter(question["participant_id"] for question in scored)
    phase_counts = Counter(question["phase"] for question in scored)
    overview = {
        "n_participants": len(scored_ids),
        "n_sessions": len({question["session_id"] for question in scored}),
        "n_scored": len(scored),
        "questions_per_participant_min": min(per_person.values()) if per_person else "",
        "questions_per_participant_max": max(per_person.values()) if per_person else "",
        "n_practice_rows": n_practice,
        "n_skipped": sum(skip_counts.values()),
        "n_submitted_missing_scores": n_missing_scores,
        "n_other_status": n_other_status,
        "n_participants_without_scores": len(nonpractice_ids - scored_ids),
        "n_unknown_outcome": n_unknown_outcome,
        "n_id_from_session": n_id_from_session,
        "n_out_of_range": n_out_of_range,
    }
    for phase, count in sorted(phase_counts.items()):
        overview[f"phase:{phase}"] = count
    return {
        "scored": scored,
        "overview": overview,
        "skips": sorted(skip_counts.items()),
        "failures": failures,
    }


def participant_summaries(questions: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for question in questions:
        grouped[question["participant_id"]].append(question)
    rows = []
    for participant_id in sorted(grouped):
        items = grouped[participant_id]
        n = len(items)
        known = [item for item in items if item["rule_outcome"] in OUTCOMES]
        counts = {name: sum(item["rule_outcome"] == name for item in known) for name in OUTCOMES}
        n_out = len(known)
        rates = {name: (counts[name] / n_out if n_out else None) for name in OUTCOMES}
        win_minus_loss = None if rates["graph"] is None else rates["graph"] - rates["baseline"]
        rows.append({
            "participant_id": participant_id,
            "n": n,
            "delta_upa": sum(item["delta_upa"] for item in items) / n,
            "delta_upc": sum(item["delta_upc"] for item in items) / n,
            "n_graph": counts["graph"],
            "n_baseline": counts["baseline"],
            "n_tie": counts["tie"],
            "n_both_bad": counts["both_bad"],
            "rate_graph": rates["graph"],
            "rate_baseline": rates["baseline"],
            "rate_tie": rates["tie"],
            "rate_both_bad": rates["both_bad"],
            "win_minus_loss": win_minus_loss,
        })
    return rows


def item_descriptives(questions: list[dict], type_map: dict | None) -> list[dict]:
    rows = [_item_row("all", "all", questions)]
    for phase in sorted({question["phase"] for question in questions}):
        subset = [question for question in questions if question["phase"] == phase]
        rows.append(_item_row("phase", phase, subset))
    if type_map is not None:
        for label in QUESTION_TYPES:
            subset = [question for question in questions if type_map.get((question["session_id"], question["turn"]), "") == label]
            if subset:
                rows.append(_item_row("question_type", label, subset))
        unlabeled = [question for question in questions if not type_map.get((question["session_id"], question["turn"]), "")]
        if unlabeled:
            rows.append(_item_row("question_type", "(unlabeled)", unlabeled))
    return rows


def score_long(questions: list[dict], type_map: dict | None) -> list[dict]:
    rows = []
    ordered = sorted(questions, key=lambda question: (question["session_id"], _turn_key(question["turn"])))
    for question in ordered:
        question_type = ""
        if type_map is not None:
            question_type = type_map.get((question["session_id"], question["turn"]), "")
        for method in ("baseline", "graph"):
            rows.append({
                "participant_id": question["participant_id"],
                "session_id": question["session_id"],
                "question_id": question["question_id"],
                "turn": question["turn"],
                "phase": question["phase"],
                "method": method,
                "upa": _intish(question[f"{method}_upa"]),
                "upc": _intish(question[f"{method}_upc"]),
                "question_type": question_type,
            })
    return rows


def fit_sensitivity(long_rows: list[dict], enabled: bool) -> list[dict] | None:
    if not enabled:
        return None
    if not long_rows:
        return []
    import pandas as pd
    import statsmodels.formula.api as smf
    from statsmodels.miscmodels.ordinal_model import OrderedModel

    frame = pd.DataFrame(long_rows).reset_index(drop=True)
    frame["method_graph"] = (frame["method"] == "graph").astype(float)
    frame["participant_id"] = frame["participant_id"].astype(str)
    frame["question_id"] = frame["question_id"].astype(str)
    rows: list[dict] = []
    for outcome in ("upa", "upc"):
        rows.extend(_fit_mixed(smf, frame, "mixedlm_rq1", outcome, f"{outcome} ~ method_graph", "method=baseline"))
    reference = rq2_reference(set(frame["question_type"]))
    if reference is None:
        rows.append({
            "model": "mixedlm_rq2",
            "outcome": "upa",
            "note": "题型少于 2 类，未拟合方法×题型",
        })
    else:
        subset = frame[frame["question_type"].isin(MODELED_TYPES)].copy()
        label = f"method=baseline, question_type={reference}"
        for outcome in ("upa", "upc"):
            formula = f"{outcome} ~ method_graph * C(question_type, Treatment(reference='{reference}'))"
            rows.extend(_fit_mixed(smf, subset, "mixedlm_rq2", outcome, formula, label))
    for outcome in ("upa", "upc"):
        rows.extend(_fit_ordinal(OrderedModel, frame, outcome))
    return rows


def analyze_rq3(fields: list[str], rows: list[dict]) -> dict:
    working = rows
    if "phase" in fields:
        working = [row for row in working if row.get("phase", "").strip() != "practice"]
    if "status" in fields:
        working = [row for row in working if row.get("status", "").strip() == "submitted"]
    segment = _rq3_segments(fields, working)
    association = _rq3_association(fields, working)
    length = _rq3_length(fields, working)
    return {"segment": segment, "association": association, "length": length}


def analyze_rq4(rows: list[dict]) -> dict:
    used = []
    n_other_source = 0
    n_bad_score = 0
    for row in rows:
        score = _number(row.get("score", ""))
        if score is None:
            n_bad_score += 1
            continue
        source = row.get("source", "").strip()
        if source not in {"pattern", "omniquery"}:
            n_other_source += 1
            continue
        used.append({
            "participant_id": row.get("participant_id", "").strip(),
            "source": source,
            "subtype": row.get("subtype", "").strip(),
            "time_quartile": row.get("time_quartile", "").strip(),
            "score": score,
        })
    by_person: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"pattern": [], "omniquery": []})
    for row in used:
        by_person[row["participant_id"]][row["source"]].append(row["score"])
    deltas = []
    n_one_sided = 0
    for participant_id in sorted(by_person):
        pattern = by_person[participant_id]["pattern"]
        omniquery = by_person[participant_id]["omniquery"]
        if not pattern or not omniquery:
            n_one_sided += 1
            continue
        mean_pattern = sum(pattern) / len(pattern)
        mean_omniquery = sum(omniquery) / len(omniquery)
        deltas.append({
            "participant_id": participant_id,
            "n_pattern": len(pattern),
            "n_omniquery": len(omniquery),
            "mean_pattern": mean_pattern,
            "mean_omniquery": mean_omniquery,
            "delta": mean_pattern - mean_omniquery,
        })
    test = signed_rank_test([row["delta"] for row in deltas])
    test["endpoint"] = "pattern_minus_omniquery"
    return {
        "deltas": deltas,
        "test": test,
        "subtypes": _describe_groups((row for row in used if row["source"] == "pattern"), "subtype"),
        "quartiles": _describe_cross(used),
        "n_other_source": n_other_source,
        "n_bad_score": n_bad_score,
        "n_one_sided": n_one_sided,
    }


def render_report(**context) -> str:
    prepared = context["prepared"]
    overview = prepared["overview"]
    lines = ["# 用户实验分析", "", "## 样本", ""]
    n_participants = overview["n_participants"]
    if n_participants:
        span = f"{overview['questions_per_participant_min']}–{overview['questions_per_participant_max']}"
    else:
        span = "—"
    lines.append(f"计分参与者 {n_participants} 人，每人有效题数 {span}。")
    phase_bits = [f"{key.split(':', 1)[1]} {value}" for key, value in overview.items() if key.startswith("phase:")]
    lines.append("各 phase 有效题数：" + ("，".join(phase_bits) if phase_bits else "—") + "。")
    lines.append(f"练习行 {overview['n_practice_rows']}。")
    lines.append(f"跳过 {overview['n_skipped']} 题。")
    for reason, count in prepared["skips"]:
        lines.append(f"- {reason}：{count}")
    failures = prepared["failures"]
    lines.append(f"生成失败：graph {failures['graph']}，baseline {failures['baseline']}。失败题仍计入有效题。")
    lines.append(f"已提交但缺分数 {overview['n_submitted_missing_scores']}。")
    if overview["n_out_of_range"]:
        lines.append(f"分数超出 1–5 的题 {overview['n_out_of_range']}。")
    if overview["n_unknown_outcome"]:
        lines.append(f"无法识别的 rule_outcome {overview['n_unknown_outcome']}，这些题不进入胜负比例。")
    if overview["n_id_from_session"]:
        lines.append(f"用 session_id 代替空 participant_id 的行 {overview['n_id_from_session']}。")
    if overview["n_participants_without_scores"]:
        lines.append(f"非练习行里没有有效计分题的参与者 {overview['n_participants_without_scores']}。")
    lines.extend(["", "## RQ1 主终点 ΔUPA", ""])
    lines.append(f"零差处理：zero_method={ZERO_METHOD}（scipy 默认：丢掉零差后再排名）。预设 α = 0.05。")
    lines.append("每人先对全部有效题求 graph − baseline 的平均，再对这些人均差做双侧 Wilcoxon。")
    lines.append("")
    lines.append(_format_test(context["rq1"]["delta_upa"]))
    lines.extend(["", "## RQ1 ΔUPC", "", "次要。算法与 ΔUPA 相同。", ""])
    lines.append(_format_test(context["rq1"]["delta_upc"]))
    lines.extend(["", "## RQ1 规则胜负", "", "次要。检验量是每人的胜率减负率。平与 both_bad 计入分母，不计入这个差。", ""])
    lines.append(_format_test(context["rq1"]["win_minus_loss"]))
    lines.extend(["", "## 题级描述", "", "每道有效计分题等权。准确率是 UPA ≥ 4 的比例。胜、负、平、both_bad 是题数百分比。", ""])
    lines.append(_item_markdown(context["items"]))
    lines.extend(["", "## RQ2", ""])
    lines.extend(_rq2_markdown(context))
    lines.extend(["", "## 题级敏感性模型", ""])
    lines.extend(_sensitivity_markdown(context))
    lines.extend(["", "## RQ3", ""])
    lines.extend(_rq3_markdown(context["rq3"]) if context["rq3_provided"] else ["未提供 rq3_questions.csv，跳过 RQ3。"])
    lines.extend(["", "## RQ4", ""])
    lines.extend(_rq4_markdown(context["rq4"]) if context["rq4_provided"] else ["未提供 knowledge_ratings.csv，跳过 RQ4。"])
    lines.extend([
        "",
        "## 分析层级",
        "",
        "- 主终点：RQ1 参与者层面 ΔUPA 的 Wilcoxon。",
        "- 次要：RQ1 的 ΔUPC；RQ1 的胜率减负率；RQ2 三类题上的 ΔUPA（Holm，主编码者）；RQ4 的 pattern 减 omniquery。",
        "- 探索性：题级描述表；RQ2 的 ΔUPC、胜率减负率，以及 other；第二位编码者的 RQ2；线性混合模型与序数 logit；RQ3 的时段覆盖、联想分层和回答字数。",
        "",
    ])
    return "\n".join(lines)


def _finite(values) -> np.ndarray:
    arr = np.asarray(list(values), dtype=float)
    if arr.size == 0:
        return arr
    return arr[np.isfinite(arr)]


def _nonzero(values) -> np.ndarray:
    arr = _finite(values)
    if arr.size == 0:
        return arr
    return arr[arr != 0]


def _signed_ranks(diffs: np.ndarray) -> tuple[float, float]:
    ranks = stats.rankdata(np.abs(diffs), method="average")
    w_plus = float(ranks[diffs > 0].sum()) if np.any(diffs > 0) else 0.0
    w_minus = float(ranks[diffs < 0].sum()) if np.any(diffs < 0) else 0.0
    return w_plus, w_minus


def _number(value) -> float | None:
    text = str(value).strip() if value is not None else ""
    if text == "":
        return None
    number = float(text)
    if not math.isfinite(number):
        return None
    return number


def _flag(value) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes"}


def _turn(value) -> str:
    text = str(value).strip()
    number = _number(text)
    if number is not None and number == int(number):
        return str(int(number))
    return text


def _turn_key(turn: str):
    if turn.isdigit():
        return (0, int(turn))
    return (1, turn)


def _participant_id(row: dict) -> tuple[str, bool]:
    participant_id = row["participant_id"].strip()
    if participant_id:
        return participant_id, False
    return row["session_id"].strip(), True


def _resolve_outcome(raw: str, scores: dict) -> tuple[str, bool]:
    text = raw.strip()
    if text == "":
        resolved = rule_outcome(
            {"upa": scores["graph_upa"], "upc": scores["graph_upc"]},
            {"upa": scores["baseline_upa"], "upc": scores["baseline_upc"]},
        )
        return resolved, False
    if text in OUTCOMES:
        return text, False
    return text, True


def _intish(value: float):
    if float(value) == int(value):
        return int(value)
    return float(value)


def _column_test(summaries: list[dict], field: str) -> dict:
    result = signed_rank_test(row[field] for row in summaries if row[field] is not None)
    result["endpoint"] = field
    return result


def _item_row(slice_name: str, level: str, questions: list[dict]) -> dict:
    n = len(questions)
    row = {
        "slice": slice_name,
        "level": level,
        "n": n,
        "graph_upa_mean": None,
        "baseline_upa_mean": None,
        "graph_upc_mean": None,
        "baseline_upc_mean": None,
        "graph_acc": None,
        "baseline_acc": None,
        "pct_graph": None,
        "pct_baseline": None,
        "pct_tie": None,
        "pct_both_bad": None,
    }
    if n == 0:
        return row
    for key in ("graph_upa", "baseline_upa", "graph_upc", "baseline_upc"):
        row[f"{key}_mean"] = sum(question[key] for question in questions) / n
    row["graph_acc"] = sum(question["graph_upa"] >= 4 for question in questions) / n
    row["baseline_acc"] = sum(question["baseline_upa"] >= 4 for question in questions) / n
    for name in OUTCOMES:
        row[f"pct_{name}"] = 100 * sum(question["rule_outcome"] == name for question in questions) / n
    return row


def _load_codes(path: Path | None, primary_coder: str | None) -> tuple[dict, dict]:
    info = {"primary": None, "secondary": None, "note": "", "empty": False}
    if path is None:
        return {}, info
    fields, rows = load_table(path)
    missing = [name for name in ("session_id", "turn", "type") if name not in fields]
    if missing:
        raise AnalysisError("题型编码缺少列：" + "、".join(missing))
    codes = {}
    for line_no, row in enumerate(rows, start=2):
        question_type = row["type"].strip()
        if question_type not in QUESTION_TYPES:
            raise AnalysisError(f"题型编码第 {line_no} 行的 type 无法识别：{question_type}")
        coder = row.get("coder", "default")
        coder = str(coder).strip() or "default"
        key = (row["session_id"].strip(), _turn(row["turn"]), coder)
        previous = codes.get(key)
        if previous is not None and previous != question_type:
            raise AnalysisError(f"题型编码第 {line_no} 行与已有标签冲突：{key[0]} turn {key[1]} {coder}")
        codes[key] = question_type
    if not codes:
        info["empty"] = True
        info["note"] = "编码表没有数据行。"
        return codes, info
    names = sorted({coder for _, _, coder in codes})
    info["primary"], info["secondary"], info["note"] = _choose_coders(names, primary_coder)
    return codes, info


def _choose_coders(names: list[str], primary: str | None) -> tuple[str, str | None, str]:
    if primary is not None and primary not in names:
        raise AnalysisError(f"主编码者 {primary} 不在编码表里")
    if len(names) == 1:
        return names[0], None, ""
    if len(names) == 2:
        if primary is None:
            return names[0], names[1], f"未指定主编码者，按名字排序后使用 {names[0]}。"
        secondary = names[0] if names[1] == primary else names[1]
        return primary, secondary, ""
    if primary is None:
        raise AnalysisError("编码者超过两位，请用 --primary-coder 指定主编码者")
    others = [name for name in names if name != primary]
    unused = f"其余编码者未使用：{'、'.join(others[1:])}。" if len(others) > 1 else ""
    return primary, others[0], unused


def _load_knowledge(path: Path | None) -> list[dict]:
    if path is None:
        return []
    fields, rows = load_table(path)
    missing = [name for name in REQUIRED_KNOWLEDGE if name not in fields]
    if missing:
        raise AnalysisError("knowledge_ratings.csv 缺少列：" + "、".join(missing))
    return rows


def _type_map(codes: dict, coder: str) -> dict:
    return {(session_id, turn): question_type for (session_id, turn, name), question_type in codes.items() if name == coder}


def _kappa_labels(codes: dict, coder_a: str, coder_b: str) -> tuple[list[str], list[str]]:
    left = _type_map(codes, coder_a)
    right = _type_map(codes, coder_b)
    keys = sorted(set(left) & set(right))
    return [left[key] for key in keys], [right[key] for key in keys]


def _rq2_block(questions: list[dict], codes: dict, coder: str, role: str) -> list[dict]:
    type_map = _type_map(codes, coder)
    grouped = {
        question_type: [question for question in questions if type_map.get((question["session_id"], question["turn"]), "") == question_type]
        for question_type in QUESTION_TYPES
    }
    summaries = {question_type: participant_summaries(items) for question_type, items in grouped.items()}
    rows = []
    for endpoint in ENDPOINTS:
        tests = {question_type: _column_test(summaries[question_type], endpoint) for question_type in QUESTION_TYPES}
        adjusted = holm_adjust({question_type: tests[question_type]["p"] for question_type in MODELED_TYPES})
        for question_type in QUESTION_TYPES:
            result = dict(tests[question_type])
            result.update({
                "coder": coder,
                "coder_role": role,
                "question_type": question_type,
                "endpoint": endpoint,
                "p_holm": adjusted[question_type] if question_type in MODELED_TYPES else None,
            })
            rows.append(result)
    return rows


def _statsmodels_enabled(flag: bool | None) -> bool:
    if flag is False:
        return False
    return importlib.util.find_spec("statsmodels") is not None


def _rq2_model_note(long_rows: list[dict]) -> str:
    if rq2_reference({row["question_type"] for row in long_rows}) is None:
        return "题型少于 2 类，未拟合方法×题型。"
    return ""


def _fit_mixed(smf, frame, model_name: str, outcome: str, formula: str, reference: str) -> list[dict]:
    meta = {
        "model": model_name,
        "outcome": outcome,
        "reference": reference,
        "n_obs": int(len(frame)),
        "n_participants": int(frame["participant_id"].nunique()),
        "n_questions": int(frame["question_id"].nunique()),
        "se_type": "wald",
    }
    try:
        fitted = smf.mixedlm(
            formula,
            frame,
            groups="participant_id",
            re_formula="1",
            vc_formula={"question": "0 + C(question_id)"},
        ).fit(reml=True, method="lbfgs", disp=False)
    except Exception as exc:
        return [{**meta, "note": f"拟合失败：{exc}"}]
    names = list(fitted.model.exog_names)
    coefs = np.asarray(fitted.fe_params, dtype=float).ravel()
    ses = np.asarray(fitted.bse_fe, dtype=float).ravel()
    participant_var = float(np.asarray(fitted.cov_re, dtype=float).ravel()[0])
    vcomp = np.asarray(getattr(fitted, "vcomp", []), dtype=float).ravel()
    question_var = float(vcomp[0]) if vcomp.size else None
    residual = float(fitted.scale)
    converged = bool(fitted.converged)
    rows = []
    for name, coef, se in zip(names, coefs, ses):
        z_value, p_value = _wald(float(coef), float(se))
        rows.append({
            **meta,
            "term": name,
            "coef": float(coef),
            "se": float(se),
            "z": z_value,
            "p": p_value,
            "participant_var": participant_var,
            "question_var": question_var,
            "residual_var": residual,
            "converged": converged,
            "note": "",
        })
    return rows


def _fit_ordinal(ordered_model, frame, outcome: str) -> list[dict]:
    meta = {
        "model": "ordinal",
        "outcome": outcome,
        "reference": "method=baseline",
        "n_obs": int(len(frame)),
        "n_participants": int(frame["participant_id"].nunique()),
        "n_questions": int(frame["question_id"].nunique()),
    }
    try:
        model = ordered_model(frame[outcome].astype(float), frame[["method_graph"]], distr="logit")
        point = model.fit(method="bfgs", disp=False)
        used = point
        se_type = "model"
        note = ""
        if meta["n_participants"] >= 2:
            try:
                used = point.get_robustcov_results(
                    cov_type="cluster",
                    groups=frame["participant_id"].to_numpy(),
                    use_t=False,
                )
                se_type = "cluster"
            except Exception as exc:
                note = f"聚类标准误失败，改用模型标准误：{exc}"
        else:
            note = "聚类数少于 2，使用模型标准误"
        params = np.asarray(point.params, dtype=float).ravel()
        ses = np.asarray(used.bse, dtype=float).ravel()
        if ses.size != params.size:
            ses = np.asarray(point.bse, dtype=float).ravel()
            se_type = "model"
            note = note or "聚类标准误与系数长度不一致，改用模型标准误"
        exog_names = list(model.exog_names)
        converged = True
        retvals = getattr(point, "mle_retvals", None)
        if isinstance(retvals, dict) and "converged" in retvals:
            converged = bool(retvals["converged"])
        rows = []
        for name, coef, se in zip(exog_names, params, ses):
            z_value, p_value = _wald(float(coef), float(se))
            rows.append({
                **meta,
                "term": name,
                "coef": float(coef),
                "se": float(se),
                "z": z_value,
                "p": p_value,
                "se_type": se_type,
                "converged": converged,
                "note": note,
            })
        cuts = np.asarray(model.transform_threshold_params(params), dtype=float)
        interior = [float(value) for value in cuts if math.isfinite(float(value))]
        levels = sorted({_intish(value) for value in frame[outcome].tolist()})
        if len(levels) >= 2 and len(interior) == len(levels) - 1:
            labels = [f"cut:{levels[index]}|{levels[index + 1]}" for index in range(len(interior))]
        else:
            labels = [f"cut_{index + 1}" for index in range(len(interior))]
        for label, cut in zip(labels, interior):
            rows.append({**meta, "term": label, "coef": cut, "se_type": se_type, "converged": converged, "note": note})
        return rows
    except Exception as exc:
        return [{**meta, "note": f"拟合失败：{exc}"}]


def _wald(coef: float, se: float) -> tuple[float | None, float | None]:
    if not math.isfinite(coef) or not math.isfinite(se) or se == 0:
        return None, None
    z_value = coef / se
    return z_value, float(2 * stats.norm.sf(abs(z_value)))


def _person_of(row: dict, fields: list[str]) -> str:
    if "participant_id" in fields and row.get("participant_id", "").strip():
        return row["participant_id"].strip()
    if "session_id" in fields:
        return row.get("session_id", "").strip()
    return ""


def _rq3_segments(fields: list[str], rows: list[dict]) -> dict:
    needed = ["question_type", "graph_cited_segments", "baseline_cited_segments"]
    missing = [name for name in needed if name not in fields]
    if "participant_id" not in fields and "session_id" not in fields:
        missing.append("participant_id")
    if missing:
        return {"skipped": missing, "deltas": [], "test": None}
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row.get("question_type", "").strip() != "aggregation":
            continue
        graph_segments = _number(row.get("graph_cited_segments", ""))
        baseline_segments = _number(row.get("baseline_cited_segments", ""))
        if graph_segments is None or baseline_segments is None:
            continue
        participant_id = _person_of(row, fields)
        if not participant_id:
            continue
        grouped[participant_id].append(graph_segments - baseline_segments)
    deltas = [
        {"participant_id": participant_id, "n": len(values), "delta": sum(values) / len(values)}
        for participant_id, values in sorted(grouped.items())
    ]
    test = signed_rank_test(row["delta"] for row in deltas)
    test["endpoint"] = "cited_segments"
    return {"skipped": [], "deltas": deltas, "test": test}


def _rq3_association(fields: list[str], rows: list[dict]) -> dict:
    needed = ["question_type", "has_unique_assoc_cited", "graph_upa", "graph_upc", "baseline_upa", "baseline_upc"]
    missing = [name for name in needed if name not in fields]
    if missing:
        return {"skipped": missing, "rows": []}
    buckets: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        flag = _tri_flag(row.get("has_unique_assoc_cited", ""))
        scores = [_number(row.get(name, "")) for name in ("graph_upa", "graph_upc", "baseline_upa", "baseline_upc")]
        if flag is None or any(score is None for score in scores):
            continue
        question_type = row.get("question_type", "").strip() or "(unlabeled)"
        buckets[(question_type, "1" if flag else "0")].append({
            "delta_upa": scores[0] - scores[2],
            "delta_upc": scores[1] - scores[3],
        })
    described = []
    for key in sorted(buckets):
        items = buckets[key]
        described.append({
            "question_type": key[0],
            "has_unique_assoc_cited": key[1],
            "n": len(items),
            "delta_upa_mean": sum(item["delta_upa"] for item in items) / len(items),
            "delta_upa_median": float(np.median([item["delta_upa"] for item in items])),
            "delta_upc_mean": sum(item["delta_upc"] for item in items) / len(items),
            "delta_upc_median": float(np.median([item["delta_upc"] for item in items])),
        })
    return {"skipped": [], "rows": described}


def _rq3_length(fields: list[str], rows: list[dict]) -> dict:
    described = []
    missing = []
    for method, column in (("graph", "graph_answer_chars"), ("baseline", "baseline_answer_chars")):
        if column not in fields:
            missing.append(column)
            continue
        values = [value for value in (_number(row.get(column, "")) for row in rows) if value is not None]
        if not values:
            continue
        described.append({
            "method": method,
            "n": len(values),
            "median": float(np.median(values)),
            "prop_over_150": sum(value > 150 for value in values) / len(values),
        })
    return {"skipped": missing, "rows": described}


def _tri_flag(value) -> bool | None:
    text = str(value).strip().lower()
    if text in {"1", "true", "yes"}:
        return True
    if text in {"0", "false", "no"}:
        return False
    return None


def _describe_groups(rows, key: str) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        label = row[key] or "(empty)"
        grouped[label].append(row)
    order = [name for name in ("stable", "contextual", "evolving") if name in grouped]
    order.extend(sorted(name for name in grouped if name not in order))
    return [_group_row(label, grouped[label], "participant_id") | {"subtype": label} for label in order]


def _describe_cross(rows: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        quartile = row["time_quartile"] or "(empty)"
        grouped[(row["source"], quartile)].append(row)
    described = []
    for source, quartile in sorted(grouped):
        described.append(_group_row(quartile, grouped[(source, quartile)], "participant_id") | {
            "source": source,
            "time_quartile": quartile,
        })
    return described


def _group_row(label: str, rows: list[dict], person_key: str) -> dict:
    by_person: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        by_person[row[person_key]].append(row["score"])
    person_means = [sum(values) / len(values) for values in by_person.values()]
    scores = [row["score"] for row in rows]
    return {
        "n_items": len(rows),
        "n_participants": len(by_person),
        "item_mean": sum(scores) / len(scores),
        "participant_mean": sum(person_means) / len(person_means),
    }


def _write_core_tables(out_dir, prepared, summaries, rq1, items, rq2_rows, kappa, long_rows) -> None:
    overview = prepared["overview"]
    _write_table(out_dir / "sample_overview.csv", ["key", "value"], [{"key": key, "value": value} for key, value in overview.items()])
    _write_table(out_dir / "skip_reasons.csv", ["skip_reason", "n"], [{"skip_reason": reason, "n": count} for reason, count in prepared["skips"]])
    _write_table(
        out_dir / "failure_counts.csv",
        ["side", "n"],
        [{"side": "graph", "n": prepared["failures"]["graph"]}, {"side": "baseline", "n": prepared["failures"]["baseline"]}],
    )
    _write_table(
        out_dir / "participant_deltas.csv",
        ["participant_id", "n", "delta_upa", "delta_upc", "n_graph", "n_baseline", "n_tie", "n_both_bad", "rate_graph", "rate_baseline", "rate_tie", "rate_both_bad", "win_minus_loss"],
        summaries,
    )
    _write_table(out_dir / "rq1_tests.csv", list(TEST_FIELDS), [rq1[endpoint] for endpoint in ENDPOINTS])
    _write_table(
        out_dir / "item_descriptives.csv",
        ["slice", "level", "n", "graph_upa_mean", "baseline_upa_mean", "graph_upc_mean", "baseline_upc_mean", "graph_acc", "baseline_acc", "pct_graph", "pct_baseline", "pct_tie", "pct_both_bad"],
        items,
    )
    if rq2_rows:
        _write_table(
            out_dir / "rq2_tests.csv",
            ["coder", "coder_role", "question_type", "endpoint", "n", "n_zero", "n_nonzero", "median", "mean", "w_plus", "w_minus", "statistic", "p", "p_holm", "effect", "zero_method", "small_sample"],
            rq2_rows,
        )
    if kappa is not None:
        _write_table(out_dir / "kappa.csv", ["coder_a", "coder_b", "n", "n_agree", "p_o", "p_e", "kappa"], [kappa])
    _write_table(
        out_dir / "score_long.csv",
        ["participant_id", "session_id", "question_id", "turn", "phase", "method", "upa", "upc", "question_type"],
        long_rows,
    )


def _write_coefficients(path: Path, rows: list[dict]) -> None:
    _write_table(
        path,
        ["model", "outcome", "term", "coef", "se", "z", "p", "participant_var", "question_var", "residual_var", "converged", "se_type", "n_obs", "n_participants", "n_questions", "reference", "note"],
        rows,
    )


def _write_rq3(out_dir: Path, rq3: dict) -> None:
    segment = rq3["segment"]
    if not segment["skipped"]:
        _write_table(out_dir / "rq3_segment_deltas.csv", ["participant_id", "n", "delta"], segment["deltas"])
        _write_table(out_dir / "rq3_segment_tests.csv", list(TEST_FIELDS), [segment["test"]])
    association = rq3["association"]
    if not association["skipped"]:
        _write_table(
            out_dir / "rq3_assoc_descriptives.csv",
            ["question_type", "has_unique_assoc_cited", "n", "delta_upa_mean", "delta_upa_median", "delta_upc_mean", "delta_upc_median"],
            association["rows"],
        )
    if rq3["length"]["rows"]:
        _write_table(out_dir / "rq3_answer_length.csv", ["method", "n", "median", "prop_over_150"], rq3["length"]["rows"])


def _write_rq4(out_dir: Path, rq4: dict) -> None:
    _write_table(
        out_dir / "rq4_participant_deltas.csv",
        ["participant_id", "n_pattern", "n_omniquery", "mean_pattern", "mean_omniquery", "delta"],
        rq4["deltas"],
    )
    _write_table(out_dir / "rq4_tests.csv", list(TEST_FIELDS), [rq4["test"]])
    _write_table(
        out_dir / "rq4_by_subtype.csv",
        ["subtype", "n_items", "n_participants", "item_mean", "participant_mean"],
        rq4["subtypes"],
    )
    _write_table(
        out_dir / "rq4_by_time_quartile.csv",
        ["source", "time_quartile", "n_items", "n_participants", "item_mean", "participant_mean"],
        rq4["quartiles"],
    )


def _write_table(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _cell(row.get(key)) for key in fieldnames})


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, np.floating):
        value = float(value)
    elif isinstance(value, np.integer):
        value = int(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.6f}"
    return str(value)


def _fmt(value, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, (float, np.floating)) and not math.isfinite(float(value)):
        return "—"
    return f"{float(value):.{digits}f}"


def _fmt_p(value) -> str:
    if value is None or not math.isfinite(float(value)):
        return "—"
    if float(value) < 0.0001:
        return f"{float(value):.2e}"
    return f"{float(value):.4f}"


def _fmt_pct(value) -> str:
    if value is None:
        return "—"
    return f"{float(value):.1f}%"


def _format_test(result: dict) -> str:
    lines = [
        f"人数 {result['n']}，其中非零 {result['n_nonzero']}。",
        f"中位数 {_fmt(result['median'])}，均值 {_fmt(result['mean'])}，匹配秩二列相关 {_fmt(result['effect'])}。",
        f"W+ {_fmt(result['w_plus'])}，W- {_fmt(result['w_minus'])}，statistic {_fmt(result['statistic'])}，p {_fmt_p(result['p'])}。",
    ]
    if result["note"]:
        lines.append(result["note"] if result["note"].endswith("。") else result["note"] + "。")
    if result["small_sample"] and result["n"] > 0:
        lines.append(SMALL_SAMPLE)
    return "\n".join(lines)


def _item_markdown(items: list[dict]) -> str:
    score_header = ["切片", "题数", "图谱 UPA", "滑窗 UPA", "图谱 UPC", "滑窗 UPC", "图谱准确率", "滑窗准确率"]
    outcome_header = ["切片", "题数", "图谱胜", "滑窗胜", "平", "both_bad"]
    score_rows = []
    outcome_rows = []
    for item in items:
        label = _slice_label(item)
        score_rows.append([
            label,
            str(item["n"]),
            _fmt(item["graph_upa_mean"]),
            _fmt(item["baseline_upa_mean"]),
            _fmt(item["graph_upc_mean"]),
            _fmt(item["baseline_upc_mean"]),
            _fmt_pct(None if item["graph_acc"] is None else item["graph_acc"] * 100),
            _fmt_pct(None if item["baseline_acc"] is None else item["baseline_acc"] * 100),
        ])
        outcome_rows.append([
            label,
            str(item["n"]),
            _fmt_pct(item["pct_graph"]),
            _fmt_pct(item["pct_baseline"]),
            _fmt_pct(item["pct_tie"]),
            _fmt_pct(item["pct_both_bad"]),
        ])
    return "表 2 口径\n\n" + _md_table(score_header, score_rows) + "\n\n表 3 口径\n\n" + _md_table(outcome_header, outcome_rows)


def _slice_label(item: dict) -> str:
    if item["slice"] == "all":
        return "全部"
    if item["slice"] == "phase":
        return f"phase {item['level']}"
    return f"题型 {item['level']}"


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    head = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([head, rule, *body])


def _rq2_markdown(context: dict) -> list[str]:
    info = context["coder_info"]
    if info["primary"] is None:
        if info["empty"]:
            return [info["note"] + "跳过 RQ2 和按题型的题级表。"]
        return ["未提供题型编码，跳过 RQ2 和按题型的题级表。"]
    lines = [f"主编码者 {info['primary']}。"]
    if info["note"]:
        lines.append(info["note"])
    lines.append("某人在某类上没有题，则该类不含此人。direct、aggregation、knowledge 的 p 按终点分族做 Holm 校正。other 不进入校正。")
    unlabeled = _unlabeled_count(context["scored"], context["codes"], info["primary"])
    lines.append(f"主编码者没有标签的计分题 {unlabeled}。")
    lines.append("")
    lines.append(_rq2_table(context["rq2_rows"], "primary"))
    if info["secondary"] is None:
        lines.extend(["", "只有一位编码者，未计算 κ，未做第二编码者敏感性分析。"])
        return lines
    kappa = context["kappa"]
    lines.extend(["", f"Cohen's κ = {_fmt(kappa['kappa'])}（n = {kappa['n']}，p_o = {_fmt(kappa['p_o'])}，p_e = {_fmt(kappa['p_e'])}）。"])
    lines.extend(["", f"第二位编码者 {info['secondary']} 的标签重做 RQ2。", ""])
    lines.append(_rq2_table(context["rq2_rows"], "secondary"))
    return lines


def _unlabeled_count(questions: list[dict], codes: dict, coder: str) -> int:
    type_map = _type_map(codes, coder)
    return sum(not type_map.get((question["session_id"], question["turn"]), "") for question in questions)


def _rq2_table(rows: list[dict], role: str) -> str:
    selected = [row for row in rows if row["coder_role"] == role]
    table = _md_table(
        ["题型", "终点", "人数", "中位数", "均值", "效应量", "p", "Holm p"],
        [[
            row["question_type"],
            row["endpoint"],
            str(row["n"]),
            _fmt(row["median"]),
            _fmt(row["mean"]),
            _fmt(row["effect"]),
            _fmt_p(row["p"]),
            _fmt_p(row["p_holm"]),
        ] for row in selected],
    )
    notes = []
    for row in selected:
        if row["note"]:
            notes.append(f"{row['question_type']} / {row['endpoint']}：{row['note']}。")
        elif row["small_sample"] and row["n"] > 0:
            notes.append(f"{row['question_type']} / {row['endpoint']}：{SMALL_SAMPLE}")
    if not notes:
        return table
    return table + "\n\n" + "\n".join(notes)


def _sensitivity_markdown(context: dict) -> list[str]:
    lines = [
        "主敏感性把 UPA 与 UPC 当作连续结局，用 MixedLM（REML，lbfgs）。公式是 `score ~ method_graph`，`method_graph` 为 1 表示图谱、0 表示滑窗。参与者是随机截距。题目用 `vc_formula={\"question\": \"0 + C(question_id)\"}` 嵌在参与者内：同一题的两行共用一个题目方差成分。",
        "RQ2 只保留 direct、aggregation、knowledge，公式是 `method_graph * question_type`。参照题型按 direct、aggregation、knowledge 的顺序取第一个出现的。`method_graph` 的系数是参照题型上的均分差。",
        "序数稳健性是 OrderedModel 比例优势 logit，自变量只有 `method_graph`，不含题型交互。标准误按参与者聚类，不用参与者固定效应：每人题量小，固定效应会占用人内对比。p 用双侧正态近似。",
        "这两处都是探索性近似。线性模型把 5 级分数当成连续变量。序数模型不带题目随机效应。",
    ]
    if context["prepared"]["overview"]["n_participants"] < 6:
        lines.append("计分参与者不足 6 人。混合模型与聚类标准误若拟合，只作描述。")
    if not context["statsmodels_enabled"]:
        lines.append(MISSING_STATSMODELS)
        return lines
    if context["rq2_model_note"]:
        lines.append(context["rq2_model_note"])
    coefficients = context["coefficients"] or []
    if not coefficients:
        lines.append("没有计分题，未拟合。")
        return lines
    lines.append("")
    lines.append(_md_table(
        ["模型", "结局", "项", "系数", "标准误", "p", "备注"],
        [[
            row.get("model", ""),
            row.get("outcome", ""),
            row.get("term", "") or "—",
            _fmt(row.get("coef")),
            _fmt(row.get("se")),
            _fmt_p(row.get("p")),
            row.get("note", ""),
        ] for row in coefficients],
    ))
    return lines


def _rq3_markdown(rq3: dict) -> list[str]:
    lines = []
    segment = rq3["segment"]
    if segment["skipped"]:
        lines.append("引用时段覆盖：跳过，缺列 " + "、".join(segment["skipped"]) + "。")
    else:
        lines.append("引用时段覆盖（探索性）：聚合题上，每人 graph_cited_segments − baseline_cited_segments 的平均，再做 Wilcoxon。")
        lines.append("")
        lines.append(_format_test(segment["test"]))
    association = rq3["association"]
    lines.append("")
    if association["skipped"]:
        lines.append("联想与质量：跳过，缺列 " + "、".join(association["skipped"]) + "。")
    elif not association["rows"]:
        lines.append("联想与质量：没有同时具备分数和有无标记的题。")
    else:
        lines.append("联想与质量（描述，不做检验）：按题型比较有、无联想独有引用的题。")
        lines.append("")
        lines.append(_md_table(
            ["题型", "有独有引用", "题数", "ΔUPA 均值", "ΔUPA 中位数", "ΔUPC 均值", "ΔUPC 中位数"],
            [[
                row["question_type"],
                row["has_unique_assoc_cited"],
                str(row["n"]),
                _fmt(row["delta_upa_mean"]),
                _fmt(row["delta_upa_median"]),
                _fmt(row["delta_upc_mean"]),
                _fmt(row["delta_upc_median"]),
            ] for row in association["rows"]],
        ))
    length = rq3["length"]
    lines.append("")
    if length["skipped"] and not length["rows"]:
        lines.append("回答字数：跳过，缺列 " + "、".join(length["skipped"]) + "。")
    elif not length["rows"]:
        lines.append("回答字数：没有可解析的字数。")
    else:
        if length["skipped"]:
            lines.append("回答字数缺列 " + "、".join(length["skipped"]) + "。已有的一侧如下。")
        else:
            lines.append("回答字数：中位数，以及超过 150 字的比例。")
        lines.append("")
        lines.append(_md_table(
            ["方法", "题数", "中位数", "超过 150 字"],
            [[row["method"], str(row["n"]), _fmt(row["median"]), _fmt_pct(row["prop_over_150"] * 100)] for row in length["rows"]],
        ))
    return lines


def _rq4_markdown(rq4: dict) -> list[str]:
    lines = [
        "次要。每人 pattern 平均分减 omniquery 平均分，再做 Wilcoxon。",
        f"只有一侧分数的参与者 {rq4['n_one_sided']}，不进入检验。其他 source {rq4['n_other_source']} 条。",
        "",
        _format_test(rq4["test"]),
        "",
        "pattern 按 subtype 描述，不做检验。",
        "",
    ]
    if rq4["subtypes"]:
        lines.append(_md_table(
            ["subtype", "条数", "人数", "条级均值", "人级均值"],
            [[row["subtype"], str(row["n_items"]), str(row["n_participants"]), _fmt(row["item_mean"]), _fmt(row["participant_mean"])] for row in rq4["subtypes"]],
        ))
    else:
        lines.append("没有 pattern 分数。")
    lines.extend(["", "按 source 与 time_quartile 描述。", ""])
    if rq4["quartiles"]:
        lines.append(_md_table(
            ["source", "time_quartile", "条数", "人数", "条级均值", "人级均值"],
            [[row["source"], row["time_quartile"], str(row["n_items"]), str(row["n_participants"]), _fmt(row["item_mean"]), _fmt(row["participant_mean"])] for row in rq4["quartiles"]],
        ))
    else:
        lines.append("没有可分组的分数。")
    return lines
