# 一次提问

从 Ask 页签的输入框到左右两栏回答。单轮，不读上一问。

## Steps

1. 页签把 `{question}` POST 到 `/api/runs/<run_id>/ask`（`web/app.js` 的 Ask 表单）。
2. `api_ask`（`mgx/api/app.py:317`）要求问题非空，并且该 run 有 `run_manifest.json`。`.`、`..` 通不过。
3. `ask`（`mgx/ask/service.py:77`）调 `make_plan`。模型把问题拆成 `main_query`、`paraphrases`、`fields`（event、environment、objects、fuzzy_time、location、text）、`time_range`、`people`。10 次都解析失败时，整句问题当主查询。
4. `ensure_ask_index` 补两个库里缺的检索向量。库不存在就跳过这一侧。
5. 主查询、改写和各字段子查询各嵌一次向量（同文本只算一次，10 条一批）。
6. 两栏并发，各自打开自己的库。显式时间/地点先取约束交集；无显式约束时取所有域的并集，单域命中即可入池，完整候选不截断：
   - 图谱：字段域（事件单元、环境、物体、时段、行政区地点、OCR、EXIF 时间、人脸聚类名）→ 约束选片 → 新排序与旧交叉选片的前 5 张种子分别沿边扩展、去重 → `pattern` 与 `baseline` 知识。
   - Baseline：`photo_info` 各字段向量、地点精确文本和 EXIF 日期 → 同样的约束选片 → 只有 `omniquery` 知识。不扩展。
7. 每栏按检索域分组、照片详情去重，把每批默认 96 张的时间、地点、描述交给 `qwen3.8-flash`（关闭思考，不附图像）。所有批次都生成部分结果后再汇总，知识进入单批回答或最终汇总。模型失败时该栏 `answer` 为空、`error` 有原因，照片和知识仍返回。另一栏不受影响。
8. `assign_slots` 把图谱放左、baseline 放右。结果追加到 `ask_log.jsonl`。
9. 页签按 `panel.slot` 画两栏。回答经 `renderAnswer`（`web/markdown.js:57`）：marked → DOMPurify → 把本栏证据里的 `[P..]`、`[K..]` 换成引用标签。悬停高亮同栏缩略图或知识条目。

## 例子

「我在东京去过哪些地方？」在 run `5ae021a8-b9eb-4eee-b7b0-0b04d66501ff` 上（2026-10-17）：

- 拆解把 `location` 填成「东京」，没有时间范围。
- 图谱 `domain_hits` 有 `location: 42`，8 张交叉选片再扩展 4 张（芝公园、押上晴空塔的相邻照片）。
- Baseline 同样 8 张，其中两张是京都（714、102），回答把它们标成京都行程。
- 两边回答都引用了晴空塔和神田神社。完整对照在 `outputs/ask_e2e_report.md`。

## Error Handling

- 缺 `graph.db` 或 `baseline.db`：那一栏 `error` 写「文件找不到」，不调用回答模型。
- 回答模型失败：证据仍在，`answer` 为空。
- 页面整次请求失败：错误写在左栏，右栏清空。
