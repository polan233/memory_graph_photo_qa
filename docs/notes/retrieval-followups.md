# 检索模块待调整

来源：`docs/photo-info-extraction.md`。那份 spec 只保证 `mgx/retrieve/nl.py` 在新数据上不报错，下面这些留到检索单独写 spec 时处理。

## 数据变化带来的影响

`retrieve_photos_by_nl` 按领域分别打分，再交叉选照片。改动后：

| 领域 | 现在读 | 改动后的情况 |
| --- | --- | --- |
| `nl` | `raw_narration`、`this_photo_memory`、`related_memory`、`object`，加 `ai_semantic` 的 event | 叙述类单元不存在，只剩物体和 `ai_event` |
| `addr` | `alias` / `location`，加 `address` 单元 | 原来是人工地点别名，现在是模型产出的地点标签，外加每张照片按行政区层级生成的多条 `address` 单元。有地名完全相同的照片时只保留这些照片，否则取语义分前 30 张，规则见 wiki `systems/retrieval.md` 的「addr 域」。高德和离线来源走同一条路径 |
| `time_alias` | `alias` / `time` | 原来是「暑假」这类人工时段，现在是 `fuzzy_time` 标签，如「夏季」「夜晚」 |
| `people` | `alias` / `person` | 不再有人物别名，永远为空 |
| `time_struct` | EXIF 时间 | 不变 |

## 要考虑的调整

- `nl` 领域加入 `environment`、`caption`、`all_text`、`event` 标签
- 地点查询的词面信号是「去掉一个行政区后缀后完全相等」，下面这些情况查不到，只能靠语义分：
  - 多字后缀只去掉最后一个字：「浦东新区」变成「浦东新」，查「浦东」不命中
  - 民族自治区：「新疆维吾尔自治区」变成「新疆维吾尔」，查「新疆」不命中（广西壮族、内蒙古、宁夏回族、西藏同理）
  - 外文写法：「Tokyo-to」「Kyoto Prefecture」不在罗马字后缀表里；不去变音符，「Kyōto Shi」不等于「kyoto」
  - 多级查询：如「上海市虹口区」「日本京都」，不会等于任何单个层级的名字，完全靠向量
  - 「道」已移出后缀表，避免「北海道」和「北海市」撞名，代价是查「北海」不会命中「北海道」
- `time_alias` 改为匹配 Evolving 的自动时段名，或者去掉
- 人物查询改为按人脸聚类编号，或者在对话层把人名对应到人脸聚类
- 匹配标签时按合并后的规范名
- 检索结果除了 `ai_event`，也返回 `environment`、标签和 OCR 文本，供 RAG 作答时引用
- Baseline 检索还没有实现，要和图谱检索分开写，见 `.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md`

- 地点查询目前只改变排序、不排除别处照片：`cross_select_photos` 的候选池包含 nl 域全部照片，addr 域（精确地名命中，否则语义前 30 张）只让当地照片排到前面。若要按地点硬过滤（addr 域非空时只在 addr 域内选），属于检索策略调整，和打分界面一起设计。
