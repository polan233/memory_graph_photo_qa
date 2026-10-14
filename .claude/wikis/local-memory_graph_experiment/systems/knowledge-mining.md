# 知识挖掘

## Purpose

在已有 `graph.db` 上做巩固、三阶段 pattern，以及图谱方法自己的滑窗知识。结果写入 `graph.db` 的 `akb_knowledge`。这不是 OmniQuery baseline。

## Components

`run_mining`（`mgx/mining/orchestrator.py:26`）顺序：

1. `sync_face_units`
2. `run_full_consolidation`：人脸聚类、VLM 物体文本聚类、文本别名
3. `run_triple_pattern_mining`（`mgx/mining/triple.py:35`）：Stable → Contextual（per-seed 再 synthesis）→ Evolving → PatternConsolidation。行 `knowledge_type='pattern'`，`knowledge_json.source` 区分来源
4. `run_baseline_knowledge_mining`（`mgx/mining/knowledge/baseline.py`）：窗口大小 10、重叠 2、三窗合并。行 `knowledge_type='baseline'`

Pattern agent 走 claude-agent-sdk，环境变量把 Anthropic 兼容接口指到 DeepSeek，本机需要 `claude`。

## Data Flow

```
graph.db
  → consolidation（改实体表）
  → 四个 pattern agent 追加 akb_knowledge
  → 滑窗 baseline 再追加 akb_knowledge
  → data/runs/<run_id>/reports/mining.json
```

## Error Handling

三阶段各自捕获异常并记日志。`run_baseline_knowledge_mining` 抛错时 orchestrator 捕获，返回 `baseline.error`，不抹掉已经写入的 pattern。

## File Locations

- `mgx/mining/orchestrator.py`
- `mgx/mining/triple.py`
- `mgx/mining/knowledge/baseline.py`
- `mgx/mining/agents/` 下 Stable、Contextual、Evolving、PatternConsolidation
- `mgx/mining/consolidation/`
- 测试：`tests/test_mining_orchestration_unit.py`、`tests/test_mining_baseline_unit.py`、`tests/test_mining_consolidation.py`

## Configuration

- `DASHSCOPE_API_KEY`：滑窗知识与部分文本调用
- `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_MODEL`（默认 `deepseek-v4-pro`）
