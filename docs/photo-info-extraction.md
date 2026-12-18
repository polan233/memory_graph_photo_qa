# 照片信息提取对齐

两条方法的画面语义只提取一次，图谱和 baseline 读同一份结果。图谱为新增字段建边；图谱知识挖掘把模型字段做成标签实体，代替人工别名。EXIF、高德、人脸、照片向量不改。

阶段口径：

| 方法 | 阶段 |
| --- | --- |
| Memory graph | 信息提取 → 图谱构建 → 知识挖掘 |
| Baseline | 信息提取 → 知识挖掘 |

Memory graph 的信息提取包含入库（EXIF、高德、JPEG、照片向量）、人脸，以及下面四次 VLM 调用。

Baseline 的信息提取不再调用模型。时间与地址从 `run.db` 拷贝，画面语义从图谱的 `cache/vlm/<photo_id>.json` 读取。因此跑 baseline 前，这次 run 必须先跑完图谱的 VLM 阶段。重复提取后仍缺字段时，可能由模型内容过滤导致；baseline 将缺失文本字段按 `""`、缺失列表字段按 `[]` 写入并继续，已成功字段保留，不再因缺字段阻断运行。`people`、`note` 仍为空。

## 四次 VLM

| 调用 | 模型 | 字段 | 空值 |
| --- | --- | --- | --- |
| 共享 | `MGX_VLM_MODEL` | `caption`、`activity`、`fuzzy_time`、`fuzzy_location` | `""` |
| objects | `MGX_VLM_MODEL` | `objects` | `[]` |
| environment | `MGX_VLM_MODEL` | `environment` | `""` |
| OCR | `MGX_OCR_MODEL` | `text_blocks`、`all_text` | `[]`、`""` |

`MGX_VLM_MODEL` 默认 `qwen3.8-max`，`MGX_OCR_MODEL` 默认 `qwen-vl-ocr`。不再读 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`。

Prompt 固定中文（OCR 用百炼内置英文 prompt），不再读 `PROMPT_LANGUAGE`。模型返回的 `reason` 不入库。

### 共享四字段

沿用图谱现有规则，不确定就留空，不写「未知」。

- `caption`：1–2 句描述
- `activity`：人物活动
- `fuzzy_time`：季节、月份、昼夜、节日、生命阶段，逗号短语
- `fuzzy_location`：场地、建筑、景观、文化标记，逗号短语

Baseline 原来的 activity 规则作废，包括不确定时写「未知」，以及禁止输出「合照」「拍照」。

### objects

- 清晰可见的不同物体，短名词短语
- 包含动物
- 不含人物，不含单纯的颜色、形状、纹理
- 去重，最多 20 个
- 没有则 `[]`

两边都是字符串列表。Baseline 不再用换行拼成文本，`photo_info.objects` 存 JSON 数组。

### environment

沿用 baseline 现有 environment prompt：室内外、场地、陈设、标识、光线，收成一句话。

### OCR

OCR 用百炼内置的通用文字识别（`text_recognition`）prompt：`Please output only the text content from the image without any additional descriptions or formatting.`。`qwen-vl-ocr` 在自定义 JSON prompt 上输出退化，所以不让它返回 JSON。回复是纯文本，按行拆分、去掉首尾空白和空行后成为 `text_blocks`，`all_text` 是这些行用换行拼起来的全文。没有文字时是 `[]` 和 `""`，不写「未检测到文字」。

OCR 不过滤、不建边，也不作为单独的知识维度，只作为照片的附加参考信息（见下文「图谱知识挖掘」）。

### 调用与失败

所有模型调用（四次提取，以及知识挖掘里的打标签调用）走同一个封装：

- 失败自动重试，指数退避，从 1 秒起每次翻倍，单次等待上限 60 秒，累计等待上限 60 秒
- 最多 10 次。内容审核类错误不重试
- 10 次都失败时，这次调用对应的字段不写缓存，不阻断其他调用和其他照片
- 已成功的调用照常写缓存

缓存按调用分组存。字段键不存在表示还没成功，下次运行只补这些调用；键存在但值为空表示模型判断为空，不重抽。

## 落库

`cache/vlm/<photo_id>.json` 写入上述全部字段。memory 节点 payload 增加 `environment`、`text_blocks`、`all_text`。`objects` 仍是列表。`ai_time`、`ai_location`、`ai_event` 的组成方式不变。

Baseline `photo_info` 与滑窗记忆去掉 `emotion`。未使用的 `EXTRACT_ALL_PROMPT` 里的 emotion 一并删掉。`cache/omniquery_info/` 不再使用。

旧缓存缺少 `environment` 或 `text_blocks` 键，或 `objects` 仍是字符串时，补抽缺失的调用。

## 图谱边

LLM 推出的字段，边权就是文本 embedding 的余弦相似度，模型仍是 `text-embedding-v4`（`MEMORY_EMBED_MODEL`）。不再乘系数。空文本不建边。

| 字段 | 边 | 相似度 |
| --- | --- | --- |
| `fuzzy_time` | `ai_time_edge` | 两条文本的余弦。去掉现在的 0.5 系数 |
| `fuzzy_location` | `ai_location_edge` | 同上 |
| `caption` 与 `activity` 合成的 `ai_event` | `ai_event_edge` | 同上 |
| `objects` | `object_edge` | 两个列表里余弦最高的一对 |
| `environment` | `environment_edge` | 两条 environment 的余弦 |

`environment_edge` 的入库阈值与 `ai_event_edge` 相同。OCR 不建边。EXIF 时间边、高德地址边、人脸边、照片向量边的算法不变。

## 图谱知识挖掘

实验没有人工输入。人工别名（时间、地点、人物）和叙述都不存在。原来处理人工别名的链路改成处理模型字段产出的标签。

### 标签

知识挖掘开始时，每张照片产出三类标签，写入 `context_text_units`，`unit_type='alias'`。

| `alias_kind` | 输入 | 产出 |
| --- | --- | --- |
| `time` | `fuzzy_time` | 按逗号拆成短词，不调模型 |
| `location` | `environment` + `fuzzy_location` | 1–3 个地点标签，如「火锅店」「海边」「外滩」 |
| `event` | `activity` + `caption`，`all_text` 作参考 | 1–3 个事件标签，如「朋友聚餐」「毕业典礼」 |

`location` 与 `event` 用同一次文本调用产出，模型是 `MGX_VLM_MODEL`，不传图片。这次调用同时看到 environment、fuzzy_location、`ai_event`（caption · activity）和 all_text。结果缓存在 `cache/tags/<photo_id>.json`。调用 10 次都失败时，这张照片本次只有 `time` 标签，不写缓存，下次挖掘重试。

标签规则：

- 中文短名词短语
- 允许专名，如地名、店名、景点、活动名
- 不含人名
- 输入为空就没有标签

OCR 文字只帮助模型认出场所和活动，例如招牌、横幅。只在 OCR 里出现、和画面活动无关的文字不生成标签。

原句（`environment`、`caption`、`all_text`）不进合并，只作为照片证据。

### 合并

三个 kind 都走原来的别名合并：同 kind 内 embedding 相似度高于 0.85 的标签作为候选，LLM 确认后写入 `consolidated_entities`。合并规则不变：同一事物的不同说法才合并，上下位不合并。Prompt 里「用户标记的别名」改为「从照片推断的标签」。

写完标签后、合并前，补齐 `context_text_embeddings`。现在的挖掘流程不生成这张表，合并会找不到候选。

`objects` 继续走现有的物体聚类。人脸聚类算法不变，聚类按照片数从多到少命名为「人物#1」「人物#2」……

### 计数用合并后的名字

Stable 扫描、`cross_analyze`、种子的照片数，都把原始标签映射到合并后的规范名再统计。没有被合并的标签用原文。

### 种子与 pattern 维度

原来读人工别名的地方，改读这三类标签：

- 种子：时间、地点、事件标签作为一级种子，与人脸聚类并列。覆盖率超过种子覆盖率上限（与二级种子相同的 `max_seed_coverage_ratio`）的标签不作为种子；照片簇配对时跳过所有超过该上限的实体（标签、人物、物体）。物体聚类仍是二级种子。现有 `ai_event` 原文种子去掉，由 `event` 标签代替
- Stable：时间、地点、活动扫描读标签分布。活动聚类改为对 `event` 标签做 embedding 聚类
- Contextual：合成规则不变（人物、地点、时间指向活动），地点与活动都用合并后的标签
- Evolving：`location_alias` 维度读 `location` 标签，`ai_event` 维度读 `event` 标签，新增 `fuzzy_time` 维度读 `time` 标签

`cross_analyze` 维度名保留，只换数据来源：

| 维度 | 原来读 | 改为读 |
| --- | --- | --- |
| `location_ai_type` | `ai_location` 原文 | `location` 标签 |
| `event` | `ai_event` 原文 | `event` 标签 |
| `person` | 人物别名 | 人脸聚类 |
| `fuzzy_time`（新增） | — | `time` 标签 |

社交：人物别名不存在，读人物的地方都改读人脸聚类，标签是「人物#1」这类编号。

叙述：`narration` 维度和它的必查项去掉，单照片叙述种子去掉。

Agent prompt 里与人工输入有关的说法一并改掉，包括 Evolving 的「数据信任层级」把用户语义标签列为最可信那一条。

### Evolving 时间段

时间段不再来自人工别名，改从 EXIF 生成。

- 保留已有的年、月、半年、相邻月对比
- 新增自动时段：按 EXIF 时间排序，按相邻照片的拍摄间隔切开。每段用照片最多的高德城市加日期范围命名，如「2025-07-12～07-18 厦门」。其他城市写进时段信息

切分规则（局部自适应）：

1. 算出相邻照片的间隔 `g_i`，取对数
2. 对每个间隔，取前后各 `EVOLVING_SEGMENT_WINDOW`（默认 5）个间隔的对数均值作为邻域水平
3. `g_i` 大于邻域水平对应间隔的 `EVOLVING_SEGMENT_RATIO`（默认 10）倍时断开
4. 上下限：小于 `EVOLVING_SEGMENT_MIN_HOURS`（默认 6）不断开；大于 `EVOLVING_SEGMENT_MAX_HOURS`（默认 168）一定断开
5. 间隔少于 30 个时不做自适应，固定按 48 小时断开

城市变化不作为断开条件。没有 EXIF 时间的照片不参与切分。时段过滤、配对、跨度分档沿用现有规则：少于 3 张丢弃；配对两边的最少张数沿用 `suggest_exploration_plan` 的 `min_photos`，默认 5，三阶段 sweep 传 3；同档才比较。同名时段加「#2」后缀。

挖掘报告记录本次用的是自适应还是回退、时段数量、可进入对比的时段数。

`time` 标签只作为分布维度，不用来切时间段。Evolving 的 `list_time_segments`、`suggest_exploration_plan`、按名字查照片现在都把 `alias_kind='time'` 当时间段读，要改成读自动时段。

### 图谱滑窗知识

每张照片文本增加 `environment`、`all_text`，以及三类标签；去掉人物别名行和叙述行。文本模型改为 `TOPIC_TEXT_MODEL`（默认 `qwen3.8-max`；`qwen3-max` 在本账号返回 404），与 baseline 相同。

## Baseline 知识挖掘

滑窗记忆 JSON 包含 `environment`、`objects` 列表、`all_text`、`text_blocks`，不含 `emotion`。滑窗 prompt 继续整份读这份 JSON。Baseline 不做标签和合并。`TOPIC_TEXT_MODEL` 和窗口参数不动。

## 检索

本 spec 只保证 `mgx/retrieve/nl.py` 在新数据上不报错，不调整检索效果。后续要改的点记在 `docs/notes/retrieval-followups.md`。

## 不改

EXIF、高德、人脸、照片向量、地点边层级、`TOPIC_TEXT_MODEL`、baseline 知识挖掘算法、检索逻辑。

注：逆地理后来另行加了回退链（高德 → 离线 `reverse_geocode`），不属于本次改动，见 wiki `systems/photo-ingest.md`。

注：地点边层级后来按用户要求单独改成了行政区层级权重，见 wiki `systems/memory-graph.md`。

## 验收

离线单测（`MGX_SKIP_EMBEDDING=1`，模型调用全部打桩）：

- 四次调用的 prompt、模型名、解析与空值
- 重试与部分失败：只补缺失调用，已成功字段不重抽
- baseline 读图谱缓存，不调用模型
- 新边与去掉系数后的权重
- 标签写入、合并后计数、三个 pattern 工具的新数据来源
- 自动时段切分，含小样本回退

冒烟：照片盘挂载时，`--limit 20 --seed 42` 跑完整条流水线和 baseline。报告记录：

- 各字段非空率
- 各类边数
- 三类标签数与合并数
- 时段报告
- 两边 `akb_knowledge` 条数

## 待验证

需要在实际数据上跑过才能定的项：

- `qwen3.8-max` 在本账号是否可用、是否支持图片输入。2026-10-14 用 2 张本地图探测：可用，共享字段、objects、OCR 三个 prompt 都返回合法 JSON
- `qwen-vl-ocr` 在本账号是否可用、能否按 JSON 输出。不能时，退回按行拆分纯文本。2026-10-14 探测：可调用，但一张图漏掉全部文字，另一张图（柱状图）输出大量空字符串、被截断、解析失败；改成纯文本 prompt 也只识别出部分文字。同两张图上 `qwen3.8-max` 识别完整。之后改用百炼内置的通用文字识别 prompt，`qwen-vl-ocr` 在 3 张测试图上识别完整，默认仍是 `qwen-vl-ocr`
- Evolving 自动时段的默认参数：邻域窗口 5、倍数 10、上下限 6 小时和 168 小时、少于 30 个间隔时回退 48 小时。照片盘挂载后，用实际照片统计时段数量、长度分布、可进入对比的段数，再调整
- 去掉 0.5 系数并新增 `environment_edge` 后，边数和建图耗时的变化

实现完成后，同步更新 `.claude/wikis/local-memory_graph_experiment/` 和 `AGENTS.md` 里的模型说明与阶段口径。
