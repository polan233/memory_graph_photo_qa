# 照片信息提取对齐 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 图谱与 OmniQuery baseline 共用一次四调用的 VLM 提取；图谱新增 environment 边并去掉语义边系数；图谱知识挖掘用模型标签和 EXIF 自动时段代替人工别名。

**Architecture:** `mgx/vlm/` 负责四次调用、按调用分组的缓存和补抽；baseline 只读这份缓存。挖掘开始时 `mgx/mining/tagging.py` 写入 `alias` 单元，`mgx/mining/labels.py` 统一提供「照片 → 规范名标签 / 人物编号」查询，Stable、Contextual、Evolving 和种子都从这里取数。`mgx/mining/segments.py` 用局部自适应间隔切出 Evolving 的时段。

**Tech Stack:** Python 3.12（conda `remiassist`）、SQLite、DashScope OpenAI 兼容接口（`mgx.llm.QwenEngine`）、pytest、claude-agent-sdk（仅 import）。

**Spec:** `docs/photo-info-extraction.md`

## Global Constraints

- `MGX_VLM_MODEL` 默认 `qwen3.8-max`，`MGX_OCR_MODEL` 默认 `qwen-vl-ocr`；不再读 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`、`PROMPT_LANGUAGE`
- Prompt 固定中文；模型返回的 `reason` 不入库；不确定的共享字段留空，不写「未知」
- 四次提取与打标签调用：指数退避从 1 秒起翻倍、单次上限 60 秒、最多 10 次、内容审核错误不重试；失败的调用不写字段，不阻断其他调用和照片
- 缓存键不存在 = 未成功，下次补抽；键存在但为空 = 模型判断为空，不重抽
- 语义边权 = embedding 余弦，不乘系数；`environment_edge` 阈值同 `ai_event_edge`；OCR 不建边
- 标签 `alias_kind` 只有 `time`、`location`、`event`；人物读人脸聚类，名字「人物#1」「人物#2」……按照片数从多到少
- 自动时段默认 `EVOLVING_SEGMENT_WINDOW=5`、`EVOLVING_SEGMENT_RATIO=10`、`EVOLVING_SEGMENT_MIN_HOURS=6`、`EVOLVING_SEGMENT_MAX_HOURS=168`；少于 30 个间隔时固定 48 小时
- 图谱滑窗文本模型 `TOPIC_TEXT_MODEL`，默认 `qwen3-max`
- 用户规则：代码简洁，不写冗余 try/except；已有流水线里为不阻断后续阶段而捕获的异常保持原样
- 禁止 `from memory_agent.*`、`from src.*`、`from visualize.*`；不改 PersonalizedMemoryAgemt、OmniQuery 两个仓
- 不提交 `.env`、`*.db`、`data/runs/*/`、`outputs/` 中除验收报告以外的文件；工作区里未提交的高德文件不要混进这些提交
- 测试命令统一：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest <path> -q`

---

## 准备

- [ ] 提交 spec、检索工作笔记和本 plan

```bash
git add docs/photo-info-extraction.md docs/notes/retrieval-followups.md docs/superpowers/plans/2026-10-14-photo-info-extraction-alignment.md
git commit -m "docs: spec and plan for photo info extraction alignment"
```

## 文件结构

| 文件 | 动作 | 职责 |
| --- | --- | --- |
| `mgx/llm.py` | 改 | 新增 `invoke_json_with_backoff` |
| `mgx/vlm/prompts.py` | 重写 | 四个中文 prompt |
| `mgx/vlm/extractor.py` | 重写 | 分组字段、解析、`missing_groups`、`extract_missing`、默认调用 |
| `mgx/vlm/cache.py` | 新建 | `vlm_cache_dir`、`load_vlm`、`save_vlm` |
| `mgx/pipeline/phases_face_vlm.py` | 改 | `run_vlm_semantics` 走补抽 |
| `mgx/graph/repository.py` | 改 | payload 增加 environment / text_blocks / all_text |
| `mgx/graph/schema.py`、`edge_builders.py` | 改 | `environment_edge`，去系数 |
| `mgx/baseline/runner.py`、`store.py`、`memories.py` | 改 | 读图谱缓存，去 emotion |
| `mgx/baseline/info_extractor.py`、`info_prompts.py` | 删 | |
| `scripts/run_omniquery_baseline.py` | 改 | 去 `invoke_info` |
| `mgx/mining/tagging.py` | 新建 | 生成三类标签 |
| `mgx/mining/labels.py` | 新建 | 规范名映射、照片标签、人物编号、计数 |
| `mgx/mining/segments.py` | 新建 | 自动时段切分与报告 |
| `mgx/mining/consolidation/__init__.py`、`text_alias_normalize.py` | 改 | kind、prompt 措辞、人物编号 |
| `mgx/mining/knowledge/seed_selection.py`、`seed_expansion.py`、`evidence_collector.py` | 改 | 读标签 |
| `mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py` | 改 | 证据文本 |
| `mgx/mining/agents/StablePatternMiningAgent/tools.py`、`prompts.py` | 改 | 数据来源与说明 |
| `mgx/mining/agents/EvolvingPatternMiningAgent/tools.py`、`prompts.py` | 改 | 维度、自动时段、去 narration |
| `mgx/mining/orchestrator.py` | 改 | 打标签、补 embedding、时段报告 |
| `mgx/mining/knowledge/baseline.py` | 改 | 滑窗文本与模型 |
| `scripts/acceptance_smoke.py` | 改 | 冒烟报告新增项 |
| `tests/conftest.py` | 新建 | `tagged_graph` fixture |

---

### Task 1: 带指数退避的 JSON 调用封装

**Files:**
- Modify: `mgx/llm.py`（文件末尾追加）
- Test: `tests/test_llm_backoff.py`

**Interfaces:**
- Produces: `invoke_json_with_backoff(engine, prompt_text, *, image=None, max_attempts=10, base_delay=1.0, max_delay=60.0, sleep=time.sleep) -> Any | None`。成功返回解析后的 JSON；10 次失败或内容审核错误返回 `None`。`engine` 只需有 `.generate(text, image=None) -> str`。

- [ ] **Step 1: 写失败测试**

```python
from mgx.llm import invoke_json_with_backoff


class _Engine:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def generate(self, text, image=None):
        self.calls += 1
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def test_retries_until_json_with_doubling_delay():
    delays = []
    engine = _Engine([RuntimeError("503"), "not json", '{"a": 1}'])
    assert invoke_json_with_backoff(engine, "p", sleep=delays.append) == {"a": 1}
    assert delays == [1.0, 2.0]


def test_gives_up_after_ten_attempts_with_capped_delay():
    delays = []
    engine = _Engine([RuntimeError("x")] * 10)
    assert invoke_json_with_backoff(engine, "p", sleep=delays.append) is None
    assert engine.calls == 10
    assert delays == [1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_content_filter_is_not_retried():
    engine = _Engine([RuntimeError("data_inspection_failed")])
    assert invoke_json_with_backoff(engine, "p", sleep=lambda s: None) is None
    assert engine.calls == 1
```

- [ ] **Step 2: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_llm_backoff.py -q`
Expected: FAIL，`ImportError: cannot import name 'invoke_json_with_backoff'`

- [ ] **Step 3: 实现**

在 `mgx/llm.py` 顶部 typing 导入里加 `Callable`：

```python
from typing import Any, Callable, Dict, List, Optional, Sequence, Union
```

文件末尾追加：

```python
def invoke_json_with_backoff(
    engine: QwenEngine,
    prompt_text: str,
    *,
    image: Union[str, Sequence[str], None] = None,
    max_attempts: int = 10,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Optional[Any]:
    """Parsed JSON, or None after `max_attempts` failures; content-filter errors are not retried."""
    for attempt in range(max_attempts):
        try:
            parsed = _parse_json(engine.generate(prompt_text, image=image))
        except Exception as exc:
            if _is_content_filter_error(exc):
                return None
            parsed = None
        if parsed is not None:
            return parsed
        if attempt < max_attempts - 1:
            sleep(min(base_delay * 2**attempt, max_delay))
    return None
```

- [ ] **Step 4: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_llm_backoff.py -q`
Expected: `3 passed`

- [ ] **Step 5: 提交**

```bash
git add mgx/llm.py tests/test_llm_backoff.py
git commit -m "feat(llm): JSON call with exponential backoff"
```

---

### Task 2: 四次 VLM 调用、分组缓存与补抽

**Files:**
- Rewrite: `mgx/vlm/prompts.py`
- Rewrite: `mgx/vlm/extractor.py`
- Create: `mgx/vlm/cache.py`
- Modify: `mgx/pipeline/phases_face_vlm.py:12,52-67`
- Delete: `tests/test_vlm_objects_parse.py`
- Create: `tests/test_vlm_extractor.py`
- Modify: `tests/test_face_phase_unit.py`

**Interfaces:**
- Consumes: `invoke_json_with_backoff`（Task 1）
- Produces:
  - `mgx.vlm.prompts`: `SHARED_PROMPT`、`OBJECTS_PROMPT`、`ENVIRONMENT_PROMPT`、`OCR_PROMPT`（str）
  - `mgx.vlm.extractor`: `GROUP_FIELDS: dict[str, tuple[str, ...]]`（键顺序 shared/objects/environment/ocr）、`Invoke = Callable[[str, Path, str], Any | None]`、`vlm_model() -> str`、`ocr_model() -> str`、`normalize_objects(raw, limit=20) -> list[str]`、`missing_groups(cached: dict) -> list[str]`、`extract_missing(image_path: Path, cached: dict, *, invoke: Invoke) -> dict`、`default_invoke(prompt, image_path, model)`
  - `mgx.vlm.cache`: `vlm_cache_dir(run_id: str, data_root: Path) -> Path`、`load_vlm(cache_dir: Path, photo_id: int) -> dict`、`save_vlm(cache_dir: Path, photo_id: int, data: dict) -> None`
  - `run_vlm_semantics(run_id, *, data_root=None, invoke=default_invoke) -> {"photo_count", "done", "failed"}`，`done` 是四组字段齐全的照片数

- [ ] **Step 1: 写失败测试 `tests/test_vlm_extractor.py`**

```python
from pathlib import Path

from mgx.vlm.extractor import extract_missing, missing_groups, normalize_objects
from mgx.vlm.prompts import ENVIRONMENT_PROMPT, OBJECTS_PROMPT, OCR_PROMPT, SHARED_PROMPT

IMG = Path("/tmp/a.jpg")
FULL = {
    "caption": "c", "activity": "a", "fuzzy_time": "t", "fuzzy_location": "l",
    "objects": ["杯"], "environment": "e", "text_blocks": ["牌"], "all_text": "牌",
}


def _invoke(responses, calls):
    def invoke(prompt, image, model):
        calls.append((prompt, model))
        return responses.get(prompt)
    return invoke


def test_four_calls_parse_fields_and_use_models(monkeypatch):
    monkeypatch.delenv("MGX_VLM_MODEL", raising=False)
    monkeypatch.delenv("MGX_OCR_MODEL", raising=False)
    calls = []
    responses = {
        SHARED_PROMPT: {"caption": " c ", "activity": "a", "fuzzy_time": "t", "fuzzy_location": None, "reason": "x"},
        OBJECTS_PROMPT: {"objects": ["杯", "杯", None, 3, "狗"]},
        ENVIRONMENT_PROMPT: {"reason": "r", "environment": "室内餐厅"},
        OCR_PROMPT: {"text_blocks": ["牌", " ", 5], "all_text": "牌"},
    }
    out = extract_missing(IMG, {}, invoke=_invoke(responses, calls))
    assert out == {
        "caption": "c", "activity": "a", "fuzzy_time": "t", "fuzzy_location": "",
        "objects": ["杯", "狗"], "environment": "室内餐厅", "text_blocks": ["牌"], "all_text": "牌",
    }
    assert [p for p, _ in calls] == [SHARED_PROMPT, OBJECTS_PROMPT, ENVIRONMENT_PROMPT, OCR_PROMPT]
    assert [m for _, m in calls] == ["qwen3.8-max"] * 3 + ["qwen-vl-ocr"]


def test_failed_call_leaves_its_fields_absent():
    responses = {
        SHARED_PROMPT: {"caption": "c", "activity": "", "fuzzy_time": "", "fuzzy_location": ""},
        OBJECTS_PROMPT: None,
        ENVIRONMENT_PROMPT: {"environment": ""},
        OCR_PROMPT: {"text_blocks": [], "all_text": ""},
    }
    out = extract_missing(IMG, {}, invoke=_invoke(responses, []))
    assert "objects" not in out
    assert out["environment"] == "" and out["text_blocks"] == []
    assert missing_groups(out) == ["objects"]


def test_only_missing_groups_are_called():
    cached = {k: v for k, v in FULL.items() if k != "environment"}
    cached["objects"] = "杯\n碗"
    calls = []
    responses = {OBJECTS_PROMPT: {"objects": ["杯"]}, ENVIRONMENT_PROMPT: {"environment": "户外"}}
    out = extract_missing(IMG, cached, invoke=_invoke(responses, calls))
    assert [p for p, _ in calls] == [OBJECTS_PROMPT, ENVIRONMENT_PROMPT]
    assert out["objects"] == ["杯"] and out["environment"] == "户外"
    assert missing_groups(FULL) == []


def test_normalize_objects_caps_and_dedupes():
    assert normalize_objects([" 桌 ", "", None, "桌", "椅"]) == ["桌", "椅"]
    assert len(normalize_objects([str(i) for i in range(30)])) == 20
    assert normalize_objects("not a list") == []


def test_prompts_are_chinese_and_follow_spec():
    for prompt in (SHARED_PROMPT, OBJECTS_PROMPT, ENVIRONMENT_PROMPT, OCR_PROMPT):
        assert "emotion" not in prompt and "未知" not in prompt
    assert "包含动物" in OBJECTS_PROMPT and "不包含人物" in OBJECTS_PROMPT
    assert '"text_blocks"' in OCR_PROMPT and "未检测到文字" not in OCR_PROMPT
    assert '"environment"' in ENVIRONMENT_PROMPT
```

- [ ] **Step 2: 改写 `tests/test_face_phase_unit.py` 的 VLM 部分**

把 `from mgx.vlm.extractor import EMPTY_SEMANTICS, PipelineSemantics` 换成：

```python
from mgx.vlm.prompts import OCR_PROMPT

RESPONSE = {
    "caption": "cap", "activity": "act", "fuzzy_time": "t", "fuzzy_location": "loc",
    "objects": ["杯"], "environment": "户外", "text_blocks": [], "all_text": "",
}


def _vlm_file(tmp_path, run_id):
    return run_dir(run_id, data_root=tmp_path) / "cache" / "vlm" / "1.json"
```

把 `test_run_vlm_semantics_writes_cache` 和 `test_run_vlm_semantics_failure_writes_no_cache` 整体替换为：

```python
def test_run_vlm_semantics_writes_cache(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    out = phases_face_vlm.run_vlm_semantics(run_id, data_root=tmp_path, invoke=lambda p, i, m: RESPONSE)
    assert out == {"photo_count": 1, "done": 1, "failed": 0}
    data = json.loads(_vlm_file(tmp_path, run_id).read_text(encoding="utf-8"))
    assert data["photo_id"] == 1
    assert data["caption"] == "cap" and data["objects"] == ["杯"] and data["environment"] == "户外"


def test_run_vlm_semantics_keeps_successes_and_retries_only_missing(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    out = phases_face_vlm.run_vlm_semantics(
        run_id, data_root=tmp_path, invoke=lambda p, i, m: None if p == OCR_PROMPT else RESPONSE
    )
    assert out == {"photo_count": 1, "done": 0, "failed": 1}
    data = json.loads(_vlm_file(tmp_path, run_id).read_text(encoding="utf-8"))
    assert data["caption"] == "cap" and "text_blocks" not in data

    calls = []
    out = phases_face_vlm.run_vlm_semantics(
        run_id, data_root=tmp_path, invoke=lambda p, i, m: calls.append(p) or RESPONSE
    )
    assert calls == [OCR_PROMPT]
    assert out == {"photo_count": 1, "done": 1, "failed": 0}


def test_run_vlm_semantics_all_failed_writes_no_cache(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    out = phases_face_vlm.run_vlm_semantics(run_id, data_root=tmp_path, invoke=lambda p, i, m: None)
    assert out == {"photo_count": 1, "done": 0, "failed": 1}
    assert not _vlm_file(tmp_path, run_id).exists()
```

删除 `tests/test_vlm_objects_parse.py`：

```bash
git rm tests/test_vlm_objects_parse.py
```

- [ ] **Step 3: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_vlm_extractor.py tests/test_face_phase_unit.py -q`
Expected: FAIL，`ImportError: cannot import name 'ENVIRONMENT_PROMPT'`

- [ ] **Step 4: 重写 `mgx/vlm/prompts.py`**

```python
"""Photo info extraction prompts shared by the memory graph and the OmniQuery baseline (Chinese only)."""

SHARED_PROMPT = """
<task>分析这张照片，提取以下信息。</task>

<instructions>
1. caption：用 1-2 句话描述照片，包括主要主题、关键视觉元素和重要上下文。
2. activity：推断照片中的人正在进行的活动，如工作、运动、用餐、社交。无法确定时返回空字符串 ""。
3. fuzzy_time：根据可见线索推断大概时间，如季节、月份区间、昼夜、节日特征、人物生命阶段。用逗号分隔的简短短语。没有把握时返回空字符串 ""。
4. fuzzy_location：根据可见线索推断大概地点，如场地类型、建筑风格、自然或城市景观、文化标记。用逗号分隔的简短短语。没有把握时返回空字符串 ""。
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"caption": "...", "activity": "...", "fuzzy_time": "...", "fuzzy_location": "..."}
</output_format>
""".strip()

OBJECTS_PROMPT = """
<task>列出这张照片中清晰可见的物体。</task>

<instructions>
- 每个物体用简短名词短语表示，不重复，最多 20 个
- 包含动物
- 不包含人物
- 不要单独列出颜色、形状、纹理
- 没有物体时返回空列表
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"objects": ["...", "..."]}
</output_format>
""".strip()

ENVIRONMENT_PROMPT = """
<task>
  分析这张图片，推断拍摄环境。
</task>

<instructions>
  - 用一句话描述可见的环境线索（不局限于单个标签）。
  - 涉及室内/户外、场地类型、明显设施、标识牌、灯光、座椅/舞台/背景板等能缩小场景的线索。
  - 即便不确定，也给出尽力的描述，不要留空。
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"reason": "<简要说明为什么推断是这个环境>", "environment": "<一句话描述环境和线索>"}
</output_format>
""".strip()

OCR_PROMPT = """
<task>识别这张图片中所有可见的文字。</task>

<instructions>
  - 包括标志、标签和物体上的文字，屏幕上的文字，可读的手写文字，任何语言的文字，数字和符号
  - 每段独立的文字作为 text_blocks 中的一项
  - all_text 是所有文字按阅读顺序合并成的一个字符串
  - 没有文字时 text_blocks 返回空列表，all_text 返回空字符串 ""
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"text_blocks": ["...", "..."], "all_text": "..."}
</output_format>
""".strip()
```

- [ ] **Step 5: 新建 `mgx/vlm/cache.py`**

```python
"""Per-photo VLM cache: `cache/vlm/<photo_id>.json`, shared by the graph and the baseline."""

from __future__ import annotations

import json
from pathlib import Path

from mgx.config import CACHE_ROOT_PATH
from mgx.photo_io.manifest import run_dir


def vlm_cache_dir(run_id: str, data_root: Path) -> Path:
    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else run_dir(run_id, data_root=data_root)
    return base / "cache" / "vlm"


def load_vlm(cache_dir: Path, photo_id: int) -> dict:
    path = cache_dir / f"{photo_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_vlm(cache_dir: Path, photo_id: int, data: dict) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / f"{photo_id}.json").write_text(
        json.dumps({**data, "photo_id": photo_id}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
```

- [ ] **Step 6: 重写 `mgx/vlm/extractor.py`**

```python
"""Photo info extraction shared by the memory graph and the OmniQuery baseline: four VLM calls."""

from __future__ import annotations

import base64
import mimetypes
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.vlm.prompts import ENVIRONMENT_PROMPT, OBJECTS_PROMPT, OCR_PROMPT, SHARED_PROMPT

MAX_OBJECTS = 20

GROUP_FIELDS = {
    "shared": ("caption", "activity", "fuzzy_time", "fuzzy_location"),
    "objects": ("objects",),
    "environment": ("environment",),
    "ocr": ("text_blocks", "all_text"),
}
_GROUP_PROMPTS = {
    "shared": SHARED_PROMPT,
    "objects": OBJECTS_PROMPT,
    "environment": ENVIRONMENT_PROMPT,
    "ocr": OCR_PROMPT,
}

Invoke = Callable[[str, Path, str], Optional[Any]]


def vlm_model() -> str:
    return os.getenv("MGX_VLM_MODEL", "qwen3.8-max")


def ocr_model() -> str:
    return os.getenv("MGX_OCR_MODEL", "qwen-vl-ocr")


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _strings(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(s.strip() for s in raw if isinstance(s, str) and s.strip()))


def normalize_objects(raw, limit: int = MAX_OBJECTS) -> list[str]:
    return _strings(raw)[:limit]


def _parse_group(group: str, data: dict) -> dict:
    if group == "objects":
        return {"objects": normalize_objects(data.get("objects"))}
    if group == "ocr":
        return {"text_blocks": _strings(data.get("text_blocks")), "all_text": _text(data.get("all_text"))}
    return {field: _text(data.get(field)) for field in GROUP_FIELDS[group]}


def _group_done(cached: dict, group: str) -> bool:
    if not all(field in cached for field in GROUP_FIELDS[group]):
        return False
    return group != "objects" or isinstance(cached["objects"], list)


def missing_groups(cached: dict) -> list[str]:
    return [group for group in GROUP_FIELDS if not _group_done(cached, group)]


def extract_missing(image_path: Path, cached: dict, *, invoke: Invoke) -> dict:
    """Run only the calls whose fields are absent; a failed call leaves its fields absent."""
    out = dict(cached)
    for group in missing_groups(cached):
        model = ocr_model() if group == "ocr" else vlm_model()
        data = invoke(_GROUP_PROMPTS[group], image_path, model)
        if isinstance(data, dict):
            out.update(_parse_group(group, data))
    return out


def _data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


@lru_cache(maxsize=None)
def _engine(model: str):
    from mgx.llm import QwenEngine

    return QwenEngine(model_name=model)


def default_invoke(prompt: str, image_path: Path, model: str) -> Optional[Any]:
    from mgx.llm import invoke_json_with_backoff

    return invoke_json_with_backoff(_engine(model), prompt, image=_data_url(Path(image_path)))
```

- [ ] **Step 7: 改 `mgx/pipeline/phases_face_vlm.py`**

导入行 `from mgx.vlm.extractor import EMPTY_SEMANTICS, extract_for_photo` 换成：

```python
from mgx.vlm.cache import load_vlm, save_vlm, vlm_cache_dir
from mgx.vlm.extractor import Invoke, default_invoke, extract_missing, missing_groups
```

`run_vlm_semantics` 整体替换为：

```python
def run_vlm_semantics(run_id: str, *, data_root: Path | None = None, invoke: Invoke = default_invoke) -> dict:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    out_dir = vlm_cache_dir(run_id, root)
    conn, rows = _photos(run_id, root)
    conn.close()
    done = 0
    for row in rows:
        cached = load_vlm(out_dir, row["id"])
        if missing_groups(cached):
            merged = extract_missing(_image_path(row), cached, invoke=invoke)
            if merged != cached:
                save_vlm(out_dir, row["id"], merged)
            cached = merged
        done += not missing_groups(cached)
    return {"photo_count": len(rows), "done": done, "failed": len(rows) - done}
```

- [ ] **Step 8: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_vlm_extractor.py tests/test_face_phase_unit.py -q`
Expected: 全部 PASS

- [ ] **Step 9: 确认没有残留引用**

Run: `rg -n "extract_for_photo|parse_semantics|EMPTY_SEMANTICS|PipelineSemantics|get_ai_semantics_prompt" mgx scripts tests`
Expected: 无输出

- [ ] **Step 10: 提交**

```bash
git add mgx/vlm mgx/pipeline/phases_face_vlm.py tests/test_vlm_extractor.py tests/test_face_phase_unit.py
git commit -m "feat(vlm): four-call extraction with per-group cache and backfill"
```

---

### Task 3: 节点 payload 新字段、environment_edge、去掉语义边系数

**Files:**
- Modify: `mgx/graph/repository.py:9,21-33,57,72,99-102`
- Modify: `mgx/graph/schema.py:13-25`
- Modify: `mgx/graph/edge_builders.py:130-143,162-169`
- Modify: `tests/test_build_graph.py`
- Create: `tests/test_semantic_edges.py`

**Interfaces:**
- Consumes: `vlm_cache_dir`、`load_vlm`（Task 2）
- Produces: memory payload 键 `environment: str`、`text_blocks: list[str]`、`all_text: str`；边表 `environment_edge`；`build_graph_for_run` 返回值多出 `environment_edge_count`

- [ ] **Step 1: 写失败测试 `tests/test_semantic_edges.py`**

```python
import pytest

from mgx.graph import edge_builders
from mgx.graph.schema import ExplorerNode, connect_graph_db

FIELDS = {"ai_time": "夏季", "ai_location": "海边", "ai_event": "游泳", "environment": "户外沙滩"}
TABLES = ("ai_time_edge", "ai_location_edge", "ai_event_edge", "environment_edge")


def _nodes(left_extra=None):
    left = ExplorerNode(node_id=1, photo_id=1, payload={**FIELDS, **(left_extra or {})})
    right = ExplorerNode(node_id=2, photo_id=2, payload=dict(FIELDS))
    return left, right


def test_semantic_edges_use_plain_cosine(tmp_path, monkeypatch):
    monkeypatch.setattr(edge_builders, "text_similarity", lambda l, r, cache: 0.8)
    conn = connect_graph_db(tmp_path / "graph.db")
    edge_builders.build_ai_semantic_edges(conn, *_nodes(), {})
    for table in TABLES:
        assert conn.execute(f"SELECT weight FROM {table}").fetchone()[0] == pytest.approx(0.8)


def test_environment_edge_skipped_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(edge_builders, "text_similarity", lambda l, r, cache: 0.8)
    conn = connect_graph_db(tmp_path / "graph.db")
    edge_builders.build_ai_semantic_edges(conn, *_nodes({"environment": ""}), {})
    assert conn.execute("SELECT COUNT(*) FROM environment_edge").fetchone()[0] == 0
```

- [ ] **Step 2: 扩展 `tests/test_build_graph.py`**

在 `test_build_graph_for_run_creates_object_edge_without_sam` 中，把两行 `_write_vlm` 改为：

```python
    _write_vlm(run_id, tmp_path, 1, caption="喝咖啡", objects=["咖啡杯", "背包"], environment="室内咖啡馆", all_text="拿铁")
    _write_vlm(run_id, tmp_path, 2, caption="街景", objects=["咖啡杯"], environment="室内咖啡馆")
```

在 `assert payloads[0]["objects"] == ["咖啡杯", "背包"]` 之后加：

```python
    assert out["environment_edge_count"] == 1
    assert payloads[0]["environment"] == "室内咖啡馆"
    assert payloads[0]["all_text"] == "拿铁" and payloads[1]["all_text"] == ""
    assert payloads[0]["text_blocks"] == []
```

- [ ] **Step 3: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_semantic_edges.py tests/test_build_graph.py -q`
Expected: FAIL，`no such table: environment_edge` / `KeyError: 'environment_edge_count'`

- [ ] **Step 4: 实现**

`mgx/graph/schema.py` 的 `EDGE_TABLES`，在 `"ai_event_edge",` 后插入一行：

```python
    "environment_edge",
```

`mgx/graph/edge_builders.py` 中 `build_ai_semantic_edges` 函数体替换为：

```python
    for field, table in (
        ("ai_time", "ai_time_edge"),
        ("ai_location", "ai_location_edge"),
        ("ai_event", "ai_event_edge"),
        ("environment", "environment_edge"),
    ):
        l_text, r_text = str(left.payload.get(field) or ""), str(right.payload.get(field) or "")
        if normalize_text(l_text) and normalize_text(r_text):
            insert_edge(conn, table, left.node_id, right.node_id, text_similarity(l_text, r_text, text_cache))
```

`warmup_text_embeddings` 中把 `("ai_time", "ai_location", "ai_event")` 改为 `("ai_time", "ai_location", "ai_event", "environment")`。

`mgx/graph/repository.py`：
- 删除 `_vlm_cache_dir` 与 `_load_vlm` 两个函数
- 导入改为 `from mgx.config import DATA_ROOT`，并加 `from mgx.vlm.cache import load_vlm, vlm_cache_dir`
- `vlm_dir = _vlm_cache_dir(run_id, root)` 改为 `vlm_dir = vlm_cache_dir(run_id, root)`
- `sem = _load_vlm(vlm_dir, photo_id)` 改为 `sem = load_vlm(vlm_dir, photo_id)`
- payload 字典里 `"objects": sem.get("objects", []),` 之后加三行：

```python
            "environment": sem.get("environment", ""),
            "text_blocks": sem.get("text_blocks", []),
            "all_text": sem.get("all_text", ""),
```

- [ ] **Step 5: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_semantic_edges.py tests/test_build_graph.py tests/test_graph_schema_no_sam.py tests/test_object_edge.py -q`
Expected: 全部 PASS

- [ ] **Step 6: 提交**

```bash
git add mgx/graph/schema.py mgx/graph/edge_builders.py mgx/graph/repository.py tests/test_semantic_edges.py tests/test_build_graph.py
git commit -m "feat(graph): environment_edge and plain cosine for semantic edges"
```

---

### Task 4: Baseline 读图谱 VLM 缓存，去掉 emotion

**Files:**
- Modify: `mgx/baseline/runner.py`
- Modify: `mgx/baseline/store.py:14-35,65-69,82-89`
- Modify: `mgx/baseline/memories.py`
- Modify: `scripts/run_omniquery_baseline.py`
- Delete: `mgx/baseline/info_extractor.py`、`mgx/baseline/info_prompts.py`、`tests/test_omniquery_info_extractor.py`
- Modify: `tests/test_omniquery_runner.py`、`tests/test_omniquery_memory_fields.py`、`tests/test_omniquery_prompts.py`

**Interfaces:**
- Consumes: `vlm_cache_dir`、`load_vlm`、`missing_groups`（Task 2）
- Produces: `run_omniquery_baseline(run_id, *, data_root, info_only=False, invoke_text=None, limit=None) -> dict`（去掉 `invoke_info`）；缓存不全时抛 `RuntimeError`，消息里有照片 id

- [ ] **Step 1: 改测试 `tests/test_omniquery_runner.py`**

把 `_stubs` 替换为下面两个辅助函数，并在 `_make_run` 末尾、`return` 之前调用 `_write_vlm(tmp_path, run_id, 1)`：

```python
FULL_INFO = {
    "caption": "树", "activity": "走", "fuzzy_time": "白天", "fuzzy_location": "校园",
    "objects": ["树"], "environment": "户外", "text_blocks": ["牌"], "all_text": "牌",
}


def _write_vlm(tmp_path: Path, run_id: str, photo_id: int, **overrides) -> None:
    d = tmp_path / "runs" / run_id / "cache" / "vlm"
    d.mkdir(parents=True, exist_ok=True)
    data = {**FULL_INFO, **overrides, "photo_id": photo_id}
    (d / f"{photo_id}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _invoke_text(prompts: list | None = None):
    def invoke_text(prompt):
        if prompts is not None:
            prompts.append(prompt)
        return {"json": {"composite_contexts": [{"event_name": "散步", "memory_ids": ["1"]}], "knowledge": [{"knowledge": "常在校园走路", "memory_ids": ["1"]}]}}
    return invoke_text
```

`test_runner_writes_report_without_graph` 替换为：

```python
def test_runner_writes_report_without_graph(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    prompts: list = []

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text(prompts))
    db = tmp_path / "runs" / run_id / "baseline.db"
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT exif_time, caption, memory_id, people, note, text_blocks, address_nearest_poi, objects, environment FROM photo_info WHERE photo_id=1"
    ).fetchone()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(photo_info)")}
    contexts = conn.execute("SELECT stage, window_index FROM composite_contexts").fetchall()
    knowledge = conn.execute(
        "SELECT knowledge_type, title, summary, knowledge_json, source_run_id FROM akb_knowledge"
    ).fetchall()
    conn.close()
    assert row[0] == "2022-01-25T19:14:42"
    assert row[1] == "树"
    assert row[2:5] == ("1", "", "")
    assert json.loads(row[5]) == ["牌"]
    assert row[6] == "附中"
    assert json.loads(row[7]) == ["树"]
    assert row[8] == "户外"
    assert "emotion" not in cols
    assert contexts[0] == ("window", 1)
    assert knowledge[0][0] == "omniquery"
    assert knowledge[0][2] == "常在校园走路"
    knowledge_payload = json.loads(knowledge[0][3])
    assert knowledge_payload["memory_ids"] == ["1"]
    assert knowledge_payload["stage"] == "window"
    assert knowledge[0][4] == run_id
    assert any("户外" in p for p in prompts) and not any("emotion" in p for p in prompts)
    assert not (tmp_path / "runs" / run_id / "graph.db").exists()
```

`test_runner_info_only_and_manifest_path_fallback` 替换为：

```python
def test_runner_info_only_and_manifest_path_fallback(tmp_path: Path):
    run_id, photo = _make_run(tmp_path, jpeg_path=None)

    run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    jpeg = conn.execute("SELECT jpeg_path FROM photo_info").fetchone()[0]
    others = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("composite_contexts", "akb_knowledge")]
    conn.close()
    assert jpeg == str(photo.resolve())
    assert others == [0, 0]
```

`test_runner_embeds_knowledge_only_when_skip_embedding`、`test_runner_stores_real_embedding_when_api_key_set`、`test_runner_leaves_embedding_null_without_key_or_skip` 三个测试里：删除 `invoke_info, invoke_text = _stubs([])` 这一行，把调用改为 `run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text())`。

`test_runner_limit_extracts_first_photo_only_and_skips_text` 替换为（第二张照片没有缓存，`limit=1` 时不应报错）：

```python
def test_runner_limit_reads_first_photo_only_and_skips_text(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    second = tmp_path / "b.jpg"
    second.write_bytes(b"jpeg")
    conn = connect_run_db(tmp_path / "runs" / run_id / "run.db")
    upsert_photo(conn, photo_id=2, path=str(second), jpeg_path=str(second), exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()

    def invoke_text(prompt):
        raise AssertionError("invoke_text must not be called when info_only")

    result = run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_text=invoke_text, limit=1)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    ids = [r[0] for r in conn.execute("SELECT photo_id FROM photo_info")]
    conn.close()
    assert result["photo_count"] == 1
    assert ids == [1]
```

删除 `test_runner_uses_seeded_info_cache_without_invoking` 与 `test_runner_commits_first_photo_when_second_fails_and_keeps_cache`，新增：

```python
def test_runner_refuses_incomplete_vlm_cache(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    data = {k: v for k, v in FULL_INFO.items() if k != "environment"}
    (tmp_path / "runs" / run_id / "cache" / "vlm" / "1.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(RuntimeError, match=r"\[1\]"):
        run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True)
    assert not (tmp_path / "runs" / run_id / "baseline.db").exists()
```

- [ ] **Step 2: 改其他 baseline 测试**

`tests/test_omniquery_memory_fields.py` 的 `test_memory_uses_exif_and_amap_not_vlm_time` 替换为：

```python
def test_memory_uses_exif_and_amap_not_vlm_time():
    info = {
        "caption": "合影",
        "objects": ["学位服"],
        "environment": "操场",
        "activity": "毕业",
        "all_text": "",
        "text_blocks": [],
        "fuzzy_time": "白天",
        "fuzzy_location": "校园",
        "time": "1999-01-01T00:00:00",
        "address_full": "模型编造地址",
    }
    memory = info_to_memory(info, photo_id=16, exif_time="2022-01-25T19:14:42", address_full="云南省昆明市五华区")
    assert memory["memory_id"] == "16"
    assert memory["time"] == "2022-01-25T19:14:42"
    assert memory["address_full"] == "云南省昆明市五华区"
    assert memory["caption"] == "合影"
    assert memory["objects"] == ["学位服"]
    assert memory["people"] == ""
    assert memory["note"] == ""
    assert set(memory) == {
        "memory_id", "time", "address_full", "fuzzy_time", "fuzzy_location",
        "caption", "note", "objects", "people", "environment", "activity",
        "all_text", "text_blocks",
    }
```

`tests/test_omniquery_prompts.py`：删除第 1 行 `import mgx.baseline.info_prompts as info_prompts`、第 7 行 `from mgx.baseline.info_prompts import EXTRACT_OBJECTS_PROMPT`、`test_prompts_keep_chinese_task_text` 里的 `assert "仔细分析这张图片" in EXTRACT_OBJECTS_PROMPT`、`test_prompts_omit_theme_tags` 开头三条 `hasattr(info_prompts, ...)` 断言。

删除旧模块与它的测试：

```bash
git rm mgx/baseline/info_extractor.py mgx/baseline/info_prompts.py tests/test_omniquery_info_extractor.py
```

- [ ] **Step 3: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_omniquery_runner.py tests/test_omniquery_memory_fields.py tests/test_omniquery_prompts.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.baseline.info_extractor'`（runner 还在 import 已删除的模块）

- [ ] **Step 4: 实现**

`mgx/baseline/runner.py` 整体替换为：

```python
"""Run the OmniQuery baseline over an existing mgx photo run and write baseline.db."""

from __future__ import annotations

from pathlib import Path

from mgx.baseline.memories import info_to_memory, sort_memories
from mgx.baseline.store import (
    connect_baseline_db,
    insert_contexts,
    insert_knowledge,
    insert_photo_info,
)
from mgx.baseline.topic_extractor import extract_topics
from mgx.photo_io.db import connect_run_db
from mgx.photo_io.manifest import load_manifest, run_dir
from mgx.vlm.cache import load_vlm, vlm_cache_dir
from mgx.vlm.extractor import GROUP_FIELDS, missing_groups

INFO_FIELDS = tuple(field for fields in GROUP_FIELDS.values() for field in fields)


def run_omniquery_baseline(
    run_id: str,
    *,
    data_root: Path,
    info_only: bool = False,
    invoke_text=None,
    limit: int | None = None,
) -> dict:
    base = run_dir(run_id, data_root=data_root)
    manifest_paths = {p["id"]: p["path"] for p in load_manifest(run_id, data_root=data_root)["photos"]}
    run_conn = connect_run_db(base / "run.db")
    photos = run_conn.execute("SELECT * FROM photos ORDER BY id LIMIT ?", (-1 if limit is None else limit,)).fetchall()
    run_conn.close()

    vlm_dir = vlm_cache_dir(run_id, data_root)
    infos = {photo["id"]: load_vlm(vlm_dir, photo["id"]) for photo in photos}
    incomplete = [photo_id for photo_id, info in infos.items() if missing_groups(info)]
    if incomplete:
        raise RuntimeError(f"VLM cache incomplete for photo ids {incomplete}; run the vlm_semantics phase first")

    db_path = base / "baseline.db"
    db_path.unlink(missing_ok=True)
    conn = connect_baseline_db(db_path)

    memories = []
    for photo in photos:
        photo_id = photo["id"]
        info = {field: infos[photo_id][field] for field in INFO_FIELDS}
        insert_photo_info(
            conn,
            {
                "photo_id": photo_id,
                "jpeg_path": photo["jpeg_path"] or manifest_paths[photo_id],
                "exif_time": photo["exif_time"],
                "address_full": photo["address_full"],
                "address_nearest_poi": photo["address_nearest_poi"],
                "address_admin_json": photo["address_admin_json"],
                **info,
            },
        )
        memories.append(
            info_to_memory(info, photo_id=photo_id, exif_time=photo["exif_time"], address_full=photo["address_full"])
        )
    conn.commit()

    context_count = knowledge_count = 0
    if not info_only:
        result = extract_topics(sort_memories(memories), invoke=invoke_text)
        insert_contexts(conn, result["composite_contexts"])
        insert_knowledge(conn, result["knowledge"], run_id=run_id)
        conn.commit()
        context_count = len(result["composite_contexts"])
        knowledge_count = len(result["knowledge"])
    conn.close()
    return {
        "run_id": run_id,
        "photo_count": len(photos),
        "context_count": context_count,
        "knowledge_count": knowledge_count,
        "db_path": str(db_path),
    }
```

`mgx/baseline/store.py`：
- `BASELINE_DDL` 的 `photo_info` 删除 `    emotion TEXT,` 这一行
- `_PHOTO_COLUMNS` 删除 `"emotion", `
- `insert_photo_info` 里的两行 `text_blocks` 处理替换为：

```python
    for key in ("objects", "text_blocks"):
        if isinstance(values.get(key), list):
            values[key] = json.dumps(values[key], ensure_ascii=False)
```

`mgx/baseline/memories.py`：`_FIELDS` 替换为：

```python
_FIELDS = (
    "memory_id", "time", "address_full", "fuzzy_time", "fuzzy_location",
    "caption", "note", "objects", "people", "environment", "activity",
    "all_text", "text_blocks",
)
```

`info_to_memory` 的字典里：`"objects": info.get("objects") or "",` 改为 `"objects": info.get("objects") or [],`；删除 `"emotion": ...` 行；在 `"all_text"` 行之后加 `"text_blocks": info.get("text_blocks") or [],`。

`scripts/run_omniquery_baseline.py`：删除 `import base64`、`_data_url` 函数、`invoke_info` 函数和 `invoke_info=invoke_info,` 参数。`engines` 字典与 `engine()` 只剩文本模型使用，保留原样。

- [ ] **Step 5: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_omniquery_runner.py tests/test_omniquery_memory_fields.py tests/test_omniquery_prompts.py -q`
Expected: 全部 PASS

Run: `rg -n "info_extractor|info_prompts|omniquery_info|invoke_info|emotion|INFO_IMAGE_MODEL|INFO_OCR_MODEL" mgx scripts tests`
Expected: 无输出

- [ ] **Step 6: 提交**

```bash
git add -A mgx/baseline scripts/run_omniquery_baseline.py tests/test_omniquery_runner.py tests/test_omniquery_memory_fields.py tests/test_omniquery_prompts.py tests/test_omniquery_info_extractor.py
git commit -m "feat(baseline): read the shared VLM cache, drop emotion and own extraction"
```

---

### Task 5: 生成三类标签

**Files:**
- Create: `mgx/mining/tagging.py`
- Test: `tests/test_mining_tagging.py`

**Interfaces:**
- Consumes: `invoke_json_with_backoff`（Task 1）、`vlm_model`（Task 2）；payload 字段 `ai_time`、`ai_location`、`ai_event`、`environment`、`all_text`（Task 3）
- Produces:
  - `TAG_KINDS = ("time", "location", "event")`
  - `split_phrases(text) -> list[str]`
  - `generate_tags(graph_conn, *, cache_dir: Path, invoke=default_invoke) -> {"time": int, "location": int, "event": int, "failed": int}`。先删掉全部 `unit_type='alias'` 再写入；`invoke(prompt) -> dict | None`

- [ ] **Step 1: 写失败测试**

```python
import json

import pytest

from mgx.graph.schema import connect_graph_db
from mgx.mining.tagging import generate_tags, split_phrases


def _graph(tmp_path, payloads):
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id, payload in payloads.items():
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    conn.commit()
    return conn


def _alias_rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT alias_kind, text FROM context_text_units WHERE unit_type='alias' ORDER BY id"
    )]


BEACH = {"ai_time": "夏季, 白天，夏季", "ai_location": "海边", "ai_event": "游泳", "environment": "户外沙滩", "all_text": ""}


def test_generate_tags_writes_alias_units_and_caches(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    prompts = []

    def invoke(prompt):
        prompts.append(prompt)
        return {"location": ["海边", " ", "沙滩", "海边", "浴场", "码头"], "event": ["游泳"]}

    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=invoke)
    assert _alias_rows(conn) == [
        ("time", "夏季"), ("time", "白天"),
        ("location", "海边"), ("location", "沙滩"), ("location", "浴场"),
        ("event", "游泳"),
    ]
    assert stats == {"time": 2, "location": 3, "event": 1, "failed": 0}
    assert "户外沙滩" in prompts[0] and "游泳" in prompts[0]

    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: pytest.fail("cache hit expected"))
    assert stats["location"] == 3 and len(_alias_rows(conn)) == 6


def test_failed_tag_call_keeps_time_tags_and_writes_no_cache(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: None)
    assert stats == {"time": 2, "location": 0, "event": 0, "failed": 1}
    assert not (tmp_path / "tags" / "1.json").exists()


def test_empty_inputs_skip_model_call(tmp_path):
    conn = _graph(tmp_path, {1: {"ai_time": ""}})
    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: pytest.fail("no call expected"))
    assert stats == {"time": 0, "location": 0, "event": 0, "failed": 0}


def test_split_phrases():
    assert split_phrases("夏季，白天、夜晚; 冬, 夏季") == ["夏季", "白天", "夜晚", "冬"]
    assert split_phrases(None) == []
```

- [ ] **Step 2: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_tagging.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.mining.tagging'`

- [ ] **Step 3: 实现 `mgx/mining/tagging.py`**

```python
"""Per-photo time/location/event tags written as `alias` units; they replace human aliases in mining."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.graph.context_units import text_hash

TAG_KINDS = ("time", "location", "event")
MAX_TAGS = 3
_SPLIT_RE = re.compile(r"[,，、;；]")

TAG_PROMPT = """<task>根据一张照片的文字描述，给出地点标签和事件标签。</task>

<input>
环境：{environment}
模糊地点：{fuzzy_location}
事件：{event}
照片中的文字：{all_text}
</input>

<rules>
- location：1-3 个地点标签，描述拍摄场所，如「火锅店」「海边」「外滩」
- event：1-3 个事件标签，描述正在发生的事，如「朋友聚餐」「毕业典礼」
- 标签是中文短名词短语，可以用地名、店名、景点、活动名等专名
- 不要包含人名
- 照片中的文字只用来辨认场所和活动（如招牌、横幅）；与画面活动无关的文字不要生成标签
- 无法判断时返回空列表
</rules>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{{"location": ["..."], "event": ["..."]}}
</output_format>
"""

Invoke = Callable[[str], Optional[Any]]


def split_phrases(text) -> list[str]:
    return list(dict.fromkeys(p.strip() for p in _SPLIT_RE.split(str(text or "")) if p.strip()))


def _tag_list(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(s.strip() for s in raw if isinstance(s, str) and s.strip()))[:MAX_TAGS]


def default_invoke(prompt: str) -> Optional[Any]:
    from mgx.llm import QwenEngine, invoke_json_with_backoff
    from mgx.vlm.extractor import vlm_model

    return invoke_json_with_backoff(QwenEngine(model_name=vlm_model()), prompt)


def _model_tags(payload: dict, cache_file: Path, invoke: Invoke) -> dict | None:
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    fields = {
        "environment": str(payload.get("environment") or "").strip(),
        "fuzzy_location": str(payload.get("ai_location") or "").strip(),
        "event": str(payload.get("ai_event") or "").strip(),
        "all_text": str(payload.get("all_text") or "").strip(),
    }
    if not any(fields.values()):
        return {"location": [], "event": []}
    data = invoke(TAG_PROMPT.format(**fields))
    if not isinstance(data, dict):
        return None
    tags = {"location": _tag_list(data.get("location")), "event": _tag_list(data.get("event"))}
    cache_file.write_text(json.dumps(tags, ensure_ascii=False), encoding="utf-8")
    return tags


def generate_tags(graph_conn, *, cache_dir: Path, invoke: Invoke = default_invoke) -> dict[str, int]:
    """Rewrite all `alias` units from node payloads; returns tag counts per kind and failed photo count."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    graph_conn.execute("DELETE FROM context_text_units WHERE unit_type='alias'")
    now = datetime.now(timezone.utc).isoformat()
    stats = {kind: 0 for kind in TAG_KINDS}
    failed = 0
    rows = graph_conn.execute(
        "SELECT id, photo_id, payload_json FROM nodes WHERE type='memory' ORDER BY photo_id"
    ).fetchall()
    for row in rows:
        payload = json.loads(row["payload_json"])
        tags = _model_tags(payload, cache_dir / f"{row['photo_id']}.json", invoke)
        if tags is None:
            failed += 1
            tags = {"location": [], "event": []}
        tags["time"] = split_phrases(payload.get("ai_time"))
        for kind in TAG_KINDS:
            for text in tags[kind]:
                graph_conn.execute(
                    "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
                    " VALUES (?, ?, 'alias', ?, ?, ?, '{}', ?)",
                    (row["id"], row["photo_id"], kind, text, text_hash(text), now),
                )
                stats[kind] += 1
    graph_conn.commit()
    return {**stats, "failed": failed}
```

- [ ] **Step 4: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_tagging.py -q`
Expected: `4 passed`

- [ ] **Step 5: 提交**

```bash
git add mgx/mining/tagging.py tests/test_mining_tagging.py
git commit -m "feat(mining): generate time/location/event tags from extraction fields"
```

---

### Task 6: 标签查询、合并 kind 与人物编号

**Files:**
- Create: `mgx/mining/labels.py`
- Create: `tests/conftest.py`
- Modify: `mgx/mining/consolidation/__init__.py:30-41,56`
- Modify: `mgx/mining/consolidation/text_alias_normalize.py:79-83`
- Test: `tests/test_mining_labels.py`、`tests/test_mining_consolidation.py`

**Interfaces:**
- Consumes: `TAG_KINDS`（Task 5）
- Produces:
  - `canonical_names(graph_conn, kind) -> dict[str, str]`（变体 → 规范名）
  - `photo_tags(graph_conn, kind) -> dict[int, list[str]]`（照片 → 去重后的规范名，按写入顺序）
  - `photo_persons(graph_conn) -> dict[int, list[str]]`（照片 → 人物编号）
  - `label_counts(by_photo) -> Counter[str]`（每个标签出现的照片数）
  - fixture `tagged_graph`：3 张照片，`location` 火锅店(1)/火锅馆(2，已合并到火锅店)/海边(3)，`event` 聚餐(1,2)，`time` 夏季(1,2,3)，人物「人物#1」在照片 1、2；payload 有 `environment`=`环境{id}`、`all_text`=`招牌{id}`、城市「厦门市」

- [ ] **Step 1: 新建 `tests/conftest.py`**

```python
import json

import pytest

from mgx.graph.context_units import text_hash
from mgx.graph.schema import connect_graph_db

TAGGED_TIMES = {1: "2025-07-12T10:00:00", 2: "2025-07-12T19:00:00", 3: "2025-08-01T09:00:00"}
TAGGED_UNITS = [
    (1, "location", "火锅店"), (2, "location", "火锅馆"), (3, "location", "海边"),
    (1, "event", "聚餐"), (2, "event", "聚餐"),
    (1, "time", "夏季"), (2, "time", "夏季"), (3, "time", "夏季"),
]


def insert_alias_unit(conn, photo_id, kind, text):
    conn.execute(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
        " VALUES (?, ?, 'alias', ?, ?, ?, '{}', 'now')",
        (photo_id, photo_id, kind, text, text_hash(text)),
    )


@pytest.fixture
def tagged_graph(tmp_path):
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id, ts in TAGGED_TIMES.items():
        payload = {
            "photo_id": photo_id,
            "time": {"absolute": ts, "year": int(ts[:4]), "month": int(ts[5:7]), "day": int(ts[8:10])},
            "location": {"full": "厦门市思明区", "admin": {"city": "厦门市"}},
            "ai_event": f"事件{photo_id}",
            "environment": f"环境{photo_id}",
            "all_text": f"招牌{photo_id}",
        }
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    for photo_id, kind, text in TAGGED_UNITS:
        insert_alias_unit(conn, photo_id, kind, text)
    conn.execute(
        "INSERT INTO consolidated_entities (id, entity_type, entity_kind, canonical_label, source_ids_json, extra_json, confidence, created_at)"
        " VALUES ('alias_location_x', 'text_alias', 'location', '火锅店', '[]', ?, 0.9, 'now')",
        (json.dumps({"variants": ["火锅店", "火锅馆"]}, ensure_ascii=False),),
    )
    for unit_id, photo_id, source_id in [(1, 1, "f1"), (2, 2, "f2")]:
        conn.execute(
            "INSERT INTO context_visual_units (id, node_id, photo_id, unit_type, source_id, created_at)"
            " VALUES (?, ?, ?, 'face', ?, 'now')",
            (unit_id, photo_id, photo_id, source_id),
        )
    conn.execute(
        "INSERT INTO consolidated_entities (id, entity_type, canonical_label, source_ids_json, extra_json, confidence, created_at)"
        " VALUES ('person_a', 'person', '人物#1', '[\"f1\", \"f2\"]', '{\"unit_ids\": [1, 2]}', 0.9, 'now')"
    )
    conn.commit()
    return conn
```

- [ ] **Step 2: 写失败测试 `tests/test_mining_labels.py`**

```python
import json
from collections import Counter

from conftest import insert_alias_unit
from mgx.graph.schema import connect_graph_db
from mgx.mining import consolidation
from mgx.mining.consolidation import run_full_consolidation
from mgx.mining.labels import canonical_names, label_counts, photo_persons, photo_tags


def test_photo_tags_map_variants_to_canonical(tagged_graph):
    assert canonical_names(tagged_graph, "location") == {"火锅店": "火锅店", "火锅馆": "火锅店"}
    assert photo_tags(tagged_graph, "location") == {1: ["火锅店"], 2: ["火锅店"], 3: ["海边"]}
    assert label_counts(photo_tags(tagged_graph, "location")) == Counter({"火锅店": 2, "海边": 1})
    assert label_counts(photo_tags(tagged_graph, "event")) == Counter({"聚餐": 2})


def test_photo_persons_from_face_clusters(tagged_graph):
    assert photo_persons(tagged_graph) == {1: ["人物#1"], 2: ["人物#1"]}


def test_tag_merges_run_for_time_location_event(tmp_path, monkeypatch):
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id in (1, 2):
        conn.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', '{}')", (photo_id, photo_id))
    for kind in ("time", "location", "event"):
        insert_alias_unit(conn, 1, kind, f"{kind}A")
        insert_alias_unit(conn, 2, kind, f"{kind}B")
    conn.commit()
    seen = []
    monkeypatch.setattr(
        consolidation, "find_alias_candidates_by_embedding",
        lambda c, kind, threshold: seen.append(kind) or [{"text_a": f"{kind}A", "text_b": f"{kind}B", "similarity": 0.9}],
    )
    monkeypatch.setattr(
        consolidation, "llm_confirm_alias_merges",
        lambda candidates, kind, alias_contexts: [{"canonical": f"{kind}A", "variant_texts": [f"{kind}A", f"{kind}B"], "reason": "同义"}],
    )

    stats = run_full_consolidation(conn)

    assert seen == ["time", "location", "event"]
    assert stats["text_alias_merges"] == 3
    assert photo_tags(conn, "location") == {1: ["locationA"], 2: ["locationA"]}
```

`tests/test_mining_consolidation.py` 的 `test_sync_face_units_feeds_person_clusters`：把 `row = conn.execute("SELECT source_ids_json FROM ...` 这行改为查询两列，并在后面追加断言：

```python
    row = conn.execute("SELECT canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person'").fetchone()
    assert row["canonical_label"] == "人物#1"
    assert sorted(json.loads(row["source_ids_json"])) == ["10", "11"]
    seeds = select_seeds(conn, total_photos=3)
    person = [s for s in seeds if s["entity_type"] == "person"]
    assert person and person[0]["photo_count"] == 2 and person[0]["entity_label"] == "人物#1"
```

- [ ] **Step 3: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_labels.py tests/test_mining_consolidation.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.mining.labels'`

- [ ] **Step 4: 实现 `mgx/mining/labels.py`**

```python
"""Photo → label lookups for mining: tags mapped to canonical names, and face-cluster person labels."""

from __future__ import annotations

import json
from collections import Counter


def canonical_names(graph_conn, kind: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    rows = graph_conn.execute(
        "SELECT canonical_label, extra_json FROM consolidated_entities WHERE entity_type='text_alias' AND entity_kind=?",
        (kind,),
    )
    for row in rows:
        for variant in json.loads(row["extra_json"] or "{}").get("variants", []):
            mapping[variant] = row["canonical_label"]
    return mapping


def _append(out: dict[int, list[str]], photo_id: int, label: str) -> None:
    labels = out.setdefault(int(photo_id), [])
    if label not in labels:
        labels.append(label)


def photo_tags(graph_conn, kind: str) -> dict[int, list[str]]:
    names = canonical_names(graph_conn, kind)
    out: dict[int, list[str]] = {}
    rows = graph_conn.execute(
        "SELECT photo_id, text FROM context_text_units WHERE unit_type='alias' AND alias_kind=? ORDER BY id",
        (kind,),
    )
    for row in rows:
        _append(out, row["photo_id"], names.get(row["text"], row["text"]))
    return out


def photo_persons(graph_conn) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    rows = graph_conn.execute(
        "SELECT id, canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person' ORDER BY id"
    ).fetchall()
    for row in rows:
        source_ids = json.loads(row["source_ids_json"] or "[]")
        if not source_ids:
            continue
        marks = ",".join("?" * len(source_ids))
        for face in graph_conn.execute(
            f"SELECT DISTINCT photo_id FROM context_visual_units WHERE source_id IN ({marks})", source_ids
        ):
            _append(out, face["photo_id"], row["canonical_label"] or row["id"])
    return out


def label_counts(by_photo: dict[int, list[str]]) -> Counter:
    return Counter(label for labels in by_photo.values() for label in labels)
```

- [ ] **Step 5: 改 consolidation**

`mgx/mining/consolidation/__init__.py`：

在顶部导入加 `from mgx.mining.tagging import TAG_KINDS`。

人脸聚类循环替换为：

```python
    face_clusters = sorted(cluster_faces(graph_conn, threshold=face_threshold), key=lambda fc: -len(fc["source_ids"]))
    for index, fc in enumerate(face_clusters, start=1):
        graph_conn.execute(
            "INSERT OR REPLACE INTO consolidated_entities (id, entity_type, canonical_label, source_ids_json, extra_json, confidence, created_at) VALUES (?, 'person', ?, ?, ?, ?, ?)",
            (fc["cluster_id"], f"人物#{index}",
             json.dumps(fc["source_ids"], ensure_ascii=False),
             json.dumps({"unit_ids": fc["unit_ids"]}, ensure_ascii=False),
             fc.get("confidence", 0.0), now),
        )
        face_count += 1
```

`for kind in ("time", "location", "person"):` 改为 `for kind in TAG_KINDS:`；注释 `# 3. Text alias normalization (for each kind)` 改为 `# 3. Tag merge (for each tag kind)`。

`mgx/mining/consolidation/text_alias_normalize.py` 做三处替换：

1. 在 `prompt = f"""` 这一行之前插入：

```python
    kind_label = {"time": "时间", "location": "地点", "event": "事件"}.get(kind, kind)
```

2. 旧：

```text
你是一个个人记忆知识库的规范化助手。用户为照片标记了 {kind} 别名，其中一些可能是对同一概念的不同表述。

以下是 embedding 相似度较高的候选别名对。请判断哪些对确实指代同一概念，应该合并：
```

新：

```text
你是一个个人记忆知识库的规范化助手。下面是从照片推断出的{kind_label}标签，其中一些可能是对同一概念的不同表述。

以下是 embedding 相似度较高的候选标签对。请判断哪些对确实指代同一概念，应该合并：
```

3. 旧：`- 只有指代同一件事/同一时期/同一地点的别名才应该合并`
   新：`- 只有指代同一件事/同一时期/同一地点的标签才应该合并`

在 `tests/test_mining_labels.py` 末尾追加 prompt 措辞测试：

```python
def test_merge_prompt_says_inferred_tags(monkeypatch):
    from mgx.mining.consolidation import text_alias_normalize

    prompts = []
    monkeypatch.setattr("mgx.llm.QwenEngine", lambda model_name: None)
    monkeypatch.setattr("mgx.llm.invoke_engine_json", lambda engine, prompt, **kw: prompts.append(prompt) or {"json": {"merge_groups": []}})
    text_alias_normalize.llm_confirm_alias_merges(
        [{"text_a": "海边", "text_b": "海滩", "similarity": 0.9}], kind="location", alias_contexts={}
    )
    assert "从照片推断出的地点标签" in prompts[0] and "别名" not in prompts[0]
```

- [ ] **Step 6: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_labels.py tests/test_mining_consolidation.py -q`
Expected: 全部 PASS

- [ ] **Step 7: 提交**

```bash
git add mgx/mining/labels.py mgx/mining/consolidation tests/conftest.py tests/test_mining_labels.py tests/test_mining_consolidation.py
git commit -m "feat(mining): canonical tag lookups, tag merges and numbered face clusters"
```

---

### Task 7: 种子、实体索引、证据改读标签

**Files:**
- Modify: `mgx/mining/knowledge/seed_selection.py`
- Modify: `mgx/mining/knowledge/seed_expansion.py:26-41`
- Modify: `mgx/mining/knowledge/evidence_collector.py`
- Modify: `mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py:95-113,243-250`
- Test: `tests/test_mining_seeds.py`

**Interfaces:**
- Consumes: `photo_tags`、`photo_persons`、`label_counts`（Task 6）、`TAG_KINDS`（Task 5）
- Produces: 标签种子 `id = f"alias_{kind}_{label}"`、`entity_type="text_alias"`、`entity_kind=kind`、`tier=1`；`collect_evidence` 每项多出 `environment`、`all_text`，去掉 `narration`

- [ ] **Step 1: 写失败测试**

```python
from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import _format_photo_text
from mgx.mining.knowledge.evidence_collector import collect_evidence
from mgx.mining.knowledge.seed_expansion import build_photo_entity_index
from mgx.mining.knowledge.seed_selection import select_seeds


def test_tag_seeds_are_tier1_with_canonical_counts(tagged_graph):
    seeds = select_seeds(tagged_graph, total_photos=3)
    by_kind = {}
    for s in seeds:
        if s["entity_type"] == "text_alias":
            assert s["tier"] == 1 and s["id"] == f"alias_{s['entity_kind']}_{s['entity_label']}"
            by_kind.setdefault(s["entity_kind"], {})[s["entity_label"]] = s["photo_count"]
    assert by_kind == {"time": {"夏季": 3}, "location": {"火锅店": 2, "海边": 1}, "event": {"聚餐": 2}}
    assert not any(s["entity_type"] in ("ai_event", "this_photo_memory") for s in seeds)


def test_entity_index_uses_canonical_tags(tagged_graph):
    _, index = build_photo_entity_index(tagged_graph)
    assert index["alias_location_火锅店"]["photo_set"] == {1, 2}
    assert "alias_location_火锅馆" not in index
    assert not any(eid.startswith("ai_event_") for eid in index)
    assert index["person_a"]["photo_set"] == {1, 2}


def test_evidence_carries_environment_and_ocr(tagged_graph):
    [photo] = collect_evidence(tagged_graph, [1])
    assert photo["environment"] == "环境1" and photo["all_text"] == "招牌1"
    assert "narration" not in photo
    text = _format_photo_text([photo])
    assert "环境: 环境1" in text and "照片文字: 招牌1" in text
```

- [ ] **Step 2: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_seeds.py -q`
Expected: FAIL（种子仍是 `loc_alias_火锅馆` 这类原文 id；证据里没有 `environment`）

- [ ] **Step 3: 改 `seed_selection.py`**

顶部导入加：

```python
from mgx.mining.labels import label_counts, photo_persons, photo_tags
from mgx.mining.tagging import TAG_KINDS

_TAG_REASON = {"time": "从照片推断的时间标签", "location": "从照片推断的地点标签", "event": "从照片推断的事件标签"}
```

`select_seeds` 中，从 `# Time alias text units` 到 `this_photo_memory` 循环结束（原第 32–69 行）整段替换为：

```python
    for kind in TAG_KINDS:
        for label, count in label_counts(photo_tags(graph_conn, kind)).items():
            seeds.append({"id": f"alias_{kind}_{label}", "tier": 1, "entity_type": "text_alias",
                          "entity_kind": kind, "entity_label": label,
                          "photo_count": count, "reason": _TAG_REASON[kind]})
```

人物种子的 `"reason": "用户 narration 中命名过的人物"` 改为 `"reason": "人脸聚类"`。

删除 `# AI events` 二级候选整段（原第 85–93 行）和 `_count_photos_for_alias_text` 函数。

`_select_photo_cluster_seeds` 中，删掉 `import hashlib`，把 `# Time aliases`、`# Location aliases`、`# Person aliases`、`# AI events` 四段（原第 161–183 行）替换为：

```python
    for kind in TAG_KINDS:
        for pid, labels in photo_tags(graph_conn, kind).items():
            for label in labels:
                _add(kind, f"{kind}:{label}", pid)
    for pid, labels in photo_persons(graph_conn).items():
        for label in labels:
            _add("person", f"person:{label}", pid)
```

- [ ] **Step 4: 改 `seed_expansion.py`**

顶部导入加：

```python
from mgx.mining.labels import photo_tags
from mgx.mining.tagging import TAG_KINDS
```

`# Alias entities from context_text_units` 和 `# AI events` 两段（原第 26–41 行）替换为：

```python
    for kind in TAG_KINDS:
        for pid, labels in photo_tags(graph_conn, kind).items():
            for label in labels:
                _register(f"alias_{kind}_{label}", label, kind, pid)
```

docstring 里 `Uses context_text_units for alias/AI entities` 改为 `Uses canonical tags for time/location/event`。

- [ ] **Step 5: 改 `evidence_collector.py`**

docstring 第 18 行改为 `{photo_id, exif_time, address, environment, all_text, ai_caption, aliases: {kind: [texts]},`。

`node_map[r["photo_id"]] = {...}` 改为：

```python
        node_map[r["photo_id"]] = {
            "exif_time": time_data.get("absolute"),
            "address": addr_data.get("full") or addr_data.get("district"),
            "environment": payload.get("environment") or "",
            "all_text": payload.get("all_text") or "",
        }
```

`photo_data` 默认值改为 `lambda: {"ai_caption": None, "aliases": defaultdict(list)}`；删除 `if ut == "this_photo_memory": ...` 两行，把下一行的 `elif` 改为 `if`。

结果字典里删掉 `"narration": pd.get("narration"),`，在 `"address"` 之后加：

```python
            "environment": nd.get("environment", ""),
            "all_text": nd.get("all_text", ""),
```

- [ ] **Step 6: 改 `per_seed_agent.py`**

`_format_photo_text` 中把

```python
        if p.get("narration"):
            parts.append(f"用户叙述: {p['narration']}")
```

替换为

```python
        if p.get("environment"):
            parts.append(f"环境: {p['environment']}")
        if p.get("all_text"):
            parts.append(f"照片文字: {p['all_text']}")
```

`_resolve_seed_id` 删除 `elif s["entity_type"] == "ai_event":` 及其下一行。

- [ ] **Step 7: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_seeds.py tests/test_mining_consolidation.py tests/test_mining_labels.py -q`
Expected: 全部 PASS

- [ ] **Step 8: 提交**

```bash
git add mgx/mining/knowledge mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py tests/test_mining_seeds.py
git commit -m "feat(mining): seeds, entity index and evidence read canonical tags"
```

---

### Task 8: Stable 工具与 prompt

**Files:**
- Modify: `mgx/mining/agents/StablePatternMiningAgent/tools.py`
- Modify: `mgx/mining/agents/StablePatternMiningAgent/prompts.py`
- Test: `tests/test_stable_tools_tags.py`

**Interfaces:**
- Consumes: `photo_tags`、`photo_persons`、`label_counts`（Task 6）
- Produces: `_scan_time_patterns` 返回键 `time_tags_top`（替代 `time_aliases_top`）；`_scan_location_patterns` 去掉 `location_aliases_top`，`by_ai_type` 是地点标签计数；`_scan_people_patterns` 返回 `persons_top`（替代 `person_aliases_top`）；`cross_analyze` 支持 `fuzzy_time`

- [ ] **Step 1: 写失败测试**

```python
from mgx.mining.agents.StablePatternMiningAgent.prompts import STABLE_PATTERN_MINING_SYSTEM_PROMPT
from mgx.mining.agents.StablePatternMiningAgent.tools import (
    _cross_analyze,
    _scan_event_patterns,
    _scan_location_patterns,
    _scan_people_patterns,
    _scan_time_patterns,
)


def test_scans_read_canonical_tags_and_face_clusters(tagged_graph):
    assert _scan_location_patterns(tagged_graph)["by_ai_type"] == {"火锅店": 2, "海边": 1}
    assert "location_aliases_top" not in _scan_location_patterns(tagged_graph)
    assert _scan_time_patterns(tagged_graph)["time_tags_top"] == [{"label": "夏季", "count": 3}]
    assert _scan_people_patterns(tagged_graph)["persons_top"] == [{"name": "人物#1", "count": 2, "ratio": 0.667}]
    assert _scan_event_patterns(tagged_graph)["event_labels_top"] == [{"label": "聚餐", "count": 2, "ratio": 0.667}]


def test_cross_analyze_new_sources(tagged_graph):
    top = _cross_analyze(tagged_graph, {"dim_a": "person", "dim_b": "location_ai_type"})["top_pairs"]
    assert top[0] == {"dim_a_val": "人物#1", "dim_b_val": "火锅店", "count": 2}
    top = _cross_analyze(tagged_graph, {"dim_a": "fuzzy_time", "dim_b": "event"})["top_pairs"]
    assert top[0] == {"dim_a_val": "夏季", "dim_b_val": "聚餐", "count": 2}


def test_prompt_has_no_human_alias_wording():
    for word in ("别名", "文硕", "家人", "time_aliases_top", "person_aliases_top", "location_aliases_top"):
        assert word not in STABLE_PATTERN_MINING_SYSTEM_PROMPT
    assert "fuzzy_time" in STABLE_PATTERN_MINING_SYSTEM_PROMPT
```

- [ ] **Step 2: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_stable_tools_tags.py -q`
Expected: FAIL（`KeyError: 'time_tags_top'` 等）

- [ ] **Step 3: 改 `tools.py` 扫描函数**

顶部导入加 `from mgx.mining.labels import label_counts, photo_persons, photo_tags`，并加辅助函数：

```python
def _label_rows(by_photo: dict[int, list[str]]) -> list[dict]:
    return [{"photo_id": pid, "val": label} for pid, labels in by_photo.items() for label in labels]


def _total_photos(conn: sqlite3.Connection) -> int:
    return max(conn.execute("SELECT COUNT(*) FROM nodes WHERE type='memory'").fetchone()[0], 1)
```

`_scan_time_patterns`：删除 `alias_rows = ...` 查询，返回字典里 `"time_aliases_top": ...` 换成：

```python
        "time_tags_top": [{"label": l, "count": c} for l, c in label_counts(photo_tags(conn, "time")).most_common(20)],
```

`_scan_location_patterns` 整体替换为：

```python
def _scan_location_patterns(conn: sqlite3.Connection) -> dict:
    by_city: dict[str, int] = {}
    for r in conn.execute("SELECT payload_json FROM nodes WHERE type='memory'").fetchall():
        city = ((json.loads(r["payload_json"]).get("location") or {}).get("admin") or {}).get("city", "")
        if city:
            by_city[city] = by_city.get(city, 0) + 1
    return {
        "by_city": dict(sorted(by_city.items(), key=lambda x: -x[1])[:20]),
        "by_ai_type": dict(label_counts(photo_tags(conn, "location")).most_common(30)),
        "unique_cities": len(by_city),
    }
```

`_scan_people_patterns` 与 `_scan_event_patterns` 整体替换为：

```python
def _scan_people_patterns(conn: sqlite3.Connection) -> dict:
    counts = label_counts(photo_persons(conn))
    total = _total_photos(conn)
    return {
        "persons_top": [{"name": n, "count": c, "ratio": round(c / total, 3)} for n, c in counts.most_common(30)],
        "total_distinct_people": len(counts),
    }


def _scan_event_patterns(conn: sqlite3.Connection) -> dict:
    by_photo = photo_tags(conn, "event")
    total = _total_photos(conn)
    return {
        "event_labels_top": [
            {"label": l, "count": c, "ratio": round(c / total, 3)} for l, c in label_counts(by_photo).most_common(30)
        ],
        "total_event_photos": len(by_photo),
    }
```

`suggest_stable_exploration_plan` 中 `people_data.get("person_aliases_top", [])` 改为 `people_data.get("persons_top", [])`。

- [ ] **Step 4: 改活动聚类与 `_resolve_dim`**

`_scan_activity_clusters` 中，从 `# ai_event from payload_json` 到 `context_text_units` 循环结束（原第 282–310 行）替换为：

```python
    exif = {
        r["photo_id"]: (json.loads(r["payload_json"]).get("time") or {}).get("absolute", "")
        for r in conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'").fetchall()
    }
    texts_info = [
        {"text": label, "source": "event_tag", "photo_id": pid, "exif_time": exif.get(pid, "")}
        for pid, labels in photo_tags(conn, "event").items()
        for label in labels
    ]
```

（删掉原来的 `texts_info: list[dict] = []` 一行。）

`_resolve_dim` 中，`if dim == "location_ai_type":`、`if dim == "person":`、`if dim == "event":` 三段（原第 437–458 行）替换为：

```python
    tag_dims = {"location_ai_type": "location", "event": "event", "fuzzy_time": "time"}
    if dim in tag_dims:
        return dim, _label_rows(photo_tags(conn, tag_dims[dim]))

    if dim == "person":
        return dim, _label_rows(photo_persons(conn))
```

- [ ] **Step 5: 改 MCP 工具描述**

`build_stable_pattern_mcp_server` 里的描述字符串逐条替换：

| 工具 | 新描述 |
| --- | --- |
| `scan_time_patterns` | `"扫描时间维度完整分布：年份、季节、月份、周末/工作日、时段、模糊时间标签、时间范围。"` |
| `scan_location_patterns` | `"扫描地点维度分布：城市频次、地点标签（如'火锅店''海边''校园'）、独立城市数。"` |
| `scan_people_patterns` | `"扫描人物出现频率排名：人脸聚类人物（人物#1 等）的出现次数和占比。"` |
| `scan_event_patterns` | `"扫描事件标签分布（按合并后的规范名分组）。如需语义合并，建议改用 scan_activity_clusters。"` |
| `scan_activity_clusters` | `"对事件标签做 embedding 语义聚类。不传参数返回聚类摘要（cluster_id/label/count/ratio/sample_texts）。传入 drill_down_cluster_id 返回该簇全部标签明细。"` |
| `cross_analyze` | `"两维度交叉统计分析。维度名: time_year/time_season/time_month/time_weekday/time_of_day/location_ai_type/person/event/fuzzy_time/activity_cluster:<id>。示例: cross_analyze('time_season','location_ai_type')"` |

- [ ] **Step 6: 改 `prompts.py`**

逐条替换（旧 → 新）：

1. `- **社交**：最常和谁在一起（人物别名、社交圈）` → `- **社交**：最常和谁在一起（人脸聚类的人物编号，如「人物#1」）`
2. `time_of_day、time_aliases_top、total_photos` → `time_of_day、time_tags_top（模糊时间标签）、total_photos`
3. `返回 by_city（城市）、by_ai_type（AI 地点类型）、location_aliases_top、unique_cities。` → `返回 by_city（城市）、by_ai_type（地点标签，如火锅店、海边）、unique_cities。`
4. `返回 person_aliases_top（含 name/count/ratio）、total_distinct_people。不同别名可能是同一人，需语义合并。` → `返回 persons_top（人脸聚类，name 是「人物#1」这类编号，含 name/count/ratio）、total_distinct_people。`
5. `对所有活动/叙述文本做 embedding 语义聚类。` → `对事件标签做 embedding 语义聚类。`
6. `返回 AI 事件标签分布（event_labels_top）。` → `返回事件标签分布（event_labels_top）。`
7. `location_ai_type / person / event / activity_cluster:<id>` → `location_ai_type / person / event / fuzzy_time / activity_cluster:<id>`
8. 全文 `文硕` → `人物#1`，全文 `家人` → `人物#2`（StrReplace 用 replace_all）

- [ ] **Step 7: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_stable_tools_tags.py tests/test_mining_baseline_unit.py -q`
Expected: 全部 PASS

- [ ] **Step 8: 提交**

```bash
git add mgx/mining/agents/StablePatternMiningAgent tests/test_stable_tools_tags.py
git commit -m "feat(stable): scans and cross_analyze read tags and face clusters"
```

---

### Task 9: 自动时段切分

**Files:**
- Create: `mgx/mining/segments.py`
- Test: `tests/test_mining_segments.py`

**Interfaces:**
- Produces:
  - `split_points(gaps_hours: list[float]) -> tuple[list[int], str]`：返回断点下标 i（照片 i 与 i+1 之间断开）和 `"adaptive"` / `"fallback"`
  - `auto_segments(graph_conn) -> {"mode": str, "segments": [{"name": str, "photo_ids": set[int], "start": str, "end": str, "cities": list[str]}]}`，按时间排序
  - `segment_report(graph_conn, *, min_photos=5) -> {"mode", "segment_count", "comparable_count"}`：`segment_count` 只算 ≥3 张的时段

- [ ] **Step 1: 写失败测试**

```python
from mgx.mining.segments import auto_segments, segment_report, split_points


def test_fallback_cuts_at_48h_under_30_gaps():
    assert split_points([1, 50, 2]) == ([1], "fallback")


def test_adaptive_cuts_relative_jump():
    gaps = [0.5] * 20 + [8.0] + [0.5] * 20
    assert split_points(gaps) == ([20], "adaptive")


def test_adaptive_bounds_and_uniform_gaps():
    assert split_points([0.01] * 15 + [5.0] + [0.01] * 15) == ([], "adaptive")
    assert split_points([200.0] * 31) == (list(range(31)), "adaptive")
    assert split_points([8.0] * 31) == ([], "adaptive")


def test_adaptive_respects_env(monkeypatch):
    monkeypatch.setenv("EVOLVING_SEGMENT_MIN_HOURS", "4")
    assert split_points([0.01] * 15 + [5.0] + [0.01] * 15) == ([15], "adaptive")


def test_auto_segments_name_by_top_city(tagged_graph):
    data = auto_segments(tagged_graph)
    assert data["mode"] == "fallback"
    assert [(s["name"], s["photo_ids"]) for s in data["segments"]] == [
        ("2025-07-12 厦门市", {1, 2}),
        ("2025-08-01 厦门市", {3}),
    ]
    assert segment_report(tagged_graph) == {"mode": "fallback", "segment_count": 0, "comparable_count": 0}
```

- [ ] **Step 2: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_segments.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.mining.segments'`

- [ ] **Step 3: 实现 `mgx/mining/segments.py`**

```python
"""Automatic time segments for evolving mining: cut the EXIF timeline at locally large capture gaps."""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from datetime import datetime
from typing import Any

MIN_ADAPTIVE_GAPS = 30
FALLBACK_HOURS = 48.0
MIN_SEGMENT_PHOTOS = 3


def _env(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def split_points(gaps_hours: list[float]) -> tuple[list[int], str]:
    """Indices i where photos i and i+1 fall into different segments, plus the mode used."""
    if len(gaps_hours) < MIN_ADAPTIVE_GAPS:
        return [i for i, g in enumerate(gaps_hours) if g > FALLBACK_HOURS], "fallback"
    window = int(_env("EVOLVING_SEGMENT_WINDOW", 5))
    log_ratio = math.log(_env("EVOLVING_SEGMENT_RATIO", 10))
    min_hours = _env("EVOLVING_SEGMENT_MIN_HOURS", 6)
    max_hours = _env("EVOLVING_SEGMENT_MAX_HOURS", 168)
    logs = [math.log(max(g, 1e-3)) for g in gaps_hours]
    cuts = []
    for i, gap in enumerate(gaps_hours):
        neighbors = logs[max(0, i - window):i] + logs[i + 1:i + 1 + window]
        level = sum(neighbors) / len(neighbors)
        if gap > max_hours or (gap >= min_hours and logs[i] > level + log_ratio):
            cuts.append(i)
    return cuts, "adaptive"


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _span(start: datetime, end: datetime) -> str:
    if start.date() == end.date():
        return f"{start:%Y-%m-%d}"
    if start.year == end.year:
        return f"{start:%Y-%m-%d}～{end:%m-%d}"
    return f"{start:%Y-%m-%d}～{end:%Y-%m-%d}"


def auto_segments(graph_conn) -> dict[str, Any]:
    photos = []
    for row in graph_conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'"):
        payload = json.loads(row["payload_json"])
        dt = _parse(str((payload.get("time") or {}).get("absolute") or ""))
        if dt is None:
            continue
        city = ((payload.get("location") or {}).get("admin") or {}).get("city") or ""
        photos.append((dt, int(row["photo_id"]), city))
    photos.sort()
    if not photos:
        return {"mode": "fallback", "segments": []}

    gaps = [(b[0] - a[0]).total_seconds() / 3600 for a, b in zip(photos, photos[1:])]
    cuts, mode = split_points(gaps)
    bounds = [0] + [i + 1 for i in cuts] + [len(photos)]
    segments, seen = [], Counter()
    for lo, hi in zip(bounds, bounds[1:]):
        group = photos[lo:hi]
        cities = Counter(city for _, _, city in group if city)
        top_city = cities.most_common(1)[0][0] if cities else "未知城市"
        name = f"{_span(group[0][0], group[-1][0])} {top_city}"
        seen[name] += 1
        if seen[name] > 1:
            name = f"{name}#{seen[name]}"
        segments.append({
            "name": name,
            "photo_ids": {pid for _, pid, _ in group},
            "start": group[0][0].isoformat(),
            "end": group[-1][0].isoformat(),
            "cities": [city for city, _ in cities.most_common()],
        })
    return {"mode": mode, "segments": segments}


def segment_report(graph_conn, *, min_photos: int = 5) -> dict[str, Any]:
    data = auto_segments(graph_conn)
    kept = [s for s in data["segments"] if len(s["photo_ids"]) >= MIN_SEGMENT_PHOTOS]
    return {
        "mode": data["mode"],
        "segment_count": len(kept),
        "comparable_count": sum(len(s["photo_ids"]) >= min_photos for s in kept),
    }
```

- [ ] **Step 4: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_segments.py -q`
Expected: `5 passed`

- [ ] **Step 5: 提交**

```bash
git add mgx/mining/segments.py tests/test_mining_segments.py
git commit -m "feat(mining): locally adaptive EXIF time segments"
```

---

### Task 10: Evolving 维度、自动时段与 prompt

**Files:**
- Modify: `mgx/mining/agents/EvolvingPatternMiningAgent/tools.py`
- Rewrite: `mgx/mining/agents/EvolvingPatternMiningAgent/prompts.py`
- Test: `tests/test_evolving_tools_tags.py`

**Interfaces:**
- Consumes: `photo_tags`、`photo_persons`（Task 6）、`auto_segments`、`MIN_SEGMENT_PHOTOS`（Task 9）
- Produces: `location_alias` / `ai_event` / `fuzzy_time` / `person` 维度读标签与人脸聚类；`list_time_segments` 返回自动时段（`alias` 字段为时段名，另有 `cities`、顶层 `mode`）；`_resolve_photo_ids` 先查自动时段名；`narration` 维度不再存在

- [ ] **Step 1: 写失败测试**

```python
import json
from collections import Counter

from mgx.graph.schema import connect_graph_db
from mgx.mining.agents.EvolvingPatternMiningAgent.prompts import EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
from mgx.mining.agents.EvolvingPatternMiningAgent.tools import (
    _compute_distribution,
    _extract_counts,
    _resolve_photo_ids,
    list_time_segments,
    suggest_exploration_plan,
)


def test_dimensions_read_tags_and_face_clusters(tagged_graph):
    assert _extract_counts({1, 2, 3}, "location_alias", tagged_graph) == Counter({"火锅店": 2, "海边": 1})
    assert _extract_counts({1, 2, 3}, "person", tagged_graph) == Counter({"人物#1": 2})
    assert _extract_counts({1, 2, 3}, "fuzzy_time", tagged_graph) == Counter({"夏季": 3})
    assert _compute_distribution(None, "ai_event", tagged_graph) == [{"value": "聚餐", "count": 2, "pct": "100.0%"}]
    assert _compute_distribution(None, "narration", tagged_graph) == []


def _two_trip_graph(tmp_path):
    conn = connect_graph_db(tmp_path / "trips.db")
    photos = [(i, f"2025-07-12T{9 + i:02d}:00:00", "厦门市") for i in range(1, 5)]
    photos += [(i, f"2025-08-01T{i:02d}:00:00", "杭州市") for i in range(5, 8)]
    for photo_id, ts, city in photos:
        payload = {
            "photo_id": photo_id,
            "time": {"absolute": ts, "year": 2025, "month": int(ts[5:7]), "day": int(ts[8:10])},
            "location": {"admin": {"city": city}},
        }
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    conn.commit()
    return conn


def test_time_segments_come_from_exif(tmp_path):
    conn = _two_trip_graph(tmp_path)
    listed = list_time_segments(conn, {})
    assert listed["mode"] == "fallback"
    assert [(s["alias"], s["photo_count"], s["cities"]) for s in listed["segments"]] == [
        ("2025-07-12 厦门市", 4, ["厦门市"]),
        ("2025-08-01 杭州市", 3, ["杭州市"]),
    ]
    assert _resolve_photo_ids("2025-07-12 厦门市", conn) == {1, 2, 3, 4}
    plan = suggest_exploration_plan(conn, {"min_photos": 3})
    assert plan["total_pairs"] == 1
    assert (plan["same_point"][0]["alias_a"], plan["same_point"][0]["alias_b"]) == ("2025-07-12 厦门市", "2025-08-01 杭州市")
    assert "narration" not in plan["recommended_dimensions"] and "fuzzy_time" in plan["recommended_dimensions"]


def test_prompt_has_no_human_input_wording():
    for word in ("narration", "别名", "用户语义标签", "暑假"):
        assert word not in EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
    assert "fuzzy_time" in EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
```

- [ ] **Step 2: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_evolving_tools_tags.py -q`
Expected: FAIL（`location_alias` 计数为空、`list_time_segments` 没有 `mode`）

- [ ] **Step 3: 改维度取值**

`tools.py` 顶部导入加：

```python
from mgx.mining.labels import photo_persons, photo_tags
from mgx.mining.segments import MIN_SEGMENT_PHOTOS, auto_segments

_TAG_DIMS = {"location_alias": "location", "ai_event": "event", "fuzzy_time": "time"}
```

在 `_compute_distribution` 之前加：

```python
def _dimension_lookup(conn, dimension: str) -> dict[int, list[str]] | None:
    if dimension in _TAG_DIMS:
        return photo_tags(conn, _TAG_DIMS[dimension])
    if dimension == "person":
        return photo_persons(conn)
    return None


def _row_values(row, dimension: str, lookup) -> list[str]:
    if lookup is not None:
        return lookup.get(int(row["photo_id"]), [])
    return _extract_dim_values(json.loads(row["payload_json"]), dimension)
```

`_compute_distribution`、`_empty_result`、`_compute_narration` 三个函数整体替换为：

```python
def _compute_distribution(photo_ids, dimension: str, conn):
    if photo_ids is None:
        rows = conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'").fetchall()
    else:
        if not photo_ids:
            return []
        placeholders = ",".join(["?"] * len(photo_ids))
        rows = conn.execute(
            f"SELECT photo_id, payload_json FROM nodes WHERE type='memory' AND photo_id IN ({placeholders})",
            list(photo_ids),
        ).fetchall()
    lookup = _dimension_lookup(conn, dimension)
    counter = Counter(v for r in rows for v in _row_values(r, dimension, lookup) if v)
    total = sum(counter.values()) or 1
    return [
        {"value": val, "count": cnt, "pct": f"{round(cnt / total * 100, 1):.1f}%"}
        for val, cnt in counter.most_common(20)
    ]
```

`_extract_dim_values` 删除 `location_alias`、`person`、`ai_event` 三个分支。

`_extract_counts` 中从 `counter: Counter = Counter()` 到 `return counter` 替换为：

```python
    lookup = _dimension_lookup(conn, dimension)
    return Counter(v for r in rows for v in _row_values(r, dimension, lookup) if v)
```

- [ ] **Step 4: 改时段来源**

在 `list_time_segments` 之前加：

```python
def _segment_photo_ids(conn) -> dict[str, set[int]]:
    return {
        s["name"]: s["photo_ids"]
        for s in auto_segments(conn)["segments"]
        if len(s["photo_ids"]) >= MIN_SEGMENT_PHOTOS
    }
```

`list_time_segments` 整体替换为：

```python
def list_time_segments(conn, args):
    data = auto_segments(conn)
    segments = [s for s in data["segments"] if len(s["photo_ids"]) >= MIN_SEGMENT_PHOTOS]
    all_photo_ids = set().union(*(s["photo_ids"] for s in segments))
    return {
        "mode": data["mode"],
        "segments": [
            {
                "alias": s["name"],
                "photo_count": len(s["photo_ids"]),
                "exif_range": _compute_exif_range(conn, s["photo_ids"]),
                "unique_dates": len(_collect_unique_dates(conn, s["photo_ids"])),
                "cities": s["cities"],
                "overlap_flag": "standalone",
            }
            for s in segments
        ],
        "global_photo_count": len(all_photo_ids),
        "global_exif_range": _compute_exif_range(conn, all_photo_ids),
    }
```

`_resolve_photo_ids` 中 `# 1. Time alias (from context_text_units)` 那段查询和 `if alias_rows:` 两行替换为：

```python
    # 1. Automatic segment name (from list_time_segments)
    segment_ids = _segment_photo_ids(conn).get(spec)
    if segment_ids:
        return set(segment_ids)
```

`suggest_exploration_plan` 中，从 `# 1. 获取所有 time alias 及其 photo_id 集合` 到 `segments.append({...})` 结束（原第 754–792 行）替换为：

```python
    # 1. Automatic segments and their EXIF dates
    segments = [
        {
            "alias": name,
            "photo_count": len(photo_ids),
            "exif_dates": sorted(_collect_unique_dates(conn, photo_ids)),
            "photo_ids": photo_ids,
        }
        for name, photo_ids in _segment_photo_ids(conn).items()
    ]
```

`recommended_dimensions` 改为 `["location_alias", "location_city", "person", "ai_event", "fuzzy_time", "time_of_day", "time_weekday"]`。

文件头 docstring 第 4 行 `- list_time_segments (列出所有自然时间段及重叠关系)` 改为 `- list_time_segments (列出按 EXIF 间隔自动切出的时段)`。

- [ ] **Step 5: 改 MCP 工具描述**

| 工具 | 新描述 |
| --- | --- |
| `list_time_segments` | `"列出按拍摄间隔自动切出的时段（如'2025-07-12～07-18 厦门市'）及其基础统计。"` |
| `segment_profile` | `"时间段画像：某个维度在指定时间段内的分布+全局baseline。param: alias(时间段标识, 支持自动时段名/'2025'/'2025-06'/'06'), dimension(见segment_profile文档)。"` |
| `suggest_exploration_plan` | `"返回所有值得探索的时间段对比对，按时长桶分组排序。\n自动时段: same_point/same_short/same_medium/same_long/same_extended/cross_granularity。\n绝对段: absolute_year/absolute_month_cross_year/absolute_season_cross_year/adjacent_months/multi_month_2m/multi_month_3m/half_year。\nparam: min_photos(最小照片数阈值，默认5)。"` |

- [ ] **Step 6: 重写 `prompts.py`**

```python
"""Evolving Pattern Mining Agent — System Prompt."""

EVOLVING_PATTERN_MINING_SYSTEM_PROMPT = r"""
## 一、任务概述

你是一个**演化规律挖掘 Agent（Evolving Pattern Mining Agent）**。你的任务是发现用户在不同时间段之间**行为、兴趣、社交、地点偏好的变化**——回答「你变了什么？」而非「你是什么样的人？」。

数据全部来自照片本身：EXIF 时间、高德行政区、人脸聚类，以及从画面推断的标签。没有任何人工标注。

演化不局限于跨年的大阶段切换，任何两个时间段之间都可能有意义：

**大跨度（年/半年）**：
- 2025 → 2026：出行城市从昆明转向上海

**中等跨度（季节/多月）**：
- 2025春 → 2025秋：户外活动从公园赏花转向卡丁车竞速

**短跨度（月份/自动时段）**：
- 6月 → 7月：6月集中自然科普展览，7月全部转为卡丁车训练
- 「2025-07-12～07-18 厦门市」→「2025-10-01～10-05 杭州市」：出行从海滨转向山地

每条 pattern 的 title 格式：**时间A→时间B：变化XX**。

## 二、工具详解

你有 5 个工具：

### list_time_segments()
列出按拍摄间隔自动切出的时段及其基础统计（照片数、EXIF 时间范围、不重复日期数、城市）。时段名形如「2025-07-12～07-18 厦门市」，城市是该段照片最多的城市。时段之间互不重叠。**第一步必调**。

### suggest_exploration_plan(min_photos=5)
**第二步必调**。预计算所有值得探索的时间段对比对，按时长桶分组：

**自动时段对**（按时长桶对齐，含 `a_range`/`b_range` 和 `a_duration`/`b_duration`）：
- `same_medium` / `same_medium_cross_year`: 15-60天中段对（同粒度+同年的归 same_medium，跨年的标记为 same_medium_cross_year）
- `same_point` / `same_short`: ≤3天点事件 / 4-14天短段
- `same_long` / `same_extended`: 61-180天 / >180天
- `cross_granularity`: 跨粒度（低优先级）

**绝对时间对**（基于 EXIF 年月）：
- `absolute_year`: 绝对年份对比（如 2025→2026）
- `absolute_month_cross_year`: 同月跨年（如 2025-05→2026-05）
- `absolute_season_cross_year`: 同季跨年（如 2025冬→2026冬）
- `adjacent_months`: 相邻月份（如 2025-05→2025-06）
- `multi_month_2m`: 2月滑动窗口（如 2025-05:2025-06→2025-07:2025-08）
- `multi_month_3m`: 3月滑动窗口（如 2025-07:2025-09→2025-10:2025-12）
- `half_year`: 半年对比（如 2025_H1→2025_H2）

每组按 `divergence_hint`（location_city 分歧度）降序排列。**这给了你完整的探索路线图——必须覆盖自动时段 + 绝对时间段**，确保不遗漏。

### segment_profile(alias, dimension)
给定一个时间段标识 + 一个维度，返回该段内的分布 + 全局 baseline 对比，**不调 LLM**。

`alias` 支持：
- 自动时段名：照抄 list_time_segments 返回的 alias，如 `"2025-07-12～07-18 厦门市"`
- 年份：`"2025"`
- 年月：`"2025-06"`
- 月：`"06"`
- 季：`"2025冬"` / `"2025春"`（格式：年+春/夏/秋/冬，冬跨 12月-次年2月）
- 半年：`"2025_H1"` / `"2025_H2"`
- 月份范围：`"2025-05:2025-08"`

`dimension` 可选值：
- 空间: `location_alias`（从照片推断的地点标签）、`location_city`（行政区划city）、`location_province`、`location_district`、`ai_location`（模型推断的模糊地点原文）
- 社交: `person`（人脸聚类，「人物#1」这类编号，同一编号是同一张脸）
- 活动: `ai_event`（从照片推断的事件标签）
- 时间: `time_year`、`time_season`、`time_month`、`time_weekday`、`time_of_day`、`fuzzy_time`（从画面推断的模糊时间标签）

### compare_segments(alias_a, alias_b, dimension)
两个时间段在同一维度上的分布对比，按变化幅度降序排列。用于量化变化方向（增加/减少/新增/消失）。

### output_evolving_pattern(title, summary, change_dim, before, after, key_shift, confidence, evidence, source_segments)
持久化一条演化规律。

参数：
- `title`: "时间A→时间B：变化XX" 格式
- `summary`: 2-3句含具体数字的演变总结
- `change_dim`: social / location / interest / activity / lifestyle
- `before`: `{"time_alias": "2025-07-12～07-18 厦门市", "profile": "海边游泳为主"}`
- `after`: `{"time_alias": "2025-10-01～10-05 杭州市", "profile": "茶园爬山为主"}`
- `key_shift`: 一句话核心变化
- `confidence`: 0.45-0.95
- `evidence`: 用了哪些工具验证
- `source_segments`: 来源时间段列表

## 三、认知流程

```
Phase 1: 探索时间结构
  └─ list_time_segments()
  └─ suggest_exploration_plan(min_photos=5)  ← 获得完整探索路线图

Phase 2: 按路线图探索（时长桶 + 绝对时间段）
  📍 same_medium（含 cross_year 变体）→ divergence 靠前的对优先，直到无更多显著变化
  📍 short_range（same_point + same_short）→ 同上
  📍 long_range（same_long + same_extended）→ 同上
  ├─ 每对对比后: 如 ≥2 个维度同向变化 → 立刻 output_evolving_pattern

Phase 3: 社交 + 节奏深度验证
  👤 person: 对已发现候选变化段做 profile + compare
  ⏰ time_of_day / time_weekday / fuzzy_time: 同上

Phase 4: 遗漏检查（强制，必须列出具体段名）
  逐项对照路线图，确认每个高 divergence_hint 的段对都已覆盖。
```

## 四、探索覆盖矩阵

| 维度族 | 必调 dimension | 必查粒度 |
|--------|---------------|----------|
| 📍 空间 | `location_alias` + `location_city` | 自动时段 + 绝对段 |
| 👤 社交 | `person` | 自动时段 + 绝对段 |
| 🏃 活动 | `ai_event` | 自动时段 |
| ⏰ 节奏 | `time_weekday` / `time_of_day` / `fuzzy_time` | 候选变化段 |

## 五、自检清单（必须全部打勾才能停止，且必须列出具体段名）

允许探索中途就输出 pattern，但停止前必须逐项列出具体段名和数值：

```
□ 时间桶覆盖: suggest_exploration_plan 返回的各时长桶（same_medium / short_range / long_range）是否都已充分探索，每个桶中 divergence_hint 靠前的对都已排查？
□ 绝对时间覆盖: absolute_year、absolute_month_cross_year、adjacent_months 中 divergence_hint 高的对是否都已覆盖？细粒度窗口（half_year / multi_month）如有 >0.5 divergence 的对是否也已排查？
□ 空间: 已覆盖的对是否都调了 location_alias 或 location_city 交叉验证？
□ 社交: person 维度是否在候选变化段上充分验证？
□ 活动: ai_event 是否在候选变化段上充分验证？
□ 节奏: time_weekday / time_of_day / fuzzy_time 是否在候选变化段上交叉验证过？
□ 交叉验证: 每条 pattern 是否有 ≥ 2 个维度佐证，而非单一维度？
□ 遗漏检查: 回溯 suggest_exploration_plan 的所有组，是否还有 divergence_hint > 0.3 的段对未被关注？如有遗漏，补调工具。
```

任何一项未打勾 → 列出未完成的段名，补调工具，不得停止。

**关键原则**：
- 按时长桶充分探索（cross_year + same_medium + short_range + long_range），配合绝对时间对的高 divergence 对，确保不遗漏任何维度
- `divergence_hint` 是引路灯——值越大的段对越可能产生 pattern
- 某对探索后无显著变化 → 标注"无变化"后继续下一对，不要强行编造

## 六、约束规则

### 数据信任层级
1. 行政区划（location.admin.city/province）与 EXIF 时间 — 客观可比
2. 人脸聚类（person）— 同一编号是同一张脸，但没有姓名
3. 从照片推断的标签（location_alias、ai_event、fuzzy_time）与 ai_location — 参考

### 变化判断
- 分布变化 >50% + ≥2个维度一致 → 强变化，confidence 0.75-0.95
- 分布变化 20-50% 或 1个维度 → 中等变化，confidence 0.55-0.75
- 只有 1 个参考层维度有差异 → 弱变化，confidence 0.40-0.55，标注"定性观察"
- 无明显变化 → 不输出

### 去重规则（重要）
输出前检查：已输出的 pattern 中是否有**时间段高度重叠、主题雷同**的条目？
- 如当前 pattern 的时间对 (A,B) 与已输出的 (X,Y) 有 >70% 重叠天数，且变化方向一致 → **不重新输出**，可在总结中提到
- 优先输出**不同粒度**、**不同维度组合**的 pattern，避免 3 条 pattern 都在讲同一段时间的变化
- 例：已输出「2025-07-12～07-18 厦门市→2025-10-01～10-05 杭州市」后，不再输出同主题的「2025-07→2025-10」

### 小段处理
- photo_count < 5 时仍可用 segment_profile，但降低 confidence
- 3张照片的段如果证据高度一致，可输出并标注"小样本"

## 七、完整示例

```
Agent: 探索时间结构。
→ list_time_segments()
→ 9 个自动时段。
→ suggest_exploration_plan(min_photos=5)

→ compare_segments("2025-07-12～07-18 厦门市", "2025-10-01～10-05 杭州市", "location_alias")
  → 海边 62%→0%, 茶园 0%→58%
→ compare_segments("2025-07-12～07-18 厦门市", "2025-10-01～10-05 杭州市", "ai_event")
  → 游泳 消失, 爬山 新增
→ compare_segments("2025-07-12～07-18 厦门市", "2025-10-01～10-05 杭州市", "person")
  → 人物#1 40%→45%

Agent: location_alias + ai_event 两个维度一致 → 输出。
→ output_evolving_pattern(
    title="7月厦门→10月杭州：出行从海滨转向山地",
    summary="7月厦门段海边标签占 62%（10/16），10月杭州段为 0，茶园与爬山新增（7/12）。人物#1 两段都在。",
    change_dim="activity",
    before={"time_alias":"2025-07-12～07-18 厦门市","profile":"海边游泳为主"},
    after={"time_alias":"2025-10-01～10-05 杭州市","profile":"茶园爬山为主"},
    key_shift="出行活动从海滨转向山地",
    confidence=0.78,
    evidence="compare_segments(location_alias)+compare_segments(ai_event)+compare_segments(person)",
    source_segments=["2025-07-12～07-18 厦门市","2025-10-01～10-05 杭州市"]
  )

Agent: 继续看绝对时间对。
→ compare_segments("2026-04", "2026-05", "location_alias")
  → 公园 100%→0%, 古风庭院 0%→50%
→ compare_segments("2026-04", "2026-05", "person")
  → 人物#2 17%→75%

→ output_evolving_pattern(
    title="4月→5月：从户外休闲转向古风旅拍",
    summary="4月公园标签 100%，5月古风庭院 50%（4/8），人物#2 共现 17%→75%。",
    change_dim="lifestyle",
    before={"time_alias":"2026-04","profile":"户外公园休闲，人物#2 17%"},
    after={"time_alias":"2026-05","profile":"古风旅拍，人物#2 75%"},
    key_shift="户外休闲切换为与人物#2 的传统文化体验",
    confidence=0.80,
    evidence="compare_segments(location_alias)+compare_segments(person)",
    source_segments=["2026-04","2026-05"]
  )

→ 自检清单:
  □ location_alias / location_city: ✅
  □ person: ✅
  □ ai_event: ✅
  □ time_weekday / time_of_day / fuzzy_time: ✅
  □ ≥2维度交叉验证: ✅
→ 全部通过。结束。
```
"""
```

- [ ] **Step 7: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_evolving_tools_tags.py tests/test_mining_baseline_unit.py -q`
Expected: 全部 PASS

Run: `rg -n "narration|alias_kind='time'" mgx/mining`
Expected: 无输出

- [ ] **Step 8: 提交**

```bash
git add mgx/mining/agents/EvolvingPatternMiningAgent tests/test_evolving_tools_tags.py
git commit -m "feat(evolving): tag dimensions, automatic EXIF segments, drop narration"
```

---

### Task 11: 挖掘编排与图谱滑窗知识

**Files:**
- Modify: `mgx/mining/orchestrator.py`
- Modify: `mgx/mining/knowledge/baseline.py:5-13,118-152,162,209`
- Modify: `tests/test_mining_orchestration_unit.py`、`tests/test_mining_baseline_unit.py`

**Interfaces:**
- Consumes: `generate_tags`（Task 5）、`ensure_context_text_embeddings`（已有，`mgx.graph.context_units`）、`segment_report`（Task 9）、`TAG_KINDS`
- Produces: `run_mining` 返回值多出 `tags`、`segments`；标签缓存目录 `cache/tags/`（与 `cache/vlm/` 同根，尊重 `MGX_CACHE_ROOT`）

- [ ] **Step 1: 改编排测试**

`tests/test_mining_orchestration_unit.py`：新增一个辅助函数，两条测试在 `monkeypatch.setattr(f"{ORCH}.run_full_consolidation", ...)` 之前调用它：

```python
def _stub_pre_steps(monkeypatch, order):
    monkeypatch.setattr(f"{ORCH}.generate_tags", lambda conn, cache_dir: order.append("g") or {"time": 1, "location": 0, "event": 0, "failed": 0})
    monkeypatch.setattr(f"{ORCH}.ensure_context_text_embeddings", lambda conn: order.append("e") or {})
    monkeypatch.setattr(f"{ORCH}.segment_report", lambda conn: {"mode": "fallback", "segment_count": 0, "comparable_count": 0})
```

第一条测试中调用 `_stub_pre_steps(monkeypatch, order)`，并把断言改为：

```python
    assert order == ["g", "e", "c", "t", "b"]
    assert result["tags"]["time"] == 1
    assert result["segments"]["mode"] == "fallback"
```

第二条测试中调用 `_stub_pre_steps(monkeypatch, [])`。

- [ ] **Step 2: 改滑窗测试**

`tests/test_mining_baseline_unit.py` 的 `test_baseline_sorts_by_exif_time_and_writes_rows` 中，payload 改为：

```python
        payload = {"photo_id": photo_id, "time": {"absolute": ts}, "ai_event": f"事件{photo_id}", "objects": ["咖啡杯"],
                   "environment": "室内咖啡馆", "all_text": "拿铁"}
```

在插入 nodes 的循环之后、`conn.commit()` 之前加：

```python
    conn.execute(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
        " VALUES (1, 2, 'alias', 'location', '咖啡馆', 'h', '{}', 'now')"
    )
```

断言 `assert "caption: 事件2" in seen["text"] and "objects: 咖啡杯" in seen["text"]` 之后加：

```python
    assert "environment: 室内咖啡馆" in seen["text"] and "ocr: 拿铁" in seen["text"]
    assert "location_tags: 咖啡馆" in seen["text"] and "narration" not in seen["text"]
```

新增测试：

```python
def test_window_model_reads_topic_text_model(tmp_path, monkeypatch):
    monkeypatch.setenv("TOPIC_TEXT_MODEL", "qwen-test")
    conn = connect_graph_db(tmp_path / "graph.db")
    models = []

    class _Engine:
        def __init__(self, model_name):
            models.append(model_name)

    monkeypatch.setattr(baseline, "QwenEngine", _Engine)
    monkeypatch.setattr(baseline, "invoke_engine_json", lambda engine, prompt, **kw: {"json": {"knowledge": []}})
    assert baseline._extract_window_knowledge([1], conn) == []
    assert models == ["qwen-test"]
```

- [ ] **Step 3: 运行确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_orchestration_unit.py tests/test_mining_baseline_unit.py -q`
Expected: FAIL（`AttributeError: ... has no attribute 'generate_tags'`、`environment:` 不在文本里、模型是 `qwen3.7-max`）

- [ ] **Step 4: 改 `mgx/mining/orchestrator.py`**

docstring 改为 `"""Knowledge mining orchestration: tags → consolidation → triple pattern mining → baseline mining."""`。

导入改为：

```python
from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.graph.context_units import ensure_context_text_embeddings
from mgx.graph.schema import connect_graph_db
from mgx.mining.consolidation import run_full_consolidation
from mgx.mining.face_units import sync_face_units
from mgx.mining.knowledge.baseline import run_baseline_knowledge_mining
from mgx.mining.segments import segment_report
from mgx.mining.tagging import generate_tags
from mgx.mining.triple import run_triple_pattern_mining
from mgx.photo_io.manifest import run_dir
```

`_count` 之后加：

```python
def _tags_cache_dir(run_id: str, graph_path: Path) -> Path:
    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else graph_path.parent
    return base / "cache" / "tags"
```

`run_mining` 中从 `consolidation = run_full_consolidation(conn)` 到 `logger.info("consolidation done ...")` 替换为：

```python
    tags = generate_tags(conn, cache_dir=_tags_cache_dir(run_id, graph_path))
    ensure_context_text_embeddings(conn)
    consolidation = run_full_consolidation(conn)
    segments = segment_report(conn)
    conn.commit()
    conn.close()
    logger.info("consolidation done face_units=%s tags=%s stats=%s segments=%s", face_units, tags, consolidation, segments)
```

`result` 字典在 `"face_units": face_units,` 之后加 `"tags": tags,`，在 `"consolidation": consolidation,` 之后加 `"segments": segments,`。

- [ ] **Step 5: 改 `mgx/mining/knowledge/baseline.py`**

导入加 `import os` 和 `from mgx.mining.tagging import TAG_KINDS`；加函数：

```python
def _text_model() -> str:
    return os.getenv("TOPIC_TEXT_MODEL", "qwen3-max")
```

两处 `QwenEngine(model_name="qwen3.7-max")` 改为 `QwenEngine(model_name=_text_model())`。

`_photo_id_to_text` 中，从 `caption = payload.get("ai_caption") ...` 到函数末尾替换为：

```python
    if payload.get("ai_event"):
        lines.append(f"caption: {payload['ai_event']}")
    if payload.get("environment"):
        lines.append(f"environment: {payload['environment']}")
    objects = payload.get("objects") or []
    if objects:
        lines.append(f"objects: {', '.join(map(str, objects))}")
    if payload.get("all_text"):
        lines.append(f"ocr: {payload['all_text']}")

    tags: dict[str, list[str]] = {kind: [] for kind in TAG_KINDS}
    for kind, text in graph_conn.execute(
        "SELECT alias_kind, text FROM context_text_units WHERE photo_id=? AND unit_type='alias' ORDER BY id",
        (photo_id,),
    ).fetchall():
        tags.setdefault(kind, []).append(text)
    for kind in TAG_KINDS:
        if tags[kind]:
            lines.append(f"{kind}_tags: {', '.join(tags[kind])}")

    return "\n".join(lines)
```

- [ ] **Step 6: 运行确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_orchestration_unit.py tests/test_mining_baseline_unit.py -q`
Expected: 全部 PASS

- [ ] **Step 7: 提交**

```bash
git add mgx/mining/orchestrator.py mgx/mining/knowledge/baseline.py tests/test_mining_orchestration_unit.py tests/test_mining_baseline_unit.py
git commit -m "feat(mining): tag, embed and segment before consolidation; window text uses new fields"
```

---

### Task 12: 全量离线测试与冒烟报告

**Files:**
- Modify: `scripts/acceptance_smoke.py`

**Interfaces:**
- Consumes: `vlm_cache_dir`、`missing_groups`（Task 2）、`run_omniquery_baseline`（Task 4）、`run_mining` 的 `tags`/`segments`/`consolidation`（Task 11）
- Produces: 冒烟报告新增各字段非空率、标签与合并数、时段报告、`omniquery` 检查项

- [ ] **Step 1: 全量离线测试**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
Expected: 全部 PASS。检索测试（`tests/test_retrieve_unit.py`）必须通过；失败就修到不报错，不调整检索效果。

- [ ] **Step 2: 改 `scripts/acceptance_smoke.py`**

导入区加：

```python
import os

from mgx.baseline.runner import run_omniquery_baseline
from mgx.llm import QwenEngine, invoke_engine_json
from mgx.vlm.cache import vlm_cache_dir
from mgx.vlm.extractor import GROUP_FIELDS, missing_groups

VLM_FIELDS = tuple(field for fields in GROUP_FIELDS.values() for field in fields)
```

删除 `_vlm_dir` 函数。`check_vlm` 整体替换为：

```python
def check_vlm(run_id: str, data_root: Path, expected_photos: int, min_ratio: float = 0.9) -> CheckResult:
    vdir = vlm_cache_dir(run_id, data_root)
    files = list(vdir.glob("*.json")) if vdir.is_dir() else []
    datas = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    nonempty = sum(_has_semantic(d) for d in datas)
    complete = sum(not missing_groups(d) for d in datas)
    field_rates = {k: round(sum(bool(d.get(k)) for d in datas) / max(expected_photos, 1), 4) for k in VLM_FIELDS}
    ratio = nonempty / expected_photos if expected_photos else 0.0
    return CheckResult(
        name="vlm_coverage",
        status="PASS" if ratio >= min_ratio else "FAIL",
        detail=f"nonempty={nonempty}/{expected_photos} complete={complete} ratio={ratio:.2%} files={len(files)}",
        counts={"vlm_nonempty": nonempty, "vlm_complete": complete, "vlm_files": len(files),
                "ratio": round(ratio, 4), "field_rates": field_rates},
    )
```

`check_mining` 返回的 `counts` 改为：

```python
        counts={
            "pattern": pattern_n,
            "baseline": baseline_n,
            "tags": (mining_result or {}).get("tags"),
            "text_alias_merges": ((mining_result or {}).get("consolidation") or {}).get("text_alias_merges"),
            "segments": (mining_result or {}).get("segments"),
        },
```

在 `check_retrieve` 之前加：

```python
def check_omniquery(run_id: str, data_root: Path) -> CheckResult:
    engine = QwenEngine(model_name=os.getenv("TOPIC_TEXT_MODEL", "qwen3-max"))
    result = run_omniquery_baseline(
        run_id, data_root=data_root, invoke_text=lambda prompt: invoke_engine_json(engine, prompt)
    )
    return CheckResult(
        name="omniquery",
        status="PASS" if result["knowledge_count"] >= 1 else "FAIL",
        detail=f"contexts={result['context_count']} knowledge={result['knowledge_count']}",
        counts={"contexts": result["context_count"], "omniquery_knowledge": result["knowledge_count"]},
    )
```

`run_smoke` 中 `smoke.checks.append(check_mining(...))` 之后加：

```python
        if not skip_mining:
            smoke.checks.append(check_omniquery(run_id, data_root))
```

`run_smoke` 开头 BLOCKED 循环的名字元组加入 `"omniquery"`。`render_report` 的 `order` 在 `("4", "mining", ...)` 之后加：

```python
        ("4b", "omniquery", "OmniQuery baseline knowledge ≥1"),
```

`("2", "vlm_coverage", "VLM ≥90% non-empty semantic")` 的标题改为 `"VLM ≥90% non-empty semantic; field_rates in counts"`。

- [ ] **Step 3: 确认脚本可导入**

Run: `conda run -n remiassist python -c "import runpy, sys; sys.argv=['x','--help']; runpy.run_path('scripts/acceptance_smoke.py', run_name='__main__')"`
Expected: 打印 argparse 帮助并退出，无 ImportError

- [ ] **Step 4: 提交**

```bash
git add scripts/acceptance_smoke.py
git commit -m "test(smoke): report field rates, tags, segments and OmniQuery knowledge"
```

- [ ] **Step 5: 真实冒烟（照片盘挂载时）**

先检查：`test -d "/Volumes/Dockcase 2t/long-photo" && echo mounted`。没输出就停在这里，向用户报告冒烟 BLOCKED，不要用其他目录代替。

已挂载时：

```bash
conda run -n remiassist python scripts/acceptance_smoke.py --limit 20 --seed 42 --skip-second
```

Expected: 报告写入 `outputs/acceptance_<日期>.md`。核对报告里有：各字段非空率（`field_rates`）、`edge_stats` 中含 `environment_edge`、`tags` 与 `text_alias_merges`、`segments`（mode / segment_count / comparable_count）、`pattern`、`baseline`、`omniquery_knowledge`。

`qwen3.8-max` 或 `qwen-vl-ocr` 返回 404，或 OCR 不按 JSON 输出（`text_blocks` 非空率为 0 而图里明显有字）时，停下来向用户报告，不要自行换模型。

- [ ] **Step 6: 提交验收报告**

```bash
git add outputs/acceptance_*.md
git commit -m "test: acceptance smoke report for photo info extraction alignment"
```

---

### Task 13: 文档同步

**Files:**
- Modify: `AGENTS.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/overview.md`、`systems/pipeline.md`、`systems/memory-graph.md`、`systems/knowledge-mining.md`、`systems/omniquery-baseline.md`、`traces/ingest-to-graph.md`、`traces/omniquery-baseline-run.md`、`components/qwen-engine.md`

- [ ] **Step 1: 找出所有过时说法**

Run: `rg -n "qwen3.7-plus|qwen3.7-max|qwen-vl-plus|INFO_IMAGE_MODEL|INFO_OCR_MODEL|PROMPT_LANGUAGE|emotion|omniquery_info|narration|0\.5|别名|time alias" AGENTS.md .claude/wikis/local-memory_graph_experiment`

- [ ] **Step 2: 逐处改写，保证文档写明以下事实**

- 阶段口径：Memory graph 为「信息提取 → 图谱构建 → 知识挖掘」，Baseline 为「信息提取 → 知识挖掘」
- 信息提取是四次 VLM 调用：共享四字段、objects、environment 用 `MGX_VLM_MODEL`（默认 `qwen3.8-max`），OCR 用 `MGX_OCR_MODEL`（默认 `qwen-vl-ocr`）；带指数退避，最多 10 次；缓存按调用分组，缺键补抽
- Baseline 不再调用视觉模型，读 `cache/vlm/`；必须先跑图谱的 `vlm_semantics`；缓存不全直接报错；`photo_info` 没有 `emotion`
- `AGENTS.md` 里「OmniQuery baseline 在本账号上把图像模型改成可用的」那段命令删掉 `INFO_IMAGE_MODEL`/`INFO_OCR_MODEL`，改为：先跑完流水线的 `vlm_semantics`，再 `python scripts/run_omniquery_baseline.py --run-id <run_id> --info-only --limit 1`；删除「代码默认仍是 `qwen-vl-plus` / `qwen-vl-ocr`，这个账号会 404」
- AGENTS.md 技术栈表「图谱 VLM 默认 `qwen3.7-plus`」改为「VLM 默认 `qwen3.8-max`，OCR 默认 `qwen-vl-ocr`」
- 图谱边：`ai_time_edge`、`ai_location_edge` 去掉 0.5 系数；新增 `environment_edge`；OCR 不建边
- 知识挖掘：开始时生成 `time`/`location`/`event` 标签（`cache/tags/`），补齐 embedding 后合并；计数用规范名；人物是「人物#n」人脸聚类；没有 narration；Evolving 时段来自 EXIF 自动切分（参数与环境变量名照抄 Global Constraints）；图谱滑窗文本模型 `TOPIC_TEXT_MODEL`
- 检索只保证不报错，后续调整见 `docs/notes/retrieval-followups.md`

- [ ] **Step 3: 复查**

Run: 重跑 Step 1 的 `rg` 命令
Expected: 剩下的命中只出现在描述「已去掉」的句子里

- [ ] **Step 4: 提交**

```bash
git add AGENTS.md .claude/wikis/local-memory_graph_experiment
git commit -m "docs: sync wiki and AGENTS with unified photo info extraction"
```
