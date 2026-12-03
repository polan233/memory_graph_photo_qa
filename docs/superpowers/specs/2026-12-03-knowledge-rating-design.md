# 知识打分（RQ4）

日期：2026-12-03
状态：设计已确认，按此实现

依据 `research/FRAMING.md` 的 RQ4、`research/EXPERIMENT_PLAN.md` 第 4、6、8 节、`research/IMPLEMENTATION_GAPS.md` 的 G5，以及已有设计 `docs/superpowers/specs/2026-11-11-study-session-design.md`、`docs/superpowers/specs/2026-12-03-study-platform-fixes-design.md`。知识回放 HTML（G10）不在本规格内，但日志格式按它能离线重建来写。

## 目标

参与者做完自己的问答之后，给 24 条混在一起、不标来源的知识句子打「符合」分（1–5）。句子来自本人 run 的 pattern 与 OmniQuery 知识。pattern 正文里的「人物#N」先让参与者看代表人脸、能认的就起称呼，显示时换成称呼。

## 不做

- 不改问答检索、左右分配、UPA/UPC、`ratings.csv` 的列。
- 不改 `mgx/mining/`、`mgx/study/offline_html.py`、`mgx/study/qa_replay.py`、`scripts/export_study_replay.py`。
- 不把称呼写回 `consolidated_entities`，也不改图谱边。
- 不合并 OmniQuery 窗口知识，不在显示时删「用户」开头。风格可辨是实验方案里已写明的限制。
- 不做知识回放 HTML。
- 不调用付费模型。

## 和 AGENTS 第 5 条

AGENTS 第 5 条只约束问答检索：两种检索互不读对方的库。知识打分是实验平台，不是检索。`mgx/study/knowledge_sample.py` 同时只读该 run 的 `graph.db` 与 `baseline.db`。问答接口、`mgx/ask/`、`mgx/retrieve/` 仍互不读对方的库。

## 存储

知识打分日志放在单独目录 `<DATA_ROOT>/knowledge_sessions/<session_id>.jsonl`，`.gitignore` 增加 `data/knowledge_sessions/`。

不放进 `data/study_sessions/`，也不把 `knowledge` 加进问答的 `phase` 枚举。问答的 `fold`、列表、回放、`ratings.csv` 只读 `study_sessions`。两套事件结构不同，放在一起就要让问答的 fold 和导出对每一种新事件做分支。分开之后，已有问答 session 的读取、导出和回放不经过知识日志。

`session_id` 仍是 `<participant_id>-<YYYYmmdd-HHMMSS>`（本地时间）。`participant_id` 规则与问答相同。同一秒再创建一次，知识日志已存在则 409。若这个 id 已经被问答 session 占用，则顺延到下一秒，避免两个目录里出现同一个 id。

`POST /api/study/sessions` 的 `phase` 仍然只能是 `practice`、`prompt`、`free`。传入 `knowledge` 返回 400。知识 session 的 id 拿去调用问答的 view、questions、rating、submit、finish，返回 404（文件不在 `study_sessions`）。

`/api/study/export.zip` 在原有 `sessions/<id>.jsonl` 与 `ratings.csv` 之外，增加 `knowledge/<id>.jsonl`（有知识 session 才有）和始终包含的 `knowledge_ratings.csv`。问答那两份的列和内容不变。

## 1. 流程

研究者在 `/study/admin`：

1. 选已就绪的 run（`run_manifest.json`、`graph.db`、`baseline.db` 都在），填 `participant_id`。
2. 若该参与者在这个 run 上还有未结束的问答 session（`status != ended`，含练习），先弹出提示，列出 session id。确认后才创建。提示说明：抽样只会排除这些问答里已经引用过的知识，之后新的引用不会再从这一场里去掉。
3. 打开 `/study/k/<session_id>` 交给参与者。

参与者：

1. 说明页。指导语与 1–5 刻度全文，点「开始」。
2. 若抽中的 pattern 提到了能裁出脸的聚类，进入人物命名。每个聚类 3 或 4 张脸（不足就全给）。称呼留空就是跳过。点「开始打分」。没有可出示的聚类则跳过这一步。
3. 24 条逐条出示。随机顺序由 seed 决定。每条单选 1–5，未选不能到下一条。可以回看上一条并改分。顶部显示「第 n / 24 条 · 已打分 m」。
4. 最后一条点「完成」。24 条都有分才写提交和结束。
5. 完成页。刷新后若已结束，只显示完成页。

研究者可以在控制台结束一场未完成的打分（`session_ended.by = admin`）。

## 2. 刻度

放在 `mgx/study/rubric.py` 的 `RUBRIC["fit"]`，说明页和打分页都从 `GET /api/study/rubric` 读。建场时只把 `fit` 这一段写入知识日志。问答页不读 `fit`。

指导语（`prompt`）：「这句话说的情况是否符合你的实际。不必核对具体数字，按你记得的情况判断。」

| 分 | 说明 |
| --- | --- |
| 1 | 完全不符或编造 |
| 2 | 大部分不符，只有少部分沾边 |
| 3 | 有符合的部分，也有不符或说得太满的地方 |
| 4 | 大体符合，只有少量出入 |
| 5 | 符合本人情况 |

1 和 5 用实验方案里的原话。2、3、4 是按两端补上的，试点前只改这三句文案，不改流程。

## 3. 抽样

模块 `mgx/study/knowledge_sample.py`。输入 run_id、participant_id、seed、data_root。`random.Random(seed)` 只用一次，下面每一步接着用它。先按 `knowledge_id` 升序排好再 `shuffle`，然后取前若干条。同一 Python 版本、同一个 seed、同一批库，结果相同。

正文用 `summary`。`strip` 之后为空的跳过。不读 `title`，也不读 `original_summary`（G11 若把改写后的正文放在 `summary`，打分看到的就是改写后的）。

### 排除

同一 `participant_id`、同一 `run_id` 的全部分问答 session（练习、情境提示、自由提问，不论是否已结束）里，`answer_shown.methods` 每个值的 `cited_knowledge_ids` 都排除。知识打分自己的日志不参与排除。id 转成字符串。排除名单排序后写入建场事件。

### pattern，12 条

只读 `graph.db` 的 `akb_knowledge`，`knowledge_type='pattern'`。`knowledge_json.source` 为 `stable`、`contextual`、`evolving` 的尽量各 4 条。某一类不足 4 条就全取，再从剩余里补，直到 12 条。

补足的固定顺序：`stable` 的剩余、`contextual` 的剩余、`evolving` 的剩余，然后是其他 `source`（含缺失；按 source 字符串升序，空字符串在最前）。每一类的剩余就是同一次 shuffle 的后半段，不再洗牌。其他 source 的 `subtype` 照写原字符串；缺失则为 null。

不足 12 条：不建场，400，错误文案「pattern 知识不足 12 条」。

### omniquery，12 条

只读 `baseline.db`。`knowledge_type='omniquery'`。`knowledge_json.memory_ids` 是照片 id 字符串，对应 `photo_info.photo_id`。同一张照片只计一次。`exif_time` 能解析才算：`YYYY-MM-DDTHH:MM:SS`、带小数秒、末尾 `Z`，或 EXIF 的 `YYYY:MM:DD HH:MM:SS`。解析不了的当没有时间。

一条知识一张有时间的照片都没有，就进入第五层「无时间」，不再整条丢掉。run `5ae021a8` 有 255/1068 张照片没有 EXIF 时间，561 条滑窗知识只涉及这些照片。把它们整层排除，而 pattern 不按有没有时间剔除，两边抽到的生活范围就不一样。无时间层把截图、没有 EXIF 的画面留在样本里。

有时间的全部知识按中位时间升序，时间相同再按 `knowledge_id`。偶数张时中位时间是中间两张的中点。然后按条数四等分，不是按时间值等宽。`n` 条分成 4 段，每段 `n // 4` 条，多出来的 `n % 4` 条依次分给第 1 段到第 `n % 4` 段。段可以是空的（有时间的知识少于 4 条时）。

五层的顺序固定为：第 1 到第 4 时间段，然后无时间。12 个名额按各层条数比例分配，用最大余数法：每层先取 `floor(12 × 该层条数 / 五层总条数)`，剩下的名额按余数从大到小各加 1。余数相同则层序在前的先拿。每层至少 0 条，没有「每段必拿 3 条」。

名额大于该层条数时，多出来的名额按同一套最大余数法分给仍有空位的层（权重仍用这些层原来的条数，不是剩余空位）。分完仍不足 12 条：不建场，400，「omniquery 知识不足 12 条」。这是研究者接口的文案。

`time_quartile`：有时间的为 1–4，1 最早；无时间层为字符串 `none`。pattern 仍为 null。CSV 里无时间层写 `none`，pattern 仍是空单元格。`sample.quartile_bounds` 五层都有，无时间层的 `quartile` 为 `none`，`start_time` 与 `end_time` 为 null，`size` 与 `selected` 照写。`omniquery_without_time` 仍是无时间层的条数。`sample.sampler` 为 `"v2"`。

洗牌顺序在 pattern 之后是：四个时间段、无时间层，每层先按 `knowledge_id` 排序再 shuffle，然后取该层名额。空层不消耗随机数。

v1 日志仍然只含四个时间段，`time_quartile` 是 1–4。fold 和 CSV 导出不看 `sampler`，旧日志照常读。新的回放遇到没有 `none` 的旧场，就只显示当时抽到的句子。

### 出示顺序

24 条合在一起再 shuffle 一次。`order` 从 1 到 24，就是参与者看到的顺序。参与者接口只用这个序号，不把 `knowledge_id` 发给参与者。

## 4. 人物

只从抽中的 pattern 原文里找人，omniquery 句子不增加命名卡片。显示替换则对 24 条都做，免得滑窗句子里万一出现同样的写法。

### 解析

从左到右、不重叠，优先匹配更长的一段：

1. `人物#A至#B` 或 `人物#A 至 #B`（`至` 两侧可以有空白）。`A <= B` 时展开为 A 到 B 的每个整数，否则只保留 A 和 B。
2. `人物#N` 后面接一串 `、#N`。例如 `人物#5、#6、#7`、`人物#4、#5、#6、#7`。
3. 单独的 `人物#N`。

括号里的说明留在原处，例如 `人物#1（伴侣/情侣）` 只替换 `人物#1`。没有「人物」前缀的 `#N` 不动。真实语料里有「至」这种范围，只处理顿号简写会把后半段留在句子里，所以范围一并展开。

命名卡片按编号从小到大，每个编号至多一张。`consolidated_entities` 里 `entity_type='person'` 且 `canonical_label` 正好是 `人物#N` 的聚类才算找到。`source_ids_json` 对上 `context_visual_units.source_id`（`unit_type='face'`）。没有聚类，或没有能裁的脸，不出示卡片，正文里仍按没起称呼替换。

### 代表人脸

每个照片先留脸框面积最大的一张（并列时 `unit_id` 较小）。再按面积从大到小、`photo_id`、`unit_id` 取前 4 张。不足 4 张就全给，可以是 1 张或 2 张。选择不使用 seed，只由库里的框决定，结果写进建场事件。

脸框是检测当时那张图上的像素，格式 `[x1, y1, x2, y2]`。检测读的是 `photos.jpeg_path`（没有则原图），InsightFace 不看 EXIF 方向。本规格的裁剪也只打开 `jpeg_path` 指向的文件，不旋转，不回退到可能尺寸不同的原图。文件不存在的单元不进入代表照。坐标先夹到图像内；夹完没有面积就丢掉。真实 run 里有少量框比 JPEG 大出约 1 像素，是检测浮点，夹紧即可。

外扩：边长的 0.4 倍加在四边。`pad = 0.4 * max(宽, 高)`，再夹到图像内。`mgx/media/face_crop.py` 的 `FACE_CROP_MARGIN = 0.4`。

接口 `GET /media/<run_id>/face/<unit_id>`，放在 `mgx/api/app.py` 的照片路由旁边。返回 JPEG。单元不存在、不是脸、没有框、没有文件，都是 404 `{"error": "face not found"}`。与照片接口一样，本地实验不做鉴权。

### 替换

建场时用空的称呼表算一版 `display_text` 写入日志。命名提交后再算一版，写入 `persons_named`。参与者之后看到的是后一版。fold 以日志里的文本为准，不重新解析。

称呼按编号对应。留空、缺省、纯空白都是没起称呼。整段 `summary` 一起数没起称呼的人（不按句号切开，避免上下句都写成「某位常出现的人」却不是同一个人）：

- 整段只有一个这样的编号：全部写成「某位常出现的人」。同一个人出现两次也一样，不加甲乙。
- 两个及以上：按在这段里第一次出现的顺序，写成「某位常出现的人（甲）」「（乙）」……天干用到「癸」。第 11 个起写成「某位常出现的人（11）」。

已经起了称呼的人不占甲乙。一段里多个人用顿号接上，范围里的「至」不再保留。

例子（称呼只给了人物#4 = 妈妈）：

| 原文 | 显示 |
| --- | --- |
| `人物#4、#5、#6常一起吃火锅` | `妈妈、某位常出现的人（甲）、某位常出现的人（乙）常一起吃火锅` |
| `人物#2常在周末出门` | `某位常出现的人常在周末出门` |
| `人物#4和人物#4都在` | `妈妈和妈妈都在` |
| `人物#5和人物#5都在` | `某位常出现的人和某位常出现的人都在` |
| `人物#20 至 #22也在` | `某位常出现的人（甲）、某位常出现的人（乙）、某位常出现的人（丙）也在` |
| `与人物#1（伴侣/情侣）同行`，#1 叫小李 | `与小李（伴侣/情侣）同行` |
| `人物#4常去公园。人物#5也去。` | `妈妈常去公园。某位常出现的人也去。` |

最后一行里未命名的只有 #5，所以不加甲乙。若 #4 也没起称呼，则是「某位常出现的人（甲）常去公园。某位常出现的人（乙）也去。」

称呼去掉两端空白，最长 16 个字符，不能含换行。超长 400「称呼过长」。命名只提交一次，再次提交 409。

## 5. 日志

只追加。每行 `seq`（从 1）、`ts`（UTC ISO，毫秒）、`type`。同一 session 一把锁，写完 `flush` 和 `fsync`。不重写文件。

### `session_created`

| 字段 | 含义 |
| --- | --- |
| `session_id` `participant_id` `run_id` `note` `seed` | 与问答相同。`note` 可为空字符串 |
| `phase` | 固定 `"knowledge"`。这是日志里的标记，不是问答 `phase` 枚举 |
| `rubric` | `{"fit": ...}`，第 2 节 |
| `environment` | 与问答相同的 `environment_snapshot` |
| `open_qa_session_ids` | 建场时该参与者、该 run 上未结束的问答 session，按 id 排序 |
| `excluded_knowledge_ids` | 第 3 节的排除名单，排序 |
| `sample.sampler` | `"v2"`。v1 日志保持原样，不回写 |
| `sample.omniquery_without_time` | 因没有可用照片时间而排除的条数（已先去掉空正文和被引用的） |
| `sample.pattern` | `[{subtype, pool, selected}]`，subtype 为 `stable`、`contextual`、`evolving`、`other`。`pool` 是排除之后的条数，`selected` 是进入 24 条的条数 |
| `sample.quartile_bounds` | `[{quartile, size, selected, start_time, end_time}]`。`size` 是该段在抽 3 条之前的条数。时间是该段第一条和最后一条的中位时间 |
| `sample.items` | 见下表，按 `order` |
| `persons` | 见下表，按 `p` |

`sample.items[]`：

| 字段 | 含义 |
| --- | --- |
| `knowledge_id` | 库里的 id |
| `source` | `pattern` 或 `omniquery` |
| `subtype` | pattern 的 `source`；不是三类则为原字符串或 null。omniquery 为 null |
| `time_quartile` | omniquery 有时间为 1–4，无时间为 `"none"`；pattern 为 null |
| `median_time` | omniquery 的中位时间，ISO；pattern 为 null |
| `original_text` | `summary` 原文 |
| `display_text` | 建场时、还没有称呼的显示文本 |
| `order` | 1–24 |

`persons[]`：

| 字段 | 含义 |
| --- | --- |
| `p` | 从 1 起，参与者接口只用它 |
| `cluster_id` | `consolidated_entities.id` |
| `canonical_label` | 如 `人物#4` |
| `number` | 4 |
| `faces` | `[{unit_id, photo_id, bbox}]`，bbox 为四个数。顺序就是出示顺序 |

### `session_started`

无其他字段。说明页点「开始」时写。已开始则不再写。

### `persons_named`

没有卡片时不写这个事件，fold 把 `named` 视为真。

| 字段 | 含义 |
| --- | --- |
| `persons` | `[{p, cluster_id, number, canonical_label, name}]`。`name` 为字符串或 null |
| `items` | `[{order, display_text}]`，24 条都在，是命名之后的显示文本 |

### `item_shown`

`order`。每次这条句子成为当前条时写，包括刷新后再次进入。用来算 `rate_ms`。

### `rating_changed`

`order`、`score`（1–5 的整数）。改上一题也是这一事件。提交之后不再接受。

### `ratings_submitted`

`scores`：`[{order, score, rate_ms, rated_at}]`，24 条按 order。`rated_at` 是该条最后一次 `rating_changed` 的 `ts`。`rate_ms` 见下。没有 `item_shown` 的条，`rate_ms` 为 null。

### `session_ended`

`by`：`participant` 或 `admin`。参与者完成时，先写 `ratings_submitted`，再写这一条。

### `rate_ms`

按事件时间把「这条正显示着」的区间加起来，单位毫秒。

- `item_shown` 关闭上一条的区间，并打开自己的。
- `ratings_submitted` 关闭当前区间，之后不再累计。
- 没有提交就 `session_ended` 时，在结束事件上关闭。
- 日志到末尾区间还开着（尚未提交也未结束），关到最后一条事件的 `ts`。

导出的 `rate_ms` 与 fold 用这一套，并与 `ratings_submitted.scores` 里写下的数字一致。提交事件的 `ts` 在写入前取好，fold 用同一个时间。

### fold

`mgx/study/knowledge_store.py` 的 `fold(events)` 是纯函数。不认识的 `type` 忽略。`ratings_submitted` 之后的 `rating_changed` 和 `item_shown` 忽略。

```
{
  session_id, participant_id, run_id, note, seed, phase, created_at,
  status: "created" | "started" | "ended",
  submitted: bool,
  ended_by: null | "participant" | "admin",
  named: bool,
  cursor: null | order,
  open_qa_session_ids: [...],
  persons: [{p, cluster_id, canonical_label, number, faces, name}],
  items: [{
    order, knowledge_id, source, subtype, time_quartile, median_time,
    original_text, display_text, score, rated_at, rate_ms
  }]
}
```

`named`：没有卡片，或已经有 `persons_named`。`display_text` 先用建场那一版，有 `persons_named` 则覆盖。`score` 没有打过是 null。

步骤：

| 条件 | step |
| --- | --- |
| `submitted` 或 `status == ended` | `done` |
| `status != started` | `intro` |
| 未 `named` | `naming` |
| 其余 | `rating` |

知识打分没有服务端长任务。进程重启不补事件，刷新后从日志恢复。

## 6. 参与者视图与单盲

`participant_view(state)` 只在 `naming` 时给 `persons`，只在 `rating` 时给 `items`。

```
{
  session_id, status, step, total, rated, submitted, cursor,
  persons: [{p, faces: ["/media/<run_id>/face/<unit_id>", ...]}],
  items: [{order, text, score}]
}
```

`cursor` 是最后一次有效的 `item_shown`，没有则是 1。`text` 是当前 `display_text`。`score` 未打为 null。

参与者用到的接口：`GET /api/study/rubric`，以及下面知识 session 的 view、start、names、shown、rating、submit。这些响应的 JSON 文本，以及 `web/study/knowledge.html`、`web/study/knowledge.js`，不得出现下列子串：

`pattern`、`omniquery`、`source`、`knowledge_type`、`subtype`、`graph`、`baseline`、`stable`、`contextual`、`evolving`、`knowledge_id`

不改写句子正文。断言用的测试句子不含这些子串。共用的 `web/style.css` 有字体名「Source Han Sans SC」，问答页本来就引用它，不在这次断言里。研究者用的列表、事件、log、CSV 含有来源和知识 id。

人脸图片不是 JSON。404 的文案是 `face not found`。

## 7. 接口

错误沿用问答蓝图：`ValueError` 400，`FileNotFoundError` 404，`FileExistsError` 与 `Conflict` 409。

参与者：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/study/knowledge/sessions/<id>/view` | 参与者视图 |
| POST | `/api/study/knowledge/sessions/<id>/start` | 写 `session_started`。已结束 409。已开始则直接返回视图 |
| POST | `/api/study/knowledge/sessions/<id>/names` | `{names: [{p, name}]}`。未开始、已记过、没有卡片、已结束，409。`name` 省略或 null 视为跳过。未提交的 `p` 视为跳过 |
| POST | `/api/study/knowledge/sessions/<id>/shown` | `{order}`。不在打分步骤 409。order 不存在 400 |
| POST | `/api/study/knowledge/sessions/<id>/rating` | `{order, score}`。score 必须是 1–5 的整数，布尔值不行。不在打分步骤 409 |
| POST | `/api/study/knowledge/sessions/<id>/submit` | 有句子没分 400。成功则写 `ratings_submitted` 和 `session_ended(by=participant)` |

研究者：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/study/knowledge/open-qa?run_id&participant_id` | `{open_qa_session_ids}`。缺参 400 |
| POST | `/api/study/knowledge/sessions` | `{run_id, participant_id, note?, seed?}`。201 `{session_id, open_qa_session_ids}`。run 未就绪、id 不合法、知识不足，400。`seed` 缺省则 `secrets.randbelow(2**31)`；传入则必须是 `[0, 2**31)` 的整数 |
| GET | `/api/study/knowledge/sessions` | 列表：id、参与者、run、status、step、total、rated、submitted、note、created_at |
| POST | `/api/study/knowledge/sessions/<id>/end` | `session_ended(by=admin)`。已结束 409 |
| GET | `/api/study/knowledge/sessions/<id>/events` | 全部事件 |
| GET | `/api/study/knowledge/sessions/<id>/log.jsonl` | 原始文件 |
| GET | `/api/study/knowledge/sessions/<id>/ratings.csv` | 这一场的打分表 |
| GET | `/media/<run_id>/face/<unit_id>` | 人脸 JPEG |

页面：`/study/k/<session_id>`。

问答的 `GET /api/study/sessions` 不列出知识 session。

## 8. 打分表

`knowledge_ratings.csv`，UTF-8 带 BOM。每一条已有分数的知识一行，未打分的不进表。按 `session_id`、`order` 排序。未提交的场次也导出已经打过的分。

列顺序：

`participant_id, session_id, run_id, order, knowledge_id, source, subtype, time_quartile, display_text, original_text, score, rate_ms, rated_at`

`source` 为 `pattern` 或 `omniquery`。`subtype`、`rate_ms` 没有则为空单元格。`time_quartile` 没有（pattern，或 v1 里未记）为空；无时间层为 `none`。`display_text` 是命名之后的那一版（还没命名则是建场那一版）。

## 9. 页面

`web/study/knowledge.html`、`web/study/knowledge.js`，样式加在 `web/study/study.css`。沿用 `web/style.css` 的颜色。不引用 marked。页面上不出现 run id、方法名，也没有通往控制台或回放的链接。

说明页：标题「这些句子符合你的情况吗」，指导语，刻度表，按钮「开始」。

命名页：说明「这些是句子里会提到的人。认得出就填一个称呼，认不出就留空。称呼只用来把句子读通顺。」每个聚类一组脸和输入框。按钮「开始打分」。

打分页：指导语留在句子上方。1–5 横排单选，悬停显示该分说明。未选时「下一条」不可用。第一条没有「上一条」。最后一条的按钮是「完成」。选择和翻页失败时顶部提示，不清空已选。

完成页：已提交写「已经记完。谢谢。」只被研究者结束、还没提交，写「这次打分已经结束。」

刷新按 view 的 `step` 和 `cursor` 恢复。进入打分页或换一条时发 `shown`。

控制台 `web/study/admin.html`、`admin.js` 增加「新建知识打分」和一张列表。每行有打开、结束（未结束时）、log.jsonl、ratings.csv。原有问答表格的列和链接不变。顶部的 zip 按钮仍是 `/api/study/export.zip`。另有「离线回放」卡片，按参与者下载问答回放和知识回放，见 `docs/superpowers/specs/2026-12-03-qa-replay-html-design.md` 第 8 节。

## 10. 文件

- 新增 `mgx/study/knowledge_sample.py`、`knowledge_text.py`、`knowledge_store.py`、`knowledge_view.py`、`knowledge_export.py`
- 新增 `mgx/media/face_crop.py`
- 新增 `web/study/knowledge.html`、`knowledge.js`
- 改 `mgx/study/rubric.py`、`mgx/study/export.py`（只给 zip 追加知识文件）、`mgx/api/study.py`、`mgx/api/app.py`（只加裁剪路由）、`web/study/admin.html`、`admin.js`、`study.css`、`.gitignore`
- 测试在 `tests/test_knowledge_*.py`、`tests/test_face_crop.py`，并改 `tests/test_study_export.py` 里 zip 文件名的断言

## 11. 测试

离线，`MGX_SKIP_EMBEDDING=1`，`tmp_path` 里建 `graph.db`、`baseline.db`、问答日志。不调用付费接口。

- pattern 配额与补足、空正文跳过、其他 source 只进补足
- 时间四等分的段长与边界；五层按条数比例分 12 个名额（最大余数，平局按层序）；无时间层进入样本且 `time_quartile` 为 `none`；名额大于层内条数时把多余名额分给仍有空位的层；偶数张的中位时间；照片 id 去重
- 排除该参与者、该 run 的 `cited_knowledge_ids`；别的参与者或别的 run 不排除
- 同一个 seed 两次结果相同；知识不足 12 条时报错
- 人物解析与替换：顿号简写、范围、括号保留、一个未命名不加甲乙、多个未命名按出现顺序、跨句号仍按整段编号
- 代表脸数量与裁剪框（外扩、夹紧、图像外）
- fold：说明、命名、打分、回看改分、提交、研究者结束、提交后的改分忽略；`rate_ms` 区间
- 接口 400、404、409；参与者响应与页面脚本的单盲断言
- CSV 列顺序、BOM、zip 里同时有问答日志、`ratings.csv`、知识日志、`knowledge_ratings.csv`
- 建一场知识打分之后，问答 session 的列表、fold、`questions` 行为不变；问答接口不接受 `phase=knowledge`
