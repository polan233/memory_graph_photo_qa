# 对照对话与打分

尚未实现。这是实验仓的下一步，不是现有接口。

## Purpose

用 memory graph 和 OmniQuery baseline 两种方法，对同一批个人照片做记忆提取和知识挖掘，再接到 RAG 对话里做照片记忆检索。比较两种方法的检索效果。之后做一个界面：用户提一个问题，两种方法各自检索并生成回答，用户打分。

## 已经有的

| 步骤 | memory graph | OmniQuery baseline |
| --- | --- | --- |
| 信息提取 | EXIF、高德、人脸、四次 VLM（`cache/vlm/`），写入 `run.db` 与 `graph.db` 节点 | 不调用模型，读图谱的 `cache/vlm/` 和 `run.db`，写入 `baseline.db` 的 `photo_info` |
| 图谱构建 | 节点与边 | 无 |
| 知识挖掘 | 标签、巩固、三阶段 pattern、滑窗知识，`knowledge_type` 为 `pattern` 或 `baseline` | 滑窗 composite 与 semantic knowledge，`knowledge_type='omniquery'` |
| 检索 | `retrieve_photos_by_nl` 只返回照片，读 `graph.db` | 没有检索函数，也没有对话 |

现有 Flask 页只有 Select、Pipeline、Intermediates、Graph、Knowledge、Retrieve。Retrieve 不生成对话，也不并排展示两种方法。

## 还要做的

1. 让 OmniQuery baseline 的 `photo_info`、`composite_contexts`、`akb_knowledge` 能被检索，和图谱检索分开实现，避免把 `baseline.db` 写进 `graph.db`。
2. 两种方法各接一个 RAG 对话：问题进来，只用该方法的记忆作答，并带上用到的照片或知识条目。
3. 用同一批问题和照片比较检索性能。指标在开做前写进 spec，不要先造界面再补定义。
4. 打分界面：一个问题，两份检索加生成的结果，用户打分。分数要能按方法和问题回溯，不要只留在浏览器状态里。

## 先不要做

- 不要把 Personalized Memory Agent 的 RemiMate 对话页面搬进本仓当作评测界面。
- 不要为了评测去改地点边的层级权重，那是另一件事。
- 不要在没有 spec 时新增对话路由或打分表。
