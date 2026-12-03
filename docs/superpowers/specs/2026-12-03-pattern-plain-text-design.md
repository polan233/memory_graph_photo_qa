# pattern 正文去掉工程词

日期：2026-12-03
状态：待实现

## 目标

稳定、情境、演变三类 pattern 的 `title` 和 `summary` 会直接给实验参与者看。正文只用日常中文，保留原来的结论、数字、百分比和「人物#N」编号。`evidence` 以及其他 `knowledge_json` 字段不改，参与者界面只展示标题和摘要。

这是方法改动（研究决定 D3 / G11）。本轮只改提示词、检查和改写步骤，不重跑 `data/runs/` 里已有的挖掘，也不调用付费模型。已有 run 上的命中数用只读脚本核对，作为改写上线前的基线。

## 范围

做：

- 稳定、情境、演变三个 agent 的系统提示词加上同一段约束。情境 agent 的 per-seed 提示词也附上，因为它的 `title` / `summary` 会被合成步骤抄进最终 pattern。演变 agent 每个批次追加的说明末尾再附一次，避免批次指令里的 `compare_segments(ai_event)` 盖过前文。
- 提示词里作为输出示例的 `title`、`summary` 改成合规写法。工具参数、维度名、`evidence` 示例保留，模型仍要靠它们调工具。
- `mgx/mining/knowledge/plain_text.py`：词表判定、数字核对、改写。
- 改写挂在 `run_triple_pattern_mining` 的最后，PatternConsolidation 之后、控制权交回 orchestrator 去跑滑窗知识之前。只处理 `knowledge_type='pattern'`。
- 只读脚本 `scripts/check_pattern_text.py --run-id <id>`。

不做：

- 不改 PatternConsolidationAgent 和演变去重 agent 的提示词。前者按向量相似度复制已有标题和摘要，不新写句子；后者只删除重复行，最终叙事不入库。复制进去的工程词由改写步骤处理。
- 不改工具 schema 里的维度名。那些名字是调用参数。
- 不改 `knowledge_type='baseline'` 和 OmniQuery 知识，不改 `evidence`、`key_shift`、`before`、`after`。
- 不重跑挖掘，不写 `data/`。

## 词表

判定只看 `title` 和 `summary`。命中下面任一项即算工程词。

中文片段（子串）：`标签`、`种子`、`维度`。

英文标识符（大小写不敏感）。先取连续的 `[A-Za-z][A-Za-z0-9_]*`：

- 整词在下表中则记下该词。
- 否则按下划线拆开。某一段本身在下表中，或去掉一个末尾 `s` 之后在下表中，记下表里的那一个词。因此 `source_seeds` 整词命中，单独的 `seeds` 记为 `seed`，`personal`、`seedling` 不命中。

| 类别 | 词 |
| --- | --- |
| 字段 / 维度 | `ai_event` `ai_location` `location_alias` `location_ai_type` `location_city` `location_province` `location_district` `fuzzy_time` `fuzzy_location` `time_year` `time_season` `time_month` `time_weekday` `time_of_day` `activity_cluster` `time_alias` `change_dim` `condition_dim` `action_dim` `key_shift` `observed_ratio` `cluster_id` `person` `alias` |
| 工具 / 内部名 | `cross_analyze` `compare_segments` `scan_time_patterns` `scan_location_patterns` `scan_people_patterns` `scan_activity_clusters` `scan_event_patterns` `output_stable_pattern` `output_contextual_pattern` `output_evolving_pattern` `segment_profile` `list_time_segments` `suggest_exploration_plan` `suggest_stable_exploration_plan` `get_raw_findings` `source_seeds` `seed_label` `seed_kind` `knowledge_json` `knowledge_type` `divergence_hint` `raw_finding` `raw_findings` `title_embedding` `summary_embedding` `seed` |

不把普通英文当工程词。`人物#N`、百分数、`2025_H1`、`CHI`、`App`、`cosplay`、地名罗马字都不命中。`2025_H1` 里的 `H1` 不是维度名。

整词优先于片段：`location_alias` 只记 `location_alias`，不再另记 `alias`。

## 提示词约束

三个系统提示词、per-seed 提示词、演变批次附加说明都附上同一段 `PARTICIPANT_TEXT_RULE`，大意是：

- `title` 和 `summary` 给参与者阅读，只用日常说法。
- 不出现字段名、工具名、维度名，也不出现「标签」「种子」「seed」「维度」。
- 工具结果里若有这些词，写进标题和摘要时改成具体场所、活动或时间。
- 数字、半角百分号和「人物#N」保持原样，不改结论。
- 时间段写成「2025年上半年」「2025年下半年」，不写 `2025_H1`、`2025_H2`。
- `evidence` 可以写工具名和维度名。

情境合成提示词里原来禁止在 `summary` 和 `evidence` 中写「种子」「seed」。改为只约束 `title` 和 `summary`；「验证」「合并」这类内部过程词仍然不要写进标题和摘要。`evidence` 放开。

演变提示词示例里的两处摘要（「海边标签」「公园标签」）改成日常说法，数字和「人物#N」不动。`evidence` 示例仍可写 `compare_segments(...)`。

## 改写规则

`rewrite_pattern_text(graph_db_path, *, engine=None, sleep=time.sleep)`：

1. 读出全部 `knowledge_type='pattern'`。先做半年代号规范化（见下节），再看规范化后的 `title`、`summary` 是否命中词表。没命中的不调用模型。
2. 没有词表命中时不构造文本模型客户端。
3. 有命中且调用方没传入 `engine` 时，用 `QwenEngine(topic_text_model())`。调用走 `invoke_json_with_backoff`，不另写重试，也不包空的 `try/except`。
4. 模型收到的是半年代号已经替换过的标题和摘要，要求只改措辞，输出 `{"title": "...", "summary": "..."}`。
5. 接受改写需要同时满足：两个字段都是非空字符串；改写后的标题和摘要都不再命中词表；标题对标题、摘要对摘要，数字和 `#` 编号的多重集一致。比较的左边是规范化后的文本，不是库里的 `2025_H1`。
6. 成功后更新 `title`、`summary`。`knowledge_json` 写入 `original_title`、`original_summary`（这一步开始前的列值，含尚未替换的半年代号），并删掉 `plain_rewrite_failed`。其他键保留。
7. 若该行原来有 `title_embedding_json`，且标题变了，用 `embed_texts` 按新标题重写这一列。摘要列同理。两列原来是 NULL 就不新建。`knowledge_embeddings` 里已有的行，在标题或摘要变化时，把 `text_hash` 和向量改成与 `sync_knowledge_embeddings` 相同的文本（`title + "\\n" + summary` 再 strip）。没有该行就不插入。
8. 全部更新放在同一个事务里，最后一次 `commit`。中途异常则不提交，已入库的正文保持改写前的样子，异常向上抛。

数字规则（`same_figures`）：

- 正则 `\d+(?:\.\d+)?%?`。带半角 `%` 的和不带的分开计数。整数去掉前导零（`07` 与 `7` 相同），小数去掉末尾多余的 0（`11.80` 与 `11.8` 相同）。顺序无关，次数要相同。
- `#` 后面的整数编号同样按次数比较，覆盖「人物#1」和「#6」这种简写。
- 全角数字、全角百分号、数字和 `%` 之间的空格都不算原来的半角写法。对不上就回退。
- `2025_H1` 先被换成「2025年上半年」之后，数字检查里不再包含代号里的 `1`。模型写成「2025年上半年」不会因此回退。

### 半年代号

参与者可见的正文里，半年代号用确定性规则替换，不交给模型。对每一条 pattern 的 `title` 和 `summary`：

- `(?<![A-Za-z0-9])(\d{4})_H1(?![A-Za-z0-9])` → `\1年上半年`
- 同样的边界下，`_H2` → `年下半年`

只替换这种整词。`CHI`、`H5`、`2025_H5`、`2025_H12`、`2025_h1` 都不动。`baseline` 行不处理。

发生替换就写入 `original_title`、`original_summary`（替换前的列值），并按现有规则同步已经存在的标题、摘要和 `knowledge_embeddings` 向量。然后才用替换后的文本判断词表。只做了这一步、没有词表命中时，不调用模型，也不记 `plain_rewrite_failed`。

## 失败处理

下面任一情况都视为这条没改成：模型在重试后仍无 JSON、JSON 不是对象、`title` 或 `summary` 不是非空字符串、改写后仍命中词表、任一字段的数字或 `#` 编号对不上。

模型没接受时，半年代号替换仍然留下：标题和摘要停在规范化后的文本，向量跟这条留下的正文，`plain_rewrite_failed` 为 true。没有半年代号变化时，列值和已有向量保持模型改写前的原样。两种情况都写入 `original_title`、`original_summary`（这一步开始前的列值）。不把模型的失败稿存进去。一条失败不影响其他条的判定；只有非法 JSON 或其他异常才让整个事务不提交。

`knowledge_json` 不是对象（例如数组）时当成空对象再写入上述两个键，不因此失败。不是合法 JSON 时 `json.loads` 抛出，整批不提交。

## 编排

`run_triple_pattern_mining` 在四个阶段（稳定、情境、演变、PatternConsolidation）都结束之后调用改写，包括前面阶段捕获了异常、只写出部分 pattern 的情况。返回值增加 `plain_text`：`scanned`、`rewritten`、`failed`、`skipped`。

`run_mining` 仍是：巩固 → 三阶段 pattern（含改写）→ 图谱滑窗知识。滑窗知识的行不会被改写读到或更新。orchestrator 的说明里写明改写包含在三阶段的末尾。

## 只读检查

`scripts/check_pattern_text.py --run-id <id>` 用 SQLite `mode=ro` 打开 `graph.db`，不走 `connect_graph_db`（那个函数会执行建表脚本）。可选 `--graph-db` 指定文件，`--data-root` 与现有挖掘脚本一致。

打印 `pattern_count`、`hit_count`、`half_year_count`（标题或摘要含整词 `YYYY_H1` / `YYYY_H2` 的 pattern 条数），以及每条词表命中的 id、词、标题、摘要。有命中也退出 0。文件不存在退出 1。

## 测试

离线，`MGX_SKIP_EMBEDDING=1`，模型用桩，经 `invoke_json_with_backoff` 调用（桩先返回非 JSON，再返回合法 JSON，以确认走了重试）。

- 词表：`ai_event`、`标签`、`seed`、`维度`、`location_alias`（不另记 `alias`）、`compare_segments` 命中；`人物#1`、百分数、`personal`、`2025_H1`、`CHI` 不命中。`2025_H1` 不进词表，由半年代号规则单独替换。
- 数字：`11.80%` 与 `11.8%` 相同，`07` 与 `7` 相同；百分号丢失或数值变化则不同；`#` 编号次数不同则不同。
- 改写成功：措辞变了，结论和数字还在；`original_title` / `original_summary` 写入；`plain_rewrite_failed` 不在；标题向量和 `knowledge_embeddings` 与新正文一致；原来为空的摘要向量保持 NULL；`knowledge_json` 里原有的 `source` 还在。
- 改写后仍含工程词：列值和向量不变，`plain_rewrite_failed` 为 true，原文写入 `knowledge_json`。
- 数字不一致（含「人物#1」被改成「人物#2」）：同样回退。
- 模型最终没有 JSON：按 `invoke_json_with_backoff` 的默认等待上限停（累计约 60 秒，7 次调用），回退并记失败。
- 只处理 pattern：`baseline` 行即使含「标签」或 `2025_H1` 也不改、不送模型；未命中且没有半年代号的 pattern 不送模型。
- 半年代号：`2025_H1` / `2025_H2` 换成「2025年上半年 / 下半年」，原文写入 `original_title`；接着的模型改写用规范化后的文本做数字检查，不会因为丢掉代号里的 `1` 而回退。`CHI`、`H5`、`2025_H12`、`2025_h1` 不替换。
- 三个系统提示词、per-seed 提示词、演变批次附加说明都包含同一段约束；从提示词里抽出的示例 `title` / `summary` 不再命中词表。
- `run_triple_pattern_mining` 在合并之后调用改写，并把统计放进返回值。
- 检查脚本只读，不改数据库文件。

## 文档

- `systems/omniquery-baseline.md`：`ENABLE_MERGE` 默认 false，且 `extract_topics` 强制关闭合并。合并实现还在，这条路径不会走到。
- `systems/knowledge-mining.md`：删掉图谱滑窗知识的「三窗合并」和按合并组并发的说法。写上 pattern 正文改写这一步。
- `mgx/mining/knowledge/baseline.py` 里仍写着三窗合并的文档字符串一并改掉。代码行为不变。
- `AGENTS.md` 没有「三窗合并」或 `ENABLE_MERGE=true` 的说法，不改。
