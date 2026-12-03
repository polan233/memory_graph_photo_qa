# Ask 时延优化

日期：2026-11-06
状态：设计已确认。reasoning 保持关闭。回答不附带照片图像。

## 目标

一次提问的用户等待落在 10–20 秒。拆解和回答已经改成更快的模型并关闭思考，回答只看照片文字。剩下要做的是：检索不再在每次提问时把向量 JSON 解析一遍。

1068 张的 run 上，只看文字、关闭思考时测得：东京约 16.7 秒（图谱检索 9.0 秒），6 月约 12.0 秒（图谱检索 5.2 秒）。回答本身约 2–4 秒。检索是剩余的大头。

## 已落地、不要重做

工作区里已经有这些行为，测试在 `tests/test_ask_plan.py`、`tests/test_ask_answer.py`、`tests/test_llm_backoff.py`：

- 拆解模型 `MGX_ASK_PLAN_MODEL`，默认 `qwen3.6-flash`，`enable_thinking=False`
- 回答模型 `MGX_ASK_ANSWER_MODEL`，默认 `qwen3.8-flash`，`enable_thinking=False`
- `answer_question` 不读图像、不把图像传给模型。提示词写明没有附带图像。每张照片一行：`[P编号] 时间 | 地点 | 描述`
- `QwenEngine` 只有在构造时传入 `enable_thinking` 才把 `extra_body` 发给接口。其他调用不传这个参数
- 入库和挖掘不读 `MGX_ASK_PLAN_MODEL` / `MGX_ASK_ANSWER_MODEL`

同一工作区里还有未提交的知识阈值：`MGX_ASK_KNOWLEDGE_LIMIT` 默认 8，`MGX_ASK_KNOWLEDGE_MIN_SCORE` 默认 0.55，`search_knowledge(..., min_score=0.0)`。这次不改这个阈值，也不要把它撤回。

## 要做

检索用的向量矩阵按库文件缓存。第一次构建，之后从内存或磁盘读取归一化后的 `float32` 矩阵。选片、扩展、知识过滤的结果与现在逐条 `json.loads` 的结果一致：同一批键，分数绝对差不超过 `1e-4`。分数相同的键，先后顺序不要求一致。

缓存盖住三类读取：

- `graph_unit_vectors`
- `baseline_field_vectors`
- `search_knowledge` 用的知识向量。`min_score` 仍在取出 top 分数之后过滤

地点域不再调用 `embed_texts`，也不再走 `mgx.retrieve.nl._addr_hits`：

- 先只读 `unit_type='address'` 的文本。有 `_place_match` 命中时，这些照片分数为 1.0，到此返回
- 没有字面命中时，用提问阶段已经算好的 `qvec`，对 address 单元和 `alias_kind='location'` 的单元做余弦，取前 30
- `mgx.retrieve.nl._addr_hits` 保持原样，Retrieve 页继续用它

`scripts/build_ask_index.py` 在补完向量后把上述矩阵写好，避免用户第一次提问再付构建时间。

## 缓存

- 进程内字典，键是数据库路径、`st_mtime_ns`、文件大小、缓存名
- 磁盘文件在数据库旁边的 `ask_matrices/`。文件名带库名和缓存名的 sha1 前 12 位。内容是 `float32` 矩阵、键的 JSON、构建时的 mtime 和 size
- 库文件的 mtime 或 size 变了就重新构建
- 连接没有文件路径时（`:memory:`）直接调用加载函数，不写盘、不进进程缓存
- 提供 `clear_matrix_cache()` 给测试清进程缓存。清掉之后下一次仍可读磁盘

## 不做

- 打开 reasoning，或把默认模型改回 `qwen3.8-max`
- 把照片图像送回回答模型
- 改边权、交叉选片、扩展条数、知识阈值的默认值
- 改 `mgx.retrieve.nl._addr_hits` 和 Retrieve 页
- 在拆解进行时预嵌用户原句。拆解结果通常不是原句，嵌了也用不上
- SSE 进度条（另一份规格）

## 成功标准

- 现有 `tests/test_ask_*.py` 和 `tests/test_llm_backoff.py` 通过
- 新增测试覆盖：磁盘命中不再调用加载函数、库文件变化后重新加载、无文件的连接每次加载、地点域不再调用 `embed_texts`、`build_ask_index` 的预热写出 `ask_matrices/*.npz`
- 第二次读取同一矩阵不解析 embedding JSON

## 2026-12-03 修订

拆解提示词增加该 run 相册的拍摄日期范围。模型给出的 `time_range` 若与相册范围没有交集，且问题原文没有四位年份，再按整年平移到有交集的最近一次。这一步在拆解模型返回之后完成，不增加模型调用，也不改变拆解模型。回答提示词改为全文一般不超过 500 字，仍然只看照片文字。回答模型、关闭思考、以及回答不附带照片图像，都保持不变。
