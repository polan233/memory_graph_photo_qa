# 对照对话与打分

问答流程已实现（`mgx/ask/`，规格 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`）；打分、单盲和检索指标尚未实现。

## Purpose

用 memory graph 和 OmniQuery baseline 两种方法，对同一批个人照片做记忆提取和知识挖掘，再接到 RAG 对话里做照片记忆检索。比较两种方法的检索效果。之后做一个界面：用户提一个问题，两种方法各自检索并生成回答，用户打分。

## 已经有的

| 步骤 | memory graph | OmniQuery baseline |
| --- | --- | --- |
| 信息提取 | EXIF、高德、人脸、四次 VLM（`cache/vlm/`），写入 `run.db` 与 `graph.db` 节点 | 不调用模型，读图谱的 `cache/vlm/` 和 `run.db`，写入 `baseline.db` 的 `photo_info` |
| 图谱构建 | 节点与边 | 无 |
| 知识挖掘 | 标签、巩固、三阶段 pattern、滑窗知识，`knowledge_type` 为 `pattern` 或 `baseline` | 滑窗 composite 与 semantic knowledge，`knowledge_type='omniquery'` |
| 检索 | `mgx/ask/graph_retrieve.py`（字段域 + 交叉选片 + 边扩展 + pattern/图谱滑窗知识） | `mgx/ask/baseline_retrieve.py`（photo_info 字段域 + 交叉选片 + omniquery 知识） |

Web Ask 页签左右两栏，`POST /api/runs/<run_id>/ask`，每次提问追加 `data/runs/<run_id>/ask_log.jsonl`，左右分配由 `mgx/ask/log.py` 的 `assign_slots` 决定（现固定左图谱右 baseline）；检索向量在 `graph.db` 的 `context_text_units`（新增 `environment`、`ocr`）与 `knowledge_embeddings`、`baseline.db` 的 `photo_field_embeddings` 与 `knowledge_embeddings`，大 run 先跑 `scripts/build_ask_index.py`。

现有 Flask 页有 Select、Pipeline、Intermediates、Graph、Knowledge、Retrieve、Ask。Retrieve 不生成对话。

## 还要做的

1. 用同一批问题和照片比较检索性能。指标在开做前写进 spec，不要先造界面再补定义。
2. 打分界面：一个问题，两份检索加生成的结果，用户打分。分数要能按方法和问题回溯，不要只留在浏览器状态里。

## 先不要做

- 不要把 Personalized Memory Agent 的 RemiMate 对话页面搬进本仓当作评测界面。
- 不要为了评测去改地点边的层级权重，那是另一件事。
- 不要在没有 spec 时新增对话路由或打分表。
