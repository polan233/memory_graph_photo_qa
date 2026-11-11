# 参与者实验 session 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 单盲双栏问答打分实验：研究者控制台、参与者页、回放页，事件日志 jsonl 为唯一数据源，导出 CSV 与 zip。

**Architecture:** 新包 `mgx/study/`（纯函数 + 文件存储），Flask blueprint `mgx/api/study.py`，静态页面 `web/study/`。`ask()` 只做小改：外部指定 slots、交出 prompt 与模型原始输出。

**Tech Stack:** Python 3.12、Flask、pytest、原生 JS（无构建），复用 `web/vendor` 的 marked 与 DOMPurify、`web/markdown.js`。

Spec：`docs/superpowers/specs/2026-11-11-study-session-design.md`（每个任务开始前读与本任务相关的节）。

## Global Constraints

- Python 命令用 conda 环境：`conda run -n remiassist ...`；测试：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/<file> -q`
- 禁止 `from memory_agent.*`、`from src.*`、`from visualize.*`
- 代码简洁，不写冗余 try/except。整个问答只有 `mgx/ask/service.py` 每栏入口一处异常捕获；study 只在 `questions` 路由捕获整次 `ask()` 的异常以写 `ask_failed`
- 只改任务相关文件。提交时 `git add` 具体文件，不要 `git add -A` / `git add .`（工作区有无关的未提交改动）
- 注释只写代码表达不了的约束
- 单盲：参与者接口响应的 JSON 文本不得出现 `graph`、`baseline`、`omniquery`、`knowledge_type`、`method`
- 日志路径 `<DATA_ROOT>/study_sessions/<session_id>.jsonl`；`session_id` = `<participant_id>-<YYYYmmdd-HHMMSS>`（本地时间）；`participant_id` 匹配 `^[A-Za-z0-9_-]{1,32}$`
- 事件行字段：`seq`（从 1 递增）、`ts`（UTC ISO 毫秒，`datetime.now(timezone.utc).isoformat(timespec="milliseconds")`）、`type`，其余为内容；只追加，`flush` + `os.fsync`
- 参与者接口的 slot 用 `A`/`B`（A=left、B=right），preference 用 `A`/`B`/`tie`；存盘一律 `left`/`right`/`tie`
- UPA、UPC 取 1–5 整数；skip reason 取 `typo`、`unrelated`、`system_error`、`other`
- 页面文案中文

---

## File Structure

| 文件 | 职责 |
| --- | --- |
| `mgx/ask/plan.py` | 新增 `make_plan_call` |
| `mgx/ask/answer.py` | 回答返回 `prompt`、`raw_reply`、`model` |
| `mgx/ask/service.py` | `retrieval_params()`；`ask(slots=...)`；结果带 `plan_call` |
| `mgx/study/rubric.py` | 刻度常量 `RUBRIC` |
| `mgx/study/assign.py` | `assign_slots(seed, k)` |
| `mgx/study/outcome.py` | `rule_outcome(graph, baseline)` |
| `mgx/study/store.py` | 路径、建 session、环境快照、锁、追加/读取事件、`fold` |
| `mgx/study/view.py` | `build_display`、`participant_view`、A/B 与 left/right 转换、打分校验 |
| `mgx/study/export.py` | `rating_rows`、`ratings_csv`、`export_zip` |
| `mgx/api/study.py` | blueprint：参与者、研究者接口与页面路由 |
| `web/study/*` | 三个页面 |
| `tests/test_study_*.py` | 单测 |

---

### Task 1: `ask()` 支持外部 slots 并交出 prompt 与原始输出

**Files:**
- Modify: `mgx/ask/plan.py`（`make_plan`，约 77–82 行）
- Modify: `mgx/ask/answer.py`（`answer_question`，约 72–78 行）
- Modify: `mgx/ask/service.py`（`_retrieve`、`ask`）
- Test: `tests/test_ask_service.py`、`tests/test_ask_plan.py`、`tests/test_ask_answer.py`（追加）

**Interfaces:**
- Produces:
  - `mgx.ask.plan.make_plan_call(question: str, *, invoke=None) -> tuple[dict, dict]`，第二项 `{"model": ask_plan_model(), "prompt": str, "raw": Any}`；`make_plan` 返回 `make_plan_call(...)[0]`
  - `answer_question(...)` 返回 `{"answer", "cited_photo_ids", "cited_knowledge_ids", "prompt", "raw_reply", "model"}`，`raw_reply` 为未 strip 的模型返回，`model` 为 `ask_answer_model()`
  - `mgx.ask.service.retrieval_params() -> {"photo_limit": int, "knowledge_limit": int, "expand_limit": int, "knowledge_min_score": float}`（读取同名 env：`MGX_ASK_PHOTO_LIMIT`=8、`MGX_ASK_KNOWLEDGE_LIMIT`=8、`MGX_ASK_EXPAND_LIMIT`=4、`MGX_ASK_KNOWLEDGE_MIN_SCORE`=0.55）
  - `ask(run_id, question, *, data_root=None, plan_invoke=None, generate=None, slots: dict[str, str] | None = None)`；结果顶层多 `plan_call`；`slots` 为空时用 `mgx.ask.log.assign_slots(query_id)`；panels 顺序为 `slots` 的插入顺序（left、right）
  - `ask_log.jsonl` 行格式不变（`log_record` 已显式挑字段，不要往里加 prompt/raw_reply/model/plan_call）

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_ask_service.py`，用文件里已有的 `run` fixture 与 `_ask`、`_log_lines`）

```python
def test_ask_accepts_slots_and_exposes_calls(run):
    result = _ask(run, slots={"left": "baseline", "right": "graph"})
    assert [p["method"] for p in result["panels"]] == ["baseline", "graph"]
    assert result["plan_call"]["prompt"].endswith("问题：我在上海喝过咖啡吗\n")
    assert result["plan_call"]["raw"] == PLAN
    assert result["plan_call"]["model"]
    for panel in result["panels"]:
        assert "照片：" in panel["prompt"]
        assert panel["raw_reply"] == "在上海喝过咖啡 [P1][K1]"
        assert panel["model"]
    line = json.loads(_log_lines(run)[-1])
    assert line["slots"] == {"left": "baseline", "right": "graph"}
    assert "plan_call" not in line
    for panel in line["panels"].values():
        assert not {"prompt", "raw_reply", "model"} & panel.keys()


def test_retrieval_params_reads_env(monkeypatch):
    from mgx.ask.service import retrieval_params

    monkeypatch.setenv("MGX_ASK_EXPAND_LIMIT", "2")
    params = retrieval_params()
    assert params["expand_limit"] == 2
    assert set(params) == {"photo_limit", "knowledge_limit", "expand_limit", "knowledge_min_score"}
```

先看 `PLAN_PROMPT` 的结尾确认 `endswith` 的字符串（模板以 `问题：{question}\n` 结尾）。

- [ ] **Step 2: 运行确认失败**

`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_service.py -q` → 新测试 FAIL（`unexpected keyword argument 'slots'` / `ImportError`）

- [ ] **Step 3: 实现**

`plan.py`：

```python
def make_plan_call(question: str, *, invoke: Optional[Callable[[str], Any]] = None) -> tuple[dict[str, Any], dict[str, Any]]:
    prompt = PLAN_PROMPT.replace("{today}", date.today().isoformat()).replace("{question}", question.strip())
    model = ask_plan_model()
    call = invoke or (lambda p: invoke_json_with_backoff(QwenEngine(model_name=model, enable_thinking=False), p))
    raw = call(prompt)
    return parse_plan(raw, question), {"model": model, "prompt": prompt, "raw": raw}


def make_plan(question: str, *, invoke: Optional[Callable[[str], Any]] = None) -> dict[str, Any]:
    return make_plan_call(question, invoke=invoke)[0]
```

`answer.py` 的 `answer_question`：先 `prompt = build_prompt(...)`，`reply = (generate or default_generate)(prompt, [])`，返回里加 `"prompt": prompt, "raw_reply": reply, "model": ask_answer_model()`。

`service.py`：新增 `retrieval_params()`，`_retrieve` 用它取参数；`ask()` 改为 `plan, plan_call = make_plan_call(question, invoke=plan_invoke)`，`slots = slots or assign_slots(query_id)`，`result` 加 `"plan_call": plan_call`。

- [ ] **Step 4: 跑 ask 相关全部测试**

`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_service.py tests/test_ask_plan.py tests/test_ask_answer.py tests/test_ask_api.py -q` → 全 PASS。若已有测试对 `answer_question` 返回值做了 `==` 整体比较，改成比较相关键。

- [ ] **Step 5: 提交**

```bash
git add mgx/ask/plan.py mgx/ask/answer.py mgx/ask/service.py tests/test_ask_service.py tests/test_ask_plan.py tests/test_ask_answer.py
git commit -m "feat(ask): accept slots and expose plan and answer calls"
```

---

### Task 2: 刻度、左右分配、胜负规则

**Files:**
- Create: `mgx/study/__init__.py`（空）、`mgx/study/rubric.py`、`mgx/study/assign.py`、`mgx/study/outcome.py`
- Test: `tests/test_study_rules.py`

**Interfaces:**
- Produces:
  - `RUBRIC: dict`，结构：
    ```python
    {
      "upa": {"title": "准确度（UPA）", "levels": {1: "...", ..., 5: "..."}, "note": "..."},
      "upc": {"title": "完整性（UPC）", "levels": {...}, "note": "..."},
      "preference": {"title": "整体而言，哪个回答更好？", "options": {"A": "A 更好", "tie": "差不多", "B": "B 更好"}},
      "intro": "...",
    }
    ```
    `levels` 的键用字符串 `"1"`..`"5"`（直接 JSON 化不变形）。文本逐字取 spec 第 2 节表格与附注。`intro` 写：「接下来请你用自己的话问一些关于你照片里的经历的问题。每个问题会得到两份回答（A 和 B），它们来自两个不同的系统，左右位置每题随机。请根据你自己的记忆，分别给两份回答打准确度和完整性分，再选出整体更好的一份。回答下方的照片是系统找到的依据，可以点开查看。」
  - `assign_slots(seed: int, k: int) -> dict[str, str]`，返回 `{"left": m, "right": other}`，算法见 spec 第 3 节
  - `rule_outcome(graph: dict, baseline: dict) -> str`，入参 `{"upa": int, "upc": int}`，返回 `graph`/`baseline`/`tie`/`both_bad`

- [ ] **Step 1: 写失败测试** `tests/test_study_rules.py`

```python
import json

from mgx.study.assign import assign_slots
from mgx.study.outcome import rule_outcome
from mgx.study.rubric import RUBRIC


def test_assign_is_stable_and_pairs_flip():
    for seed in (1, 42, 99999):
        for pair in range(5):
            a, b = assign_slots(seed, 2 * pair), assign_slots(seed, 2 * pair + 1)
            assert a == assign_slots(seed, 2 * pair)
            assert set(a.values()) == {"graph", "baseline"}
            assert a["left"] == b["right"] and a["right"] == b["left"]


def test_assign_is_balanced_across_seeds():
    share = sum(assign_slots(seed, 0)["left"] == "graph" for seed in range(1000)) / 1000
    assert 0.45 <= share <= 0.55


def test_rule_outcome_branches():
    s = lambda upa, upc: {"upa": upa, "upc": upc}
    assert rule_outcome(s(2, 5), s(1, 5)) == "both_bad"
    assert rule_outcome(s(2, 1), s(3, 1)) == "baseline"
    assert rule_outcome(s(4, 1), s(3, 5)) == "graph"
    assert rule_outcome(s(4, 3), s(4, 5)) == "baseline"
    assert rule_outcome(s(5, 5), s(5, 5)) == "tie"


def test_rubric_shape():
    assert list(RUBRIC["upa"]["levels"]) == ["1", "2", "3", "4", "5"]
    assert list(RUBRIC["upc"]["levels"]) == ["1", "2", "3", "4", "5"]
    assert set(RUBRIC["preference"]["options"]) == {"A", "tie", "B"}
    assert json.loads(json.dumps(RUBRIC, ensure_ascii=False)) == RUBRIC
```

- [ ] **Step 2: 运行确认失败**（ModuleNotFoundError）
- [ ] **Step 3: 实现三个模块**

```python
# mgx/study/assign.py
"""Per-question left/right assignment, balanced in pairs and reproducible from the session seed."""

import random

_OTHER = {"graph": "baseline", "baseline": "graph"}


def assign_slots(seed: int, k: int) -> dict[str, str]:
    rng = random.Random(f"{seed}:{k // 2}")
    first = "graph" if rng.random() < 0.5 else "baseline"
    left = first if k % 2 == 0 else _OTHER[first]
    return {"left": left, "right": _OTHER[left]}
```

```python
# mgx/study/outcome.py
"""OmniQuery-paper winner rule over UPA, then UPC."""


def rule_outcome(graph: dict, baseline: dict) -> str:
    if graph["upa"] <= 2 and baseline["upa"] <= 2:
        return "both_bad"
    for key in ("upa", "upc"):
        if graph[key] != baseline[key]:
            return "graph" if graph[key] > baseline[key] else "baseline"
    return "tie"
```

`rubric.py` 按上面结构写常量。

- [ ] **Step 4: 运行确认通过**：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_rules.py -q`
- [ ] **Step 5: 提交**

```bash
git add mgx/study/__init__.py mgx/study/rubric.py mgx/study/assign.py mgx/study/outcome.py tests/test_study_rules.py
git commit -m "feat(study): rubric, balanced slot assignment and winner rule"
```

---

### Task 3: 事件存储与状态重建

**Files:**
- Create: `mgx/study/store.py`
- Modify: `.gitignore`（加一行 `data/study_sessions/`）
- Test: `tests/test_study_store.py`

**Interfaces:**
- Consumes: `RUBRIC`（Task 2）；`mgx.ask.plan.ask_plan_model`、`mgx.ask.answer.ask_answer_model`、`mgx.graph.common.TEXT_EMBED_MODEL`、`mgx.vlm.extractor.vlm_model`/`ocr_model`、`mgx.ask.service.retrieval_params`（Task 1）、`mgx.photo_io.manifest.run_dir`/`load_manifest`
- Produces:
  - `PROCESS_STARTED_AT: str`（模块导入时的 UTC ISO 毫秒）
  - `now_iso() -> str`
  - `sessions_dir(data_root: Path) -> Path`（`data_root / "study_sessions"`）
  - `session_path(session_id: str, data_root: Path) -> Path`；`session_id` 不匹配 `^[A-Za-z0-9_-]{1,32}-\d{8}-\d{6}$` 时抛 `FileNotFoundError`
  - `run_ready(run_id: str, data_root: Path) -> bool`（`run_manifest.json`、`graph.db`、`baseline.db` 都在）
  - `environment_snapshot(run_id: str, data_root: Path) -> dict`（spec 第 5 节 `environment`；git 用 `subprocess.run(["git", ...], cwd=仓库根, capture_output=True, text=True)`，仓库根 = `Path(__file__).resolve().parents[2]`；mtime 用 ISO 字符串，库缺失为 null；knowledge 计数用 `SELECT knowledge_type, COUNT(*) FROM akb_knowledge GROUP BY knowledge_type`）
  - `create_session(run_id: str, participant_id: str, note: str, *, data_root: Path, now: datetime | None = None) -> str`：`participant_id` 非法或 run 未就绪抛 `ValueError`；文件已存在抛 `FileExistsError`；写首行 `session_created`（含 `seed = secrets.randbelow(2**31)`、`rubric`、`environment`）
  - `session_lock(session_id: str) -> threading.RLock`（进程内每 session 一把，模块级 dict + 一把全局锁保护）
  - `append_event(session_id: str, type_: str, payload: dict, *, data_root: Path) -> dict`：持锁读当前最大 seq（读文件最后一行）+1，写行，flush+fsync，返回写入的事件
  - `read_events(session_id: str, *, data_root: Path) -> list[dict]`：文件不存在抛 `FileNotFoundError`
  - `list_session_ids(data_root: Path) -> list[str]`（按文件名排序）
  - `fold(events: list[dict]) -> dict`：spec 第 7 节结构。`turns` 每项：`{"turn", "question", "status", "asked_at", "answer_shown": dict|None, "draft": {"left": {"upa": None, "upc": None}, "right": {...}, "preference": None, "comment": ""}, "ratings": dict|None, "skip": dict|None, "submitted_at": str|None, "rate_ms": int|None, "error": str|None}`。`created_at` 取 `session_created` 的 `ts`；`answer_count` 为 `answer_shown` 事件数；`status` 由 `session_started`/`session_ended` 推进
  - `current_turn(state: dict) -> dict | None`：最后一个 `asking` 或 `answered` 的 turn

- [ ] **Step 1: 写失败测试** `tests/test_study_store.py`

```python
import json
from datetime import datetime

import pytest

from mgx.study import store


@pytest.fixture
def root(ask_run):
    return ask_run


def test_create_session_writes_header(root):
    run_id, data_root = root
    sid = store.create_session(run_id, "P01", "pilot", data_root=data_root, now=datetime(2026, 11, 11, 9, 30, 0))
    assert sid == "P01-20261111-093000"
    events = store.read_events(sid, data_root=data_root)
    head = events[0]
    assert head["seq"] == 1 and head["type"] == "session_created"
    assert head["run_id"] == run_id and head["participant_id"] == "P01" and head["note"] == "pilot"
    assert isinstance(head["seed"], int)
    assert head["rubric"]["upa"]["levels"]["5"]
    env = head["environment"]
    assert set(env) == {"git_commit", "git_dirty", "models", "retrieval", "run"}
    assert set(env["models"]) == {"plan", "answer", "embedding", "vlm", "ocr"}
    assert env["run"]["photo_count"] > 0
    assert env["run"]["graph_knowledge"] and env["run"]["baseline_knowledge"]


def test_create_session_rejects_bad_input(root, tmp_path):
    run_id, data_root = root
    with pytest.raises(ValueError):
        store.create_session(run_id, "bad id!", "", data_root=data_root)
    with pytest.raises(ValueError):
        store.create_session("nope", "P02", "", data_root=data_root)
    now = datetime(2026, 11, 11, 9, 0, 0)
    store.create_session(run_id, "P03", "", data_root=data_root, now=now)
    with pytest.raises(FileExistsError):
        store.create_session(run_id, "P03", "", data_root=data_root, now=now)


def test_session_path_rejects_traversal(root):
    _, data_root = root
    with pytest.raises(FileNotFoundError):
        store.session_path("../x", data_root)


def test_append_increments_seq_and_is_jsonl(root):
    run_id, data_root = root
    sid = store.create_session(run_id, "P04", "", data_root=data_root)
    store.append_event(sid, "session_started", {}, data_root=data_root)
    e = store.append_event(sid, "question_submitted", {"turn": 1, "question": "咖啡"}, data_root=data_root)
    assert e["seq"] == 3 and e["ts"].endswith("+00:00")
    lines = store.session_path(sid, data_root).read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["seq"] for x in lines] == [1, 2, 3]


def _ev(seq, type_, **kw):
    return {"seq": seq, "ts": f"2026-11-11T01:00:{seq:02d}.000+00:00", "type": type_, **kw}


HEAD = _ev(1, "session_created", session_id="P01-20261111-090000", participant_id="P01", note="", run_id="r", seed=7)


def test_fold_full_turn_lifecycle():
    events = [
        HEAD, _ev(2, "session_started"),
        _ev(3, "question_submitted", turn=1, question="q1"),
        _ev(4, "answer_shown", turn=1, answer_index=0, slots={"left": "graph", "right": "baseline"}),
        _ev(5, "rating_changed", turn=1, field="upa", slot="left", value=3),
        _ev(6, "rating_changed", turn=1, field="upa", slot="left", value=4),
        _ev(7, "rating_changed", turn=1, field="preference", slot=None, value="tie"),
        _ev(8, "turn_submitted", turn=1, ratings={"left": {"upa": 4, "upc": 3}, "right": {"upa": 2, "upc": 2}, "preference": "tie", "comment": ""}, rate_ms=900),
        _ev(9, "question_submitted", turn=2, question="q2"),
        _ev(10, "ask_failed", turn=2, error="boom"),
        _ev(11, "question_submitted", turn=3, question="q3"),
        _ev(12, "answer_shown", turn=3, answer_index=1, slots={"left": "baseline", "right": "graph"}),
        _ev(13, "turn_skipped", turn=3, reason="typo", note=""),
        _ev(14, "question_submitted", turn=4, question="q4"),
    ]
    state = store.fold(events)
    assert state["status"] == "started" and state["seed"] == 7 and state["answer_count"] == 2
    t1, t2, t3, t4 = state["turns"]
    assert t1["status"] == "submitted" and t1["draft"]["left"]["upa"] == 4 and t1["draft"]["preference"] == "tie"
    assert t1["rate_ms"] == 900 and t1["submitted_at"] == events[7]["ts"]
    assert t2["status"] == "failed" and t2["error"] == "boom"
    assert t3["status"] == "skipped" and t3["skip"]["reason"] == "typo"
    assert t4["status"] == "asking" and store.current_turn(state) is t4
    state = store.fold(events + [_ev(15, "session_ended", by="admin")])
    assert state["status"] == "ended"
```

- [ ] **Step 2: 运行确认失败**
- [ ] **Step 3: 实现 `store.py`** 并在 `.gitignore` 加 `data/study_sessions/`
- [ ] **Step 4: 运行确认通过**：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_store.py -q`
- [ ] **Step 5: 提交**

```bash
git add mgx/study/store.py .gitignore tests/test_study_store.py
git commit -m "feat(study): append-only session log and state fold"
```

---

### Task 4: 单盲视图与打分校验

**Files:**
- Create: `mgx/study/view.py`
- Test: `tests/test_study_view.py`

**Interfaces:**
- Consumes: `store.fold`/`current_turn`（Task 3）；`mgx.photo_io.db.connect_run_db`
- Produces:
  - `LABELS = {"A": "left", "B": "right"}`；`to_slot(label: str) -> str`（非法抛 `ValueError`）
  - `photo_meta(run_db_path: Path, photo_ids: list[int]) -> dict[int, dict]`：从 `run.db` 的 `photos` 表取 `{"time": exif_time, "location": address_full}`；库或行不存在时值为 `None`
  - `build_display(panel: dict, meta: dict[int, dict], run_id: str) -> dict`：输入 `ask()` 的一栏，输出
    `{"answer": str, "photos": [{"photo_id", "url": f"/media/{run_id}/photo/{id}", "time", "location", "cited": bool}], "knowledge_count": int, "failed": bool}`，`failed = panel["error"] is not None`，`failed` 时 `answer` 为 `""`
  - `participant_view(state: dict) -> dict`：spec 第 7 节；`panels` 为 `{"A": display["left"], "B": display["right"]}`；`draft` 转成 `{"A": {"upa","upc"}, "B": {...}, "preference": "A"|"B"|"tie"|None, "comment"}`；`current` 中不带 `answer_shown` 原文
  - `parse_rating(field: str, label: str | None, value) -> tuple[str, str | None, Any]`：返回存盘用 `(field, slot, value)`；`upa`/`upc` 需 label∈A/B、value∈1..5 的 int；`preference` value∈A/B/tie（转为 left/right/tie），slot 为 None；`comment` value 为 str（strip，最长 2000 字），slot 为 None；非法抛 `ValueError`
  - `parse_ratings(raw: dict) -> dict`：`{"A": {"upa","upc"}, "B": {...}, "preference", "comment"?}` → `{"left": {...}, "right": {...}, "preference": "left"|"right"|"tie", "comment": str}`；缺项或非法抛 `ValueError`

- [ ] **Step 1: 写失败测试** `tests/test_study_view.py`

```python
import json

import pytest

from mgx.study import view
from mgx.study.store import fold

BANNED = ("graph", "baseline", "omniquery", "knowledge_type", "method")

PANEL = {
    "method": "graph", "answer": "去过 [P1][K1]", "error": None,
    "photos": [{"photo_id": 1, "expanded": False, "time": {"absolute": "X"}, "location": {"full": "Y"}, "text": "t"},
               {"photo_id": 2, "expanded": True, "via": [{"edge": "address_edge", "from_photo_id": 1}]}],
    "knowledge": [{"id": "k1", "knowledge_type": "pattern", "title": "t", "summary": "s"}],
    "cited_photo_ids": [1], "cited_knowledge_ids": ["k1"],
}
META = {1: {"time": "2024:05:01 10:00:00", "location": "RUNDB上海"}, 2: {"time": None, "location": None}}


def test_build_display_is_blind_and_uses_run_db():
    d = view.build_display(PANEL, META, "run1")
    assert d["photos"][0] == {"photo_id": 1, "url": "/media/run1/photo/1", "time": "2024:05:01 10:00:00", "location": "RUNDB上海", "cited": True}
    assert d["photos"][1]["cited"] is False and d["knowledge_count"] == 1 and d["failed"] is False
    text = json.dumps(d, ensure_ascii=False)
    assert not any(word in text for word in BANNED)


def test_failed_panel_hides_error():
    d = view.build_display({**PANEL, "error": "baseline.db not found", "answer": ""}, META, "run1")
    assert d["failed"] is True and d["answer"] == "" and "baseline" not in json.dumps(d)


def _events():
    disp = view.build_display(PANEL, META, "run1")
    return [
        {"seq": 1, "ts": "t1", "type": "session_created", "session_id": "P01-20261111-090000", "participant_id": "P01", "note": "", "run_id": "run1", "seed": 1},
        {"seq": 2, "ts": "t2", "type": "session_started"},
        {"seq": 3, "ts": "t3", "type": "question_submitted", "turn": 1, "question": "q"},
        {"seq": 4, "ts": "t4", "type": "answer_shown", "turn": 1, "answer_index": 0,
         "slots": {"left": "baseline", "right": "graph"}, "methods": {"graph": PANEL, "baseline": PANEL},
         "display": {"left": disp, "right": disp}},
        {"seq": 5, "ts": "t5", "type": "rating_changed", "turn": 1, "field": "upa", "slot": "right", "value": 5},
        {"seq": 6, "ts": "t6", "type": "rating_changed", "turn": 1, "field": "preference", "slot": None, "value": "left"},
    ]


def test_participant_view_maps_to_labels_and_is_blind():
    v = view.participant_view(fold(_events()))
    cur = v["current"]
    assert cur["status"] == "answered" and set(cur["panels"]) == {"A", "B"}
    assert cur["draft"]["B"]["upa"] == 5 and cur["draft"]["preference"] == "A"
    assert v["completed"] == 0 and v["skipped"] == 0
    assert not any(word in json.dumps(v, ensure_ascii=False) for word in BANNED)


def test_parse_rating_and_ratings():
    assert view.parse_rating("upa", "A", 3) == ("upa", "left", 3)
    assert view.parse_rating("preference", None, "B") == ("preference", None, "right")
    assert view.parse_rating("comment", None, "  ok ") == ("comment", None, "ok")
    for bad in (("upa", "C", 3), ("upc", "A", 6), ("upa", "A", "3"), ("preference", None, "left"), ("x", None, 1)):
        with pytest.raises(ValueError):
            view.parse_rating(*bad)
    full = {"A": {"upa": 4, "upc": 3}, "B": {"upa": 2, "upc": 5}, "preference": "tie"}
    assert view.parse_ratings(full) == {"left": {"upa": 4, "upc": 3}, "right": {"upa": 2, "upc": 5}, "preference": "tie", "comment": ""}
    with pytest.raises(ValueError):
        view.parse_ratings({"A": {"upa": 4}, "B": {"upa": 2, "upc": 5}, "preference": "tie"})
```

注意 `"upa", "A", True` 这类布尔值也应被拒绝（`isinstance(value, bool)` 先排除）。

- [ ] **Step 2: 运行确认失败**
- [ ] **Step 3: 实现 `view.py`**
- [ ] **Step 4: 运行确认通过**：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_view.py -q`
- [ ] **Step 5: 提交**

```bash
git add mgx/study/view.py tests/test_study_view.py
git commit -m "feat(study): blind participant view and rating validation"
```

---

### Task 5: 导出

**Files:**
- Create: `mgx/study/export.py`
- Test: `tests/test_study_export.py`

**Interfaces:**
- Consumes: `store.fold`/`read_events`/`list_session_ids`/`sessions_dir`（Task 3）、`rule_outcome`（Task 2）
- Produces:
  - `COLUMNS: list[str]`，顺序逐字为 spec 第 9 节列
  - `rating_rows(events: list[dict]) -> list[dict]`：每个 `submitted`/`skipped` 的 turn 一行，按 turn 排序。`left_method` 来自 `answer_shown.slots["left"]`；`graph_*`/`baseline_*` 通过 slots 从 `ratings` 的 left/right 换算；`preference` 换成方法名或 `tie`；`graph_failed`/`baseline_failed` 取 `answer_shown.methods[m]["error"] is not None`；`query_id` 取 `answer_shown.query_id`；`asked_at` 为 `question_submitted` 的 ts；`submitted_at` 为 `turn_submitted` 或 `turn_skipped` 的 ts；`skip_reason` 只在 skipped 行有值；skipped 行的分数、`preference`、`rule_outcome`、`rate_ms`、`comment` 为空字符串
  - `ratings_csv(rows: list[dict]) -> bytes`：`"\ufeff"` + `csv.DictWriter(fieldnames=COLUMNS)`，UTF-8，布尔写 `true`/`false`，None 写空
  - `export_zip(data_root: Path) -> bytes`：zip 内 `sessions/<id>.jsonl`（原文件字节）与合并的 `ratings.csv`

- [ ] **Step 1: 写失败测试** `tests/test_study_export.py`

```python
import csv
import io
import zipfile

from mgx.study import export, store


def _ev(seq, type_, **kw):
    return {"seq": seq, "ts": f"T{seq}", "type": type_, **kw}


EVENTS = [
    _ev(1, "session_created", session_id="P01-20261111-090000", participant_id="P01", note="", run_id="r1", seed=1),
    _ev(2, "session_started"),
    _ev(3, "question_submitted", turn=1, question="q1"),
    _ev(4, "answer_shown", turn=1, answer_index=0, query_id="qa", slots={"left": "baseline", "right": "graph"},
        methods={"graph": {"error": None}, "baseline": {"error": "x"}}),
    _ev(5, "turn_submitted", turn=1, rate_ms=1200, ratings={"left": {"upa": 2, "upc": 4}, "right": {"upa": 4, "upc": 3}, "preference": "right", "comment": "好"}),
    _ev(6, "question_submitted", turn=2, question="q2"),
    _ev(7, "answer_shown", turn=2, answer_index=1, query_id="qb", slots={"left": "graph", "right": "baseline"},
        methods={"graph": {"error": None}, "baseline": {"error": None}}),
    _ev(8, "turn_skipped", turn=2, reason="typo", note=""),
]


def test_rating_rows_map_slots_to_methods():
    rows = export.rating_rows(EVENTS)
    assert [r["turn"] for r in rows] == [1, 2]
    r1, r2 = rows
    assert r1["left_method"] == "baseline"
    assert (r1["graph_upa"], r1["graph_upc"], r1["baseline_upa"], r1["baseline_upc"]) == (4, 3, 2, 4)
    assert r1["preference"] == "graph" and r1["rule_outcome"] == "graph"
    assert r1["baseline_failed"] is True and r1["graph_failed"] is False
    assert r1["asked_at"] == "T3" and r1["submitted_at"] == "T5" and r1["rate_ms"] == 1200 and r1["comment"] == "好"
    assert r2["status"] == "skipped" and r2["skip_reason"] == "typo" and r2["graph_upa"] == "" and r2["rule_outcome"] == ""


def test_ratings_csv_has_bom_and_columns():
    data = export.ratings_csv(export.rating_rows(EVENTS))
    assert data.startswith("\ufeff".encode("utf-8"))
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    assert next(reader) == export.COLUMNS
    assert export.COLUMNS[:4] == ["session_id", "participant_id", "run_id", "turn"]
    assert len(list(reader)) == 2


def test_export_zip_contains_logs_and_merged_csv(ask_run):
    run_id, data_root = ask_run
    sid = store.create_session(run_id, "P09", "", data_root=data_root)
    with zipfile.ZipFile(io.BytesIO(export.export_zip(data_root))) as zf:
        assert set(zf.namelist()) == {f"sessions/{sid}.jsonl", "ratings.csv"}
        assert zf.read(f"sessions/{sid}.jsonl") == store.session_path(sid, data_root).read_bytes()
```

- [ ] **Step 2: 运行确认失败**
- [ ] **Step 3: 实现 `export.py`**
- [ ] **Step 4: 运行确认通过**：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_export.py -q`
- [ ] **Step 5: 提交**

```bash
git add mgx/study/export.py tests/test_study_export.py
git commit -m "feat(study): ratings csv and zip export"
```

---

### Task 6: Flask blueprint

**Files:**
- Create: `mgx/api/study.py`
- Modify: `mgx/api/app.py`（`create_app` 里 `app.register_blueprint(study_bp)`）
- Test: `tests/test_study_api.py`

**Interfaces:**
- Consumes: Tasks 1–5 全部；`mgx.ask.service.ask`；`mgx.photo_io.manifest.load_manifest`/`run_dir`/`runs_root`
- Produces: spec 第 8 节全部路由。数据根从 `current_app.config["MGX_DATA_ROOT"]` 取。页面路由：
  - `/study/admin` → `web/study/admin.html`
  - `/study/s/<session_id>` → `web/study/participant.html`
  - `/study/replay`、`/study/replay/<session_id>` → `web/study/replay.html`
  - 静态文件由已有的 `/web/<path>` 提供（`/web/study/...`）；页面从 `location.pathname` 取 session_id
- 行为：
  - 参与者 POST 成功时返回 `participant_view`（200）；`questions` 整次 `ask()` 抛错时写 `ask_failed`（`error` 为 `f"{type(exc).__name__}: {exc}"`），返回 502 `{"error": "提问失败，请重新提问", "view": ...}`
  - `questions`：持 `session_lock` 完成「fold→检查→写 `question_submitted`」，然后**释放锁**再调用 `ask(run_id, question, data_root=..., slots=assign_slots(seed, answer_index))`（`answer_index` 在持锁时取 `state["answer_count"]`）；结束后写 `answer_shown`：`turn`、`answer_index`、`query_id`、`slots`、`plan`、`plan_ms`、`plan_call`、`methods`（以 method 为键，值为该 panel 去掉 `slot`、`method` 两键后的完整 dict）、`display`（`{"left": build_display(...), "right": ...}`，`meta` 用两栏照片 id 合并查一次 `run.db`）、`ask_ms`
  - 重启恢复：`view` 与 `questions` 先调用 `_recover(session_id)`：当前 turn 为 `asking` 且其 `asked_at < store.PROCESS_STARTED_AT` 时写 `ask_failed(error="server restarted")`
  - `rating`/`ui`/`submit`/`skip`：`turn` 必须等于当前 turn 且状态为 `answered`，否则 409；`submit` 的 `rate_ms` = 提交时刻与 `answer_shown.ts` 之差（毫秒，int）
  - `ui`：`action` 必须在 spec 列表中；`slot` 为 A/B 或 null（转 left/right）；`ref` 为字符串或 null
  - `finish`/`end`：已结束时 409
  - 状态检查：`questions` 需 `status == "started"`；`start` 在 `ended` 时 409，`started` 时直接返回视图
  - `ValueError`（校验失败）→ 400 `{"error": str}`；未知 session（`FileNotFoundError`）→ 404 `{"error": "session not found"}`。用 blueprint 的 `errorhandler` 统一映射，不要在每个路由里 try
  - `log.jsonl`：`send_file(path, mimetype="application/x-ndjson", as_attachment=True, download_name=f"{sid}.jsonl")`；`ratings.csv` 与 `export.zip` 同样 `as_attachment`，文件名 `f"{sid}-ratings.csv"`、`f"study-export-{YYYYmmdd-HHMMSS}.zip"`
  - `GET /api/study/sessions` 每项：`session_id`、`participant_id`、`run_id`、`status`、`completed`、`skipped`、`created_at`、`note`，按 `created_at` 倒序

- [ ] **Step 1: 写失败测试** `tests/test_study_api.py`

```python
import json

import pytest

from mgx.api.app import create_app
from mgx.photo_io.db import connect_run_db, upsert_photo
from mgx.photo_io.manifest import run_dir
from mgx.study import store

BANNED = ("graph", "baseline", "omniquery", "knowledge_type", "method")
PLAN = {"main_query": "在上海喝咖啡", "fields": {"location": "上海"}}


@pytest.fixture
def client(ask_run, monkeypatch):
    run_id, root = ask_run
    monkeypatch.setattr("mgx.ask.plan.QwenEngine", lambda **kw: None)
    monkeypatch.setattr("mgx.ask.plan.invoke_json_with_backoff", lambda engine, prompt: PLAN)
    monkeypatch.setattr("mgx.ask.answer.default_generate", lambda prompt, images: "上海 [P1][K1]")
    conn = connect_run_db(run_dir(run_id, data_root=root) / "run.db")
    for pid in (1, 2, 3):
        upsert_photo(conn, photo_id=pid, path=f"/x/p{pid}.jpg", jpeg_path=None, exif_time=f"2024:05:0{pid} 10:00:00",
                     address_full=f"RUNDB地址{pid}", address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()
    app = create_app(data_root=root)
    app.config["TESTING"] = True
    return app.test_client(), run_id, root


def _blind(resp):
    text = resp.get_data(as_text=True)
    assert not any(word in text for word in BANNED), text
    return resp.get_json()


def _new(c, run_id, pid="P01"):
    resp = c.post("/api/study/sessions", json={"run_id": run_id, "participant_id": pid, "note": ""})
    assert resp.status_code == 201
    return resp.get_json()["session_id"]


def test_full_participant_flow_is_blind(client):
    c, run_id, root = client
    sid = _new(c, run_id)
    base = f"/api/study/sessions/{sid}"
    assert c.post(f"{base}/questions", json={"question": "咖啡"}).status_code == 409
    _blind(c.get("/api/study/rubric"))
    _blind(c.post(f"{base}/start"))
    v = _blind(c.post(f"{base}/questions", json={"question": "我在上海喝过咖啡吗"}))
    cur = v["current"]
    assert cur["turn"] == 1 and cur["status"] == "answered"
    photo = cur["panels"]["A"]["photos"][0]
    assert photo["time"].startswith("2024:05:0") and photo["location"].startswith("RUNDB地址")
    assert c.post(f"{base}/questions", json={"question": "再问"}).status_code == 409
    _blind(c.post(f"{base}/ui", json={"turn": 1, "action": "open_photo", "slot": "A", "ref": "P1"}))
    _blind(c.post(f"{base}/rating", json={"turn": 1, "field": "upa", "slot": "A", "value": 4}))
    assert c.post(f"{base}/rating", json={"turn": 1, "field": "upa", "slot": "A", "value": 9}).status_code == 400
    assert c.post(f"{base}/submit", json={"turn": 1, "ratings": {"A": {"upa": 4}}}).status_code == 400
    ratings = {"A": {"upa": 4, "upc": 3}, "B": {"upa": 2, "upc": 2}, "preference": "A", "comment": ""}
    v = _blind(c.post(f"{base}/submit", json={"turn": 1, "ratings": ratings}))
    assert v["completed"] == 1 and v["current"] is None
    assert c.post(f"{base}/rating", json={"turn": 1, "field": "upa", "slot": "A", "value": 1}).status_code == 409
    _blind(c.post(f"{base}/questions", json={"question": "第二题"}))
    v = _blind(c.post(f"{base}/skip", json={"turn": 2, "reason": "typo", "note": ""}))
    assert v["skipped"] == 1
    _blind(c.get(f"{base}/view"))
    _blind(c.post(f"{base}/finish"))
    assert c.post(f"{base}/questions", json={"question": "x"}).status_code == 409

    events = store.read_events(sid, data_root=root)
    shown = [e for e in events if e["type"] == "answer_shown"]
    assert [e["answer_index"] for e in shown] == [0, 1]
    assert shown[0]["slots"]["left"] != shown[1]["slots"]["left"]
    assert shown[0]["methods"]["graph"]["prompt"] and shown[0]["plan_call"]["prompt"]
    assert events[-1]["type"] == "session_ended" and events[-1]["by"] == "participant"
    csv_text = c.get(f"{base}/ratings.csv").get_data().decode("utf-8-sig")
    assert len(csv_text.strip().splitlines()) == 3
    assert c.get(f"{base}/log.jsonl").get_data() == store.session_path(sid, root).read_bytes()


def test_ask_failure_logs_and_allows_retry(client, monkeypatch):
    c, run_id, root = client
    sid = _new(c, run_id, "P02")
    base = f"/api/study/sessions/{sid}"
    c.post(f"{base}/start")
    monkeypatch.setattr("mgx.api.study.ask", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    resp = c.post(f"{base}/questions", json={"question": "q"})
    assert resp.status_code == 502
    _blind(resp)
    assert store.read_events(sid, data_root=root)[-1]["type"] == "ask_failed"


def test_restart_recovery_marks_stale_asking(client, monkeypatch):
    c, run_id, root = client
    sid = _new(c, run_id, "P03")
    store.append_event(sid, "session_started", {}, data_root=root)
    store.append_event(sid, "question_submitted", {"turn": 1, "question": "q"}, data_root=root)
    monkeypatch.setattr(store, "PROCESS_STARTED_AT", "9999-01-01T00:00:00.000+00:00")
    v = c.get(f"/api/study/sessions/{sid}/view").get_json()
    assert v["current"] is None
    last = store.read_events(sid, data_root=root)[-1]
    assert last["type"] == "ask_failed" and last["error"] == "server restarted"


def test_admin_endpoints(client):
    c, run_id, root = client
    assert any(r["run_id"] == run_id and r["ready"] for r in c.get("/api/study/runs").get_json()["runs"])
    assert c.post("/api/study/sessions", json={"run_id": "nope", "participant_id": "P1", "note": ""}).status_code == 400
    assert c.post("/api/study/sessions", json={"run_id": run_id, "participant_id": "a b", "note": ""}).status_code == 400
    sid = _new(c, run_id, "P04")
    assert c.get("/api/study/sessions/nobody-20260101-000000/view").status_code == 404
    listed = c.get("/api/study/sessions").get_json()["sessions"]
    assert listed[0]["session_id"] == sid and listed[0]["status"] == "created"
    assert c.post(f"/api/study/sessions/{sid}/end").status_code == 200
    assert c.post(f"/api/study/sessions/{sid}/end").status_code == 409
    events = c.get(f"/api/study/sessions/{sid}/events").get_json()["events"]
    assert events[-1]["by"] == "admin"
    assert c.get("/api/study/export.zip").status_code == 200
    for page in ("/study/admin", f"/study/s/{sid}", f"/study/replay/{sid}", "/study/replay"):
        assert c.get(page).status_code == 200
```

`test_admin_endpoints` 的页面路由需要 HTML 文件存在：本任务先建 `web/study/admin.html`、`participant.html`、`replay.html` 三个最小骨架（`<!DOCTYPE html>` + 标题），Task 7、8 填充。

`(_ for _ in ()).throw(...)` 让 lambda 抛错；`mgx/api/study.py` 里须 `from mgx.ask.service import ask`，这样 monkeypatch `mgx.api.study.ask` 生效。

- [ ] **Step 2: 运行确认失败**
- [ ] **Step 3: 实现 blueprint、注册、三个 HTML 骨架**
- [ ] **Step 4: 运行**：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_api.py tests/test_ask_api.py -q` → PASS
- [ ] **Step 5: 提交**

```bash
git add mgx/api/study.py mgx/api/app.py web/study/admin.html web/study/participant.html web/study/replay.html tests/test_study_api.py
git commit -m "feat(study): participant and admin API"
```

---

### Task 7: 参与者页

**Files:**
- Modify: `web/study/participant.html`
- Create: `web/study/participant.js`、`web/study/study.css`

**Interfaces:**
- Consumes: Task 6 的参与者接口；`window.renderAnswer(text, {photoIds, knowledgeCount})`（`web/markdown.js`，生成 `<span class="cite" data-ref="P12">`）
- HTML 引入：`/web/style.css`、`/web/study/study.css`、`/web/vendor/marked-18.1.1.min.js`、`/web/vendor/purify-3.4.17.min.js`、`/web/markdown.js`、`/web/study/participant.js`

行为（逐条实现，spec 第 1、4、10 节）：

1. 载入：`sid = location.pathname.split("/").pop()`；`GET view` 与 `GET rubric`。`status`：`created` → 说明页；`started` → 主界面；`ended` → 只显示「本次实验已结束，谢谢参与。」
2. 说明页：`rubric.intro`，UPA、UPC 刻度表（`levels` 与 `note`），偏好说明，「开始」按钮 → `POST start` → 主界面
3. 主界面顶部：「已完成 N 题」（`completed`），右侧「结束实验」（`confirm("确定结束实验吗？结束后不能再提问。")` → `POST finish` → 感谢页「实验结束，谢谢参与！」）
4. 提问栏：输入框 + 「发送」。`current` 非空时禁用。发送后显示「正在检索并生成两份回答…（已等待 N 秒）」，每秒更新
5. `current.status == "asking"`（刷新恢复的情况）：显示等待提示，每 2 秒 `GET view` 直到状态变化
6. 两栏：标题「回答 A」「回答 B」。`failed` → 显示「回答生成失败」。否则 `renderAnswer(answer, {photoIds: photos.map(p => p.photo_id), knowledgeCount})`。被引用的照片（`cited`）缩略图网格；若有未引用的，按钮「查看全部检索照片（总数）」切换显示全部（发 `ui` `expand_photos`/`collapse_photos`）。缩略图说明 `P<id>`，`time`、`location` 有值才显示
7. 点击 `.cite[data-ref^="P"]`：发 `ui` `click_citation`，滚动并高亮对应缩略图；若该图未显示则先展开全部。`.cite[data-ref^="K"]` 在 `study.css` 里灰色、`cursor: default`，点击不发事件
8. 缩略图点击 → 全屏遮罩大图（`P<id>`、时间、地点），发 `ui` `open_photo`；点遮罩或按 Esc 关闭，发 `close_photo`
9. 打分区（两栏下方）：A、B 各一行 UPA（1–5 单选按钮，`title` 为该分说明）、UPC 同；偏好三按钮（`rubric.preference.options`）；备注 `<textarea>`（失焦发 `rating` comment）。每次选择立即 `POST rating`，用返回的视图刷新草稿；「刻度说明」`<details>` 显示全文
10. 「提交并进入下一题」在 A、B 的 UPA、UPC 与偏好都选了才可用 → `POST submit`，清空两栏，聚焦输入框
11. 「跳过此题」→ 弹出小面板：四个原因单选（问题打错了、与照片无关、系统出错、其他）+ 说明输入 + 确认 → `POST skip`
12. 任何请求失败：顶部红色横条显示错误文本（502 时显示返回的 `error`，并用返回的 `view` 刷新），不清空已填内容
13. 页面上不出现 run_id、方法名、耗时
14. 窄屏（<900px）两栏上下排

`study.css` 只用 `web/style.css` 已有的颜色变量（先读该文件确认变量名），不加新字体。

- [ ] **Step 1: 实现**
- [ ] **Step 2: 手动验证**：启动 `conda run -n remiassist python scripts/run_server.py --port 5051`（后台），用一个已有且 ready 的 run 通过 `curl -X POST localhost:5051/api/study/sessions -H 'Content-Type: application/json' -d '{"run_id":"<id>","participant_id":"T01","note":"dev"}'` 建 session，再打开 `http://127.0.0.1:5051/study/s/<sid>` 走一遍（真实调用模型）。检查控制台无报错、刷新可恢复
- [ ] **Step 3: 提交**

```bash
git add web/study/participant.html web/study/participant.js web/study/study.css
git commit -m "feat(study): participant page"
```

---

### Task 8: 控制台与回放页

**Files:**
- Modify: `web/study/admin.html`、`web/study/replay.html`
- Create: `web/study/admin.js`、`web/study/replay.js`
- Modify: `web/study/study.css`（追加）

**控制台**（`/study/admin`）：

1. 建 session 表单：run 下拉（`GET /api/study/runs`，只列 `ready`，显示 `run_id 前 8 位 · photo_count 张`），参与者编号、备注，「创建」→ `POST /api/study/sessions`，错误显示返回的 `error`
2. session 表格（`GET /api/study/sessions`）：参与者、session_id、run（前 8 位）、状态、已完成、跳过、建立时间、备注；操作：「参与者页」（新标签打开 `/study/s/<id>`）、「回放」（`/study/replay/<id>`）、「结束」（confirm 后 `POST end`）、「log.jsonl」、「ratings.csv」（直接链接下载）
3. 顶部「全部导出 zip」链接 `/api/study/export.zip`；「刷新」按钮

**回放页**（`/study/replay/<id>` 或 `/study/replay`）：

1. 数据源：路径有 id 时 `GET /api/study/sessions/<id>/events`；页面任何位置可拖入或选择 `.jsonl` 文件，浏览器端按行 `JSON.parse`，替换当前数据
2. 布局：左侧时间线列表，每项 `#seq  HH:MM:SS  type  T<turn>`；右侧详情。顶部「上一步」「下一步」，键盘 ←/→ 同效
3. 选中事件 i 时，右侧显示：
   - session 头（参与者、run_id、seed、环境快照折叠显示 JSON）
   - 事件 i 所属 turn（没有 turn 的事件显示最近的 turn）：问题、`slots`（如「左 = graph，右 = baseline」）
   - 若该 turn 的 `answer_shown` 已在 i 之前或等于 i：两栏，标题为真实方法名（`graph` → Memory graph，`baseline` → OmniQuery baseline）加「（参与者看到的 A/B）」，`renderAnswer` 渲染回答；全部照片网格（标出 cited、`expanded`、`via`、`matched_domains`）；完整知识列表（`knowledge_type`、`title`、`summary`、`score`，cited 高亮）；`<details>` 折叠：该栏 `prompt`、`raw_reply`；以及整题的 `plan`、`plan_call`
   - 截至 i 的打分：按 `rating_changed` 累积出的 A/B 的 UPA、UPC、偏好、备注；若已 `turn_submitted`/`turn_skipped` 标出最终结果
   - 事件 i 的原始 JSON（`<pre>`）
   - 事件 i 是 `ui` 且有 `ref` 时，在对应栏高亮该照片或芯片；是 `rating_changed` 时高亮对应分数
4. 照片 `src` 为 `/media/<run_id>/photo/<id>`

- [ ] **Step 1: 实现**
- [ ] **Step 2: 手动验证**：用 Task 7 产生的 session 打开回放，←/→ 走完全部事件；从控制台下载 log.jsonl 后拖入 `/study/replay`，结果一致
- [ ] **Step 3: 提交**

```bash
git add web/study/admin.html web/study/admin.js web/study/replay.html web/study/replay.js web/study/study.css
git commit -m "feat(study): admin console and replay page"
```

---

### Task 9: 文档

**Files:**
- Modify: `.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md`
- Modify: `AGENTS.md`（「下一步」第 4 条改为已完成并指向 spec；「本地开发」加一句实验入口 `/study/admin`）

- [ ] **Step 1: 更新文档**：说明实验流程、日志路径、导出、回放；去掉「打分、单盲尚未实现」
- [ ] **Step 2: 提交**（两文件在工作区可能已有无关改动，只暂存本次的 hunk；由主控代理完成）
