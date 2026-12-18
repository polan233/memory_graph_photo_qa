"""Two-step sliding-window composite context and knowledge extraction (OmniQuery sync path)."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from mgx.baseline.composite_context_prompts import get_composite_context_prompt
from mgx.baseline.merge_prompts import (
    get_composite_contexts_merge_prompt,
    get_semantic_knowledge_merge_prompt,
)
from mgx.baseline.semantic_knowledge_prompts import get_semantic_knowledge_prompt
from mgx.baseline.windows import iter_windows
from mgx.concurrency import thread_map


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass
class TopicExtractorConfig:
    window_size: int = field(default_factory=lambda: _env_int("TOPIC_WINDOW_SIZE", 7))
    step: int = field(default_factory=lambda: _env_int("TOPIC_WINDOW_STEP", 2))
    enable_merge: bool = field(default_factory=lambda: os.getenv("ENABLE_MERGE", "false").lower() == "true")
    merge_size: int = field(default_factory=lambda: _env_int("MERGE_SIZE", 4))
    merge_step: int = field(default_factory=lambda: _env_int("MERGE_STEP", 2))
    merge_max_iterations: int = field(default_factory=lambda: _env_int("MERGE_MAX_ITERATIONS", 100))


def _prepare_merge_nodes(window_map: Dict[int, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    nodes: List[Dict[str, Any]] = []
    for idx in sorted(window_map.keys()):
        items = window_map[idx]
        if not items:
            continue
        nodes.append({
            "window_ids": [idx],
            "items": list(items),
        })
    return nodes


_INTERNAL_KEYS = ("_stage", "_window_index")


def _omit_internal(item: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in item.items() if key not in _INTERNAL_KEYS}


def _stamp_window(items: List[Dict[str, Any]], window_index: int) -> List[Dict[str, Any]]:
    stamped = []
    for item in items:
        row = dict(item)
        row["_stage"] = "window"
        row["_window_index"] = window_index
        stamped.append(row)
    return stamped


def _backfill_fuzzy(contexts: List[Dict[str, Any]], window: List[Dict[str, Any]]) -> None:
    mem_map = {m.get("memory_id", ""): m for m in window}
    for ctx in contexts:
        ids = ctx.get("memory_ids", [])
        ids = [ids] if isinstance(ids, str) else ids if isinstance(ids, list) else []
        for key in ("fuzzy_time", "fuzzy_location"):
            values = [mem_map.get(mid, {}).get(key, "") for mid in ids]
            values = [v for v in values if v]
            if values and not ctx.get(key):
                ctx[key] = "; ".join(dict.fromkeys(values))


def _dedupe_composite_contexts(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    result: List[Dict[str, Any]] = []
    for item in items:
        key = tuple((item.get(name) or "").strip() for name in ("event_name", "start_date", "end_date", "location"))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _flatten_merge_nodes(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not nodes:
        return []
    nodes_sorted = sorted(
        nodes,
        key=lambda node: min(node["window_ids"]) if node.get("window_ids") else float("inf"),
    )
    flattened: List[Dict[str, Any]] = []
    for node in nodes_sorted:
        flattened.extend(node.get("items", []))
    return flattened


def _merge_nodes_sliding_window(
    nodes: List[Dict[str, Any]],
    merge_size: int,
    merge_step: int,
    max_iterations: int,
    merge_fn: Callable[[List[Dict[str, Any]]], Tuple[bool, List[Dict[str, Any]]]],
) -> List[Dict[str, Any]]:
    if not nodes:
        return []

    merge_size = max(merge_size, 2)
    merge_step = max(merge_step, 1)

    iteration = 0
    while iteration < max_iterations and len(nodes) > 1:
        has_merge = False
        n = len(nodes)
        start = 0

        while len(nodes) > 1 and start < n:
            current_len = len(nodes)
            group_count = merge_size if merge_size <= current_len else current_len
            if group_count < 2:
                break

            rotation = start % current_len
            rotated = nodes[rotation:] + nodes[:rotation] if rotation else list(nodes)
            group_nodes = rotated[:group_count]

            items_to_merge: List[Dict[str, Any]] = []
            for node in group_nodes:
                items_to_merge.extend(node.get("items", []))

            if len(items_to_merge) < 2:
                start += merge_step
                continue

            can_merge, merged_items = merge_fn(items_to_merge)
            if can_merge and len(merged_items) < len(items_to_merge):
                combined_ids: List[int] = []
                for node in group_nodes:
                    combined_ids.extend(node.get("window_ids", []))

                new_node = {
                    "window_ids": sorted(set(combined_ids)),
                    "items": merged_items,
                }
                rotated = [new_node] + rotated[group_count:]
                if rotation:
                    nodes = rotated[-rotation:] + rotated[:-rotation]
                else:
                    nodes = rotated

                has_merge = True
                break

            start += merge_step

        if not has_merge:
            break
        iteration += 1

    return nodes


def _merge_window_items(
    window_items: Dict[int, List[Dict[str, Any]]],
    config: TopicExtractorConfig,
    merge_fn: Callable[[List[Dict[str, Any]]], Tuple[bool, List[Dict[str, Any]]]],
) -> List[Dict[str, Any]]:
    if not config.enable_merge:
        return _flatten_merge_nodes(_prepare_merge_nodes(window_items))
    nodes = _merge_nodes_sliding_window(
        _prepare_merge_nodes(window_items),
        config.merge_size,
        config.merge_step,
        config.merge_max_iterations,
        merge_fn,
    )
    return _flatten_merge_nodes(nodes)


def _llm_merge(invoke, prompt_fn, result_key: str):
    def merge(items: List[Dict[str, Any]]) -> Tuple[bool, List[Dict[str, Any]]]:
        if len(items) < 2:
            return False, items
        try:
            result = invoke(prompt_fn([_omit_internal(item) for item in items])).get("json") or {}
        except RuntimeError:
            return False, items
        merged = result.get(result_key, items)
        if not isinstance(merged, list):
            return False, items
        can_merge = bool(result.get("can_merge", False))
        prepared: List[Dict[str, Any]] = []
        for item in merged:
            row = dict(item) if can_merge else item
            ids = row.get("memory_ids", [])
            row["memory_ids"] = [ids] if isinstance(ids, str) else ids if isinstance(ids, list) else []
            if can_merge:
                row["_stage"] = "merged"
                row.pop("_window_index", None)
            prepared.append(row)
        return can_merge, prepared

    return merge


def extract_topics(
    memories: list[dict], *, invoke, config: Optional[TopicExtractorConfig] = None,
    on_progress: Optional[Callable[[str, int, int], None]] = None,
) -> dict:
    config = config or TopicExtractorConfig()
    config.enable_merge = False
    if not memories:
        return {"composite_contexts": [], "knowledge": []}

    def invoke_stage(prompts: list[str], stage: str) -> list:
        completed = 0
        lock = threading.Lock()
        if on_progress:
            on_progress(stage, 0, len(prompts))

        def tracked(prompt):
            nonlocal completed
            result = invoke(prompt)
            if on_progress:
                with lock:
                    completed += 1
                    on_progress(stage, completed, len(prompts))
            return result

        return thread_map(tracked, prompts)

    windows = [window for _, window in iter_windows(memories, config.window_size, config.step)]

    context_replies = invoke_stage([get_composite_context_prompt(window) for window in windows], "composite")
    context_windows: Dict[int, List[Dict[str, Any]]] = {}
    for idx, (window, reply) in enumerate(zip(windows, context_replies), start=1):
        result = reply.get("json") or {}
        window_contexts = [item for item in result.get("composite_contexts") or [] if isinstance(item, dict)]
        _backfill_fuzzy(window_contexts, window)
        context_windows[idx] = _stamp_window(window_contexts, idx)
    contexts = _dedupe_composite_contexts(
        _merge_window_items(
            context_windows,
            config,
            _llm_merge(invoke, get_composite_contexts_merge_prompt, "merged_contexts"),
        )
    )

    knowledge_prompts = []
    for window in windows:
        window_ids = {m.get("memory_id", "") for m in window}
        window_contexts = []
        for ctx in contexts:
            ids = ctx.get("memory_ids", [])
            ids = [ids] if isinstance(ids, str) else ids
            if any(mid in window_ids for mid in ids):
                window_contexts.append(_omit_internal(ctx))
        knowledge_prompts.append(get_semantic_knowledge_prompt(window, window_contexts))
    knowledge_windows: Dict[int, List[Dict[str, Any]]] = {}
    for idx, reply in enumerate(invoke_stage(knowledge_prompts, "knowledge"), start=1):
        result = reply.get("json") or {}
        knowledge_windows[idx] = _stamp_window(
            [item for item in result.get("knowledge") or [] if isinstance(item, dict)], idx
        )
    knowledge = _merge_window_items(
        knowledge_windows,
        config,
        _llm_merge(invoke, get_semantic_knowledge_merge_prompt, "merged_knowledge"),
    )

    for item in knowledge:
        ids = item.get("memory_ids") or []
        item["memory_ids"] = (ids if isinstance(ids, list) else [ids])[:3]
    return {"composite_contexts": contexts, "knowledge": knowledge}
