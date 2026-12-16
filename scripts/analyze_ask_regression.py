#!/usr/bin/env python3
"""Build a Markdown comparison from actual-question and virtual-question ask replays."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SESSIONS = ("wxxtest-20261214-145512", "pilot-20261211-021650")


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_turns(path: Path) -> list[dict]:
    latest = {int(row["turn"]): row for row in load(path)}
    return [latest[turn] for turn in sorted(latest)]


def ids(panel: dict) -> list[int]:
    return [photo["photo_id"] for photo in panel["photos"]]


def capture_day(value: str) -> date | None:
    try:
        return date(int(value[:4]), int(value[5:7]), int(value[8:10]))
    except (ValueError, TypeError, IndexError):
        return None


def time_violations(plan: dict, panel: dict) -> list[int]:
    range_ = plan.get("time_range")
    if not range_:
        return []
    start, end = date.fromisoformat(range_["start"]), date.fromisoformat(range_["end"])
    return [
        photo["photo_id"] for photo in panel["photos"]
        if (day := capture_day(photo.get("time") or "")) is None or not start <= day <= end
    ]


def batch_violation(panel: dict) -> bool:
    photo_ids = ids(panel)
    batched = [pid for batch in panel.get("prompt_batches", []) for pid in batch]
    return photo_ids != batched or len(batched) != len(set(batched))


def answer_block(title: str, text: str) -> str:
    return f"<details><summary>{title}</summary>\n\n{text}\n\n</details>\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="final")
    parser.add_argument("--input-dir", type=Path, default=ROOT / "outputs" / "ask_regression")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "ask_retrieval_regression.md")
    args = parser.parse_args()
    lines = [
        "# Ask 检索优化真实问题回归",
        "",
        "旧新结果使用相同问题、历史 plan、数据库与模型配置。旧参与者评分仅作历史参考；本报告的自动检查不构成新的参与者评分。",
        "",
        "## 汇总",
        "",
        "| Session | 题数 | 方法结果 | 错误 | 时间越界 | 批次遗漏/重复 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    body = []
    for session_id in SESSIONS:
        old_rows = load_turns(args.input_dir / f"baseline-{session_id}.jsonl")
        new_rows = load_turns(args.input_dir / f"{args.label}-{session_id}.jsonl")
        assert [row["turn"] for row in old_rows] == [row["turn"] for row in new_rows]
        errors = sum(panel["error"] is not None for row in new_rows for panel in row["methods"].values())
        outside = sum(len(time_violations(row["plan"], panel)) for row in new_rows for panel in row["methods"].values())
        incomplete = sum(batch_violation(panel) for row in new_rows for panel in row["methods"].values())
        lines.append(f"| `{session_id}` | {len(new_rows)} | {len(new_rows) * 2} | {errors} | {outside} | {incomplete} |")
        body += [f"## {session_id}", ""]
        for old, new in zip(old_rows, new_rows):
            body += [f"### Turn {new['turn']}：{new['question']}", ""]
            if new["plan"].get("time_range"):
                body.append(f"时间范围：`{new['plan']['time_range']}`")
                body.append("")
            body += [
                "| 方法 | 旧照片 | 新照片 | 批次 | 旧引用未入新证据 | 新引用 | 检索+回答 ms |",
                "| --- | ---: | ---: | ---: | --- | --- | ---: |",
            ]
            for method in ("graph", "baseline"):
                before, after = old["methods"][method], new["methods"][method]
                missing = sorted(set(before["cited_photo_ids"]) - set(ids(after)))
                ms = sum(after["timings"].values())
                body.append(
                    f"| {method} | {len(before['photos'])} | {len(after['photos'])} | "
                    f"{after.get('prompt_batch_count')} | {missing} | {after['cited_photo_ids']} | {ms} |"
                )
                violations = time_violations(new["plan"], after)
                if violations or batch_violation(after) or after["error"]:
                    body.append(f"\n自动检查：error={after['error']}，时间越界={violations}，批次异常={batch_violation(after)}\n")
            body.append("")
            for method in ("graph", "baseline"):
                body.append(answer_block(f"{method} 旧回答", old["methods"][method]["answer"] or "（空）"))
                body.append(answer_block(f"{method} 新回答", new["methods"][method]["answer"] or "（空）"))

    virtual_path = args.input_dir / f"virtual-{args.label}-batch24.jsonl"
    virtual = load(virtual_path)
    body += [
        "## 本人照片已知答案虚拟问题",
        "",
        "期望 photo id 来自 `run.db` 的 EXIF / 地址，电影票来自 VLM 物体标注。另以模型桩在批次 3、8、24 下验证集合不变。",
        "",
        "| 用例 | 方法 | 期望 | 实际 | 遗漏 | 越界 | 批次 | 完整入批 |",
        "| --- | --- | ---: | ---: | --- | --- | ---: | --- |",
    ]
    for row in virtual:
        for method, panel in row["methods"].items():
            body.append(
                f"| {row['name']} | {method} | {len(row['expected_photo_ids'])} | {len(panel['photos'])} | "
                f"{panel['missing_expected']} | {panel['outside_expected']} | {panel['prompt_batch_count']} | {panel['all_candidates_batched']} |"
            )
        body.append("")
        for method, panel in row["methods"].items():
            body.append(answer_block(f"{row['name']} / {method} 回答", panel["answer"] or "（空）"))

    lines += ["", *body]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
