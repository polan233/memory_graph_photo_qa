"""Phase 1: Per-seed VL LLM 推理，产出 raw findings。"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from mgx.mining.knowledge.seed_selection import select_seeds
from mgx.mining.knowledge.seed_expansion import build_photo_entity_index, expand_seed
from mgx.mining.knowledge.evidence_collector import collect_evidence
from mgx.llm import invoke_engine_json
from mgx.llm import QwenEngine, topic_text_model
from mgx.mining.knowledge.plain_text import PARTICIPANT_TEXT_RULE


_PER_SEED_PROMPT = """你是一个个人记忆分析助手。基于以下种子实体的关联信息，发现**Contextual Patterns（情境规律）**。

## 什么是 Contextual Pattern？

Contextual Pattern 回答的是：**「在什么情况下，这个人通常会做什么？」**

与 Stable Pattern（全局频率，如"上海占 49%"）不同，Contextual Pattern 关注**条件→行为**的关联规则：

本质上是：
- **Person → Activity**: 和谁在一起时 → 做什么
- **Location → Activity**: 在什么地方 → 做什么
- **Time → Activity**: 在什么时间 → 做什么
- **Compound**: 复合条件 → 更具体的行为

## 典型例子

* 和文硕在一起 → 更容易去餐厅、美食探索
* 去上海 → 更容易看展览和咖啡馆
* 周末 → 更容易短途旅行
* 冬季 → 更容易室内活动
* 家人同行 → 更容易景点游览
* 独自出行 → 更容易摄影和散步

## 输出格式

每个 pattern 必须包含具体数字，例如：
- "与文硕共同出现的记录中，62%（25/40）与餐饮探索相关。"
- "独自旅行时，摄影活动出现频率是多人旅行的 2.3 倍。"

## 当前数据

**种子实体**: {seed_label} (类型: {seed_kind}, 覆盖 {photo_count} 张照片)

{quant_section}
**关联实体** (共现显著，Lift > 1.1):
{core_text}

**文本证据** ({evidence_count} 张照片):
{photo_text}

{visual_section}
## 任务

从以上证据中发现条件关系规律。即使只有 2-3 张照片，如果证据一致且有明确的共现实体，也可输出。没有明显规律时可输出空 findings。

## 输出要求

- `condition_dim` 取 person/location/time/compound
- `action_dim` 取 activity/location/social
- `confidence` 标准：
  - 10+张且跨多个日期，有具体数字验证 → 0.80-0.95
  - 3-9张但证据一致，有数字 → 0.60-0.80
  - **仅有 2-3 张照片但证据一致 → 0.40-0.55，此时 `strength` 可填 "小样本（2/2=100%）" 或不带百分比的定性描述如 "样本小但高度一致"**
- 大样本必须有具体数字：`strength` 格式为 "62.5%（25/40）"
- 小样本（≤3张）定性也可：`strength` 可为 "2/2 一致"、"证据一致但样本小"
- 若种子覆盖照片数大于你实际看到的证据照片数（最多 12 张），`strength` 必须标注「采样12张」，如「83.3%（10/12，采样12张）」；种子 ≤12 张时按全量正常书写。
- 没有任何规律时返回空: `{{"findings": []}}`

返回 JSON:
{{"seed_label": "{seed_label}", "seed_kind": "{seed_kind}", "findings": [{{"title": "...", "condition_dim": "person", "condition_value": "...", "action_dim": "activity", "action_value": "...", "strength": "62.5%（25/40）", "summary": "一句话总结", "confidence": 0.85}}]}}
只输出 JSON，不要 markdown。""" + "\n\n" + PARTICIPANT_TEXT_RULE


def _format_visual_section(photos: list[dict]) -> str:
    if not photos:
        return ""
    has_visual = any(p.get("full_photo_url") for p in photos)
    if not has_visual:
        return ""
    descs = []
    for p in photos[:12]:
        if p.get("full_photo_url"):
            desc = f"照片{p['photo_id']}"
            if p.get("exif_time"):
                desc += f" {p['exif_time'][:10]}"
            if p.get("address"):
                desc += f" {p['address']}"
            descs.append(desc)
    return "## 视觉证据\n" + "\n".join(f"- {d}" for d in descs) + "\n"


def _format_photo_text(photos: list[dict]) -> str:
    lines = []
    for p in photos[:12]:
        parts = [f"photo_id={p['photo_id']}"]
        if p.get("exif_time"):
            parts.append(f"时间: {p['exif_time'][:10]}")
        if p.get("address"):
            parts.append(f"地点: {p['address']}")
        if p.get("ai_caption"):
            parts.append(f"AI描述: {p['ai_caption']}")
        if p.get("environment"):
            parts.append(f"环境: {p['environment']}")
        if p.get("all_text"):
            parts.append(f"照片文字: {p['all_text']}")
        aliases = p.get("aliases", {})
        if aliases:
            for k, v in aliases.items():
                if v:
                    parts.append(f"{k}: {', '.join(v)}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _collect_image_urls(photos: list[dict]) -> list[str]:
    urls = []
    for p in photos[:12]:
        url = p.get("full_photo_url")
        if url and url.startswith("http"):
            urls.append(url)
    return urls


def _format_quant_section(seed_label: str, photos: list[dict]) -> str:
    if not photos:
        return ""
    times = [p.get("exif_time", "")[:10] for p in photos if p.get("exif_time")]
    unique_times = len(set(t for t in times if t))
    addrs = [p.get("address") for p in photos if p.get("address")]
    unique_addrs = len(set(a for a in addrs if a))
    return f"**量化统计**: 共 {len(photos)} 张照片，{unique_times} 个不同日期，{unique_addrs} 个不同地点\n\n"


def _process_single_seed(
    seed: dict,
    entity_index: dict,
    photo_index: dict,
    graph_db_path: str,
    total_photos: int,
    verbose: bool = False,
) -> dict | None:
    from mgx.graph.schema import connect_graph_db

    # translate seed ID format to entity_index format
    seed_id = seed["id"]
    if seed_id not in entity_index and seed.get("entity_type") == "text_alias":
        kind = seed.get("entity_kind", "")
        if kind:
            seed_id = f"alias_{kind}_{seed['entity_label']}"

    label = seed.get("entity_label", seed_id)
    if verbose:
        print(f"  [{label}] seed_id={seed_id[:30]}, photo_count={seed.get('photo_count', 0)}", flush=True)

    conn = connect_graph_db(graph_db_path)
    conn.row_factory = __import__('sqlite3').Row
    try:
        expansion = expand_seed(
            {"id": seed_id, "entity_label": seed["entity_label"]},
            entity_index, photo_index, total_photos=total_photos,
            lift_threshold=1.1, min_seed_photos=2,
        )
        if not expansion:
            if verbose:
                print(f"  [{label}] ❌ no expansion", flush=True)
            return None

        if verbose:
            top3 = [(e["entity_label"], e["lift"]) for e in expansion[:3]]
            print(f"  [{label}] expansion: {len(expansion)} entities, top3={top3}", flush=True)

        seed_entity = entity_index.get(seed_id)
        seed_photos = sorted(seed_entity["photo_set"]) if seed_entity else []
        photos = collect_evidence(conn, photo_ids=seed_photos, max_full_photos=12)
        if not photos:
            if verbose:
                print(f"  [{label}] ❌ no photos", flush=True)
            return None

        core_lines = []
        for e in expansion[:15]:
            core_lines.append(f"- {e['entity_label']} ({e.get('entity_kind','?')}): 共现 {e['shared_photos']} 张, Lift={e['lift']}")
        core_text = "\n".join(core_lines)

        quant_section = _format_quant_section(seed["entity_label"], photos)
        photo_text = _format_photo_text(photos)
        visual_section = _format_visual_section(photos)

        prompt = _PER_SEED_PROMPT.format(
            seed_label=seed["entity_label"],
            seed_kind=seed.get("entity_kind") or seed.get("entity_type", "?"),
            photo_count=seed["photo_count"],
            quant_section=quant_section,
            core_text=core_text,
            evidence_count=len(photos),
            photo_text=photo_text,
            visual_section=visual_section,
        )

        image_urls = _collect_image_urls(photos)
        engine = QwenEngine(model_name=topic_text_model())

        if verbose:
            print(f"  [{label}] calling VL LLM ({len(photos)} photos, {len(image_urls)} img)...", flush=True)

        response = invoke_engine_json(
            engine, prompt,
            image=image_urls if image_urls else None,
            max_retries=2, output_language="zh",
        )
        data = response.get("json") or {}
        if "seed_label" not in data:
            data["seed_label"] = seed["entity_label"]
            data["seed_kind"] = seed.get("entity_kind") or seed.get("entity_type", "?")

        n_findings = len(data.get("findings", []))
        if n_findings:
            if verbose:
                print(f"  [{label}] ✅ {n_findings} findings", flush=True)
            return data
        if verbose:
            print(f"  [{label}] ⚠️ 0 findings", flush=True)
        return None
    finally:
        conn.close()


TIER2_SEED_FLOOR = 30
TIER2_SEED_CAP = 150


def tier2_seed_limit(total_photos: int) -> int:
    """One tier-2 seed per 7 photos, at least 30 and at most 150."""
    return min(TIER2_SEED_CAP, max(TIER2_SEED_FLOOR, total_photos // 7))


async def run_per_seed_phase(graph_db_path: str, max_concurrency: int = 5, verbose: bool = True) -> list[dict]:
    from mgx.graph.schema import connect_graph_db

    conn = connect_graph_db(graph_db_path)
    conn.row_factory = __import__('sqlite3').Row
    try:
        total = conn.execute("SELECT COUNT(*) FROM nodes WHERE type='memory'").fetchone()[0]
        seeds = select_seeds(conn, total_photos=total, min_seed_coverage=2, max_seed_coverage_ratio=0.5)
        tier1 = [s for s in seeds if s["tier"] == 1]
        tier2 = [s for s in seeds if s["tier"] == 2]
        photo_index, entity_index = build_photo_entity_index(conn)
    finally:
        conn.close()

    def _resolve_seed_id(s):
        sid = s["id"]
        if sid not in entity_index:
            if s.get("entity_type") == "text_alias" and s.get("entity_kind"):
                sid = f"alias_{s['entity_kind']}_{s['entity_label']}"
        return sid

    # filter seeds with viable entity_index entries (≥2 photos)
    viable_t1 = []
    for s in tier1:
        eid = _resolve_seed_id(s)
        ent = entity_index.get(eid)
        if ent and len(ent.get("photo_set", set())) >= 2:
            viable_t1.append(s)

    viable_t2 = []
    for s in tier2:
        eid = _resolve_seed_id(s)
        ent = entity_index.get(eid)
        if ent and len(ent.get("photo_set", set())) >= 2:
            viable_t2.append(s)

    # combine: all viable tier1 + up to 30 tier2, avoiding duplicates
    seen_labels = {(s["entity_label"], s.get("entity_type")) for s in viable_t1}
    t2_deduped = []
    for s in viable_t2:
        key = (s["entity_label"], s["entity_type"])
        if key not in seen_labels and s["photo_count"] >= 2:
            seen_labels.add(key)
            t2_deduped.append(s)

    tier2_limit = tier2_seed_limit(total)
    all_viable = viable_t1 + t2_deduped[:tier2_limit]

    if verbose:
        print(f"Selected seeds: tier1={len(viable_t1)} (from {len(tier1)}), tier2={len(t2_deduped[:tier2_limit])} (from {len(viable_t2)}), "
              f"total={len(all_viable)}, concurrency={max_concurrency}", flush=True)

    sem = asyncio.Semaphore(max_concurrency)
    loop = asyncio.get_event_loop()

    async def _worker(seed):
        async with sem:
            return await loop.run_in_executor(
                None, _process_single_seed, seed, entity_index, photo_index, graph_db_path, total, verbose
            )

    tasks = [_worker(s) for s in all_viable]
    results = await asyncio.gather(*tasks)

    raw_findings = [r for r in results if r is not None]
    if verbose:
        print(f"Phase 1 results: {len(raw_findings)}/{len(all_viable)} seeds produced findings", flush=True)
    return raw_findings
