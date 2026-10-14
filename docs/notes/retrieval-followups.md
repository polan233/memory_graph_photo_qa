# 检索模块待调整

来源：`docs/photo-info-extraction.md`。那份 spec 只保证 `mgx/retrieve/nl.py` 在新数据上不报错，下面这些留到检索单独写 spec 时处理。

## 数据变化带来的影响

`retrieve_photos_by_nl` 按领域分别打分，再交叉选照片。改动后：

| 领域 | 现在读 | 改动后的情况 |
| --- | --- | --- |
| `nl` | `raw_narration`、`this_photo_memory`、`related_memory`、`object`，加 `ai_semantic` 的 event | 叙述类单元不存在，只剩物体和 `ai_event` |
| `addr` | `alias` / `location`，加 `address` 单元 | 原来是人工地点别名，现在是模型产出的地点标签，外加每张照片一条由行政区字典生成的 `address` 单元（`formatted_address`，为空时用 country…place 各级拼接），两路分别检索、每张照片取最高分。高德和离线来源走同一条路径，地名保持各自语言 |
| `time_alias` | `alias` / `time` | 原来是「暑假」这类人工时段，现在是 `fuzzy_time` 标签，如「夏季」「夜晚」 |
| `people` | `alias` / `person` | 不再有人物别名，永远为空 |
| `time_struct` | EXIF 时间 | 不变 |

## 要考虑的调整

- `nl` 领域加入 `environment`、`caption`、`all_text`、`event` 标签
- 地点查询已经分成两路（地点标签和行政区 `address` 单元），但还是只靠向量相似度，没有按行政区层级过滤，比如「上海」不会精确限定到 province 为上海市的照片
- `time_alias` 改为匹配 Evolving 的自动时段名，或者去掉
- 人物查询改为按人脸聚类编号，或者在对话层把人名对应到人脸聚类
- 匹配标签时按合并后的规范名
- 检索结果除了 `ai_event`，也返回 `environment`、标签和 OCR 文本，供 RAG 作答时引用
- Baseline 检索还没有实现，要和图谱检索分开写，见 `.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md`
