#!/usr/bin/env python3
"""Compare old, sequential complete-evidence, and parallel-batch ask latency."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "outputs" / "ask_regression"
SESSIONS = ("wxxtest-20261214-145512", "pilot-20261211-021650")
LABELS = ("baseline", "final", "parallel2", "batch48", "qwen96-full")


def load(label: str) -> list[dict]:
    return [
        row
        for session_id in SESSIONS
        for row in map(json.loads, (DATA / f"{label}-{session_id}.jsonl").read_text(encoding="utf-8").splitlines())
    ]


def critical_ms(row: dict) -> float:
    return max(sum(panel["timings"].values()) for panel in row["methods"].values())


def stats(values: list[float]) -> dict[str, float]:
    data = np.asarray(values, dtype=float) / 1000
    return {
        "mean": round(float(data.mean()), 2),
        "p50": round(float(np.percentile(data, 50)), 2),
        "p90": round(float(np.percentile(data, 90)), 2),
        "max": round(float(data.max()), 2),
    }


def table_row(name: str, values: list[float]) -> str:
    result = stats(values)
    return f"| {name} | {result['mean']} | {result['p50']} | {result['p90']} | {result['max']} |"


def main() -> None:
    rows = {label: load(label) for label in LABELS}
    assert all(len(items) == 29 for items in rows.values())
    lines = [
        "# Ask 全量候选与批次并发时延回归",
        "",
        "同一 29 个真实问题、历史 plan 和数据库。每题关键路径为并发双栏中较慢一栏的 `retrieve_ms + answer_ms`；不含新查询拆解。parallel2 为24张/批并发2，batch48为48张/批并发2，qwen96-full为96张/批并发2及复杂问题1000字口径；三者的 `wall_ms` 另含查询向量时间。",
        "",
        "## 每题关键路径（秒）",
        "",
        "| 版本 | 平均 | p50 | p90 | 最大 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for label in LABELS:
        lines.append(table_row(label, [critical_ms(row) for row in rows[label]]))
    old_mean = stats([critical_ms(row) for row in rows["final"]])["mean"]
    old_p90 = stats([critical_ms(row) for row in rows["final"]])["p90"]
    lines.append("")
    for label in ("parallel2", "batch48", "qwen96-full"):
        new_mean = stats([critical_ms(row) for row in rows[label]])["mean"]
        new_p90 = stats([critical_ms(row) for row in rows[label]])["p90"]
        lines.append(
            f"{label} 相对串行完整候选版：平均关键路径 {old_mean}s → {new_mean}s（{old_mean / new_mean:.2f}×），"
            f"p90 {old_p90}s → {new_p90}s（{old_p90 / new_p90:.2f}×）。"
        )
    lines += [
        "",
        "## 分阶段耗时（秒，58 个方法结果）",
        "",
        "| 版本 | 阶段 | 平均 | p50 | p90 | 最大 |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for label in LABELS:
        for stage in ("retrieve_ms", "answer_ms"):
            values = [panel["timings"][stage] for row in rows[label] for panel in row["methods"].values()]
            lines.append(table_row(f"{label} / {stage}", values))
    lines += [
        "",
        "## 实际回放墙钟（含查询向量，秒）",
        "",
        "| 配置 | 平均 | p50 | p90 | 最大 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for label in ("parallel2", "batch48", "qwen96-full"):
        lines.append(table_row(label, [row["wall_ms"] for row in rows[label]]))

    comparisons = {}
    for label in ("parallel2", "batch48", "qwen96-full"):
        mismatches = []
        failures = []
        for before, after in zip(rows["final"], rows[label]):
            assert before["session_id"] == after["session_id"] and before["turn"] == after["turn"]
            for method in ("graph", "baseline"):
                old_ids = [photo["photo_id"] for photo in before["methods"][method]["photos"]]
                new_panel = after["methods"][method]
                new_ids = [photo["photo_id"] for photo in new_panel["photos"]]
                if old_ids != new_ids:
                    mismatches.append((after["session_id"], after["turn"], method))
                batched = [pid for batch in new_panel["prompt_batches"] for pid in batch]
                if new_panel["error"] or new_ids != batched or len(batched) != len(set(batched)):
                    failures.append((after["session_id"], after["turn"], method, new_panel["error"]))
        comparisons[label] = (mismatches, failures)
    lines += [
        "",
        "## 完整性检查",
        "",
        *[f"- {label}：照片序列不一致={values[0]}；错误、批次遗漏或重复={values[1]}" for label, values in comparisons.items()],
        "",
        "## 逐题关键路径（秒）",
        "",
        "| Session / turn | baseline | 串行24 | 并发24 | 并发48 | 并发96 | 96批加速 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for old, sequential, parallel, batch48, batch96 in zip(
        rows["baseline"], rows["final"], rows["parallel2"], rows["batch48"], rows["qwen96-full"]
    ):
        a, b, c, d, e = (critical_ms(row) / 1000 for row in (old, sequential, parallel, batch48, batch96))
        lines.append(
            f"| {parallel['session_id']} / {parallel['turn']} | {a:.2f} | {b:.2f} | {c:.2f} | {d:.2f} | {e:.2f} | {b / e:.2f}× |"
        )
    out = ROOT / "outputs" / "ask_latency_regression.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
