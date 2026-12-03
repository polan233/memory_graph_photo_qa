# 问答回放的离线单文件 HTML（G9）

日期：2026-12-03
状态：按此实现

依据 `research/IMPLEMENTATION_GAPS.md` 的 G9、`research/EXPERIMENT_PLAN.md` 第 7–8 节、`docs/superpowers/specs/2026-11-11-study-session-design.md`、`docs/superpowers/specs/2026-12-03-study-platform-fixes-design.md`。访谈时用参与者版帮参与者回忆具体是哪一题；研究者版用于对照日志。不改在线回放 `/study/replay/<session_id>`，不改参与者页、`mgx/study/store.py`、`mgx/study/export.py`、`mgx/study/view.py`。控制台增加按参与者下载的入口，见第 8 节。

## 目标

按参与者导出一个可以断网双击打开的 HTML。左侧是该参与者的题目，右侧按他当时看到的两栏重现回答、照片和打分。照片压成 JPEG 后以 base64 嵌在文件里，不请求 `/media/`。

同一套离线 HTML 外壳之后给知识回放复用：调用方提供数据、页面脚本和已经嵌好的照片，外壳负责把样式、Markdown 库和这些内容收成一个文件。

## 不做

- 不回放 `ui`、`rating_changed` 的中间过程，也不恢复当时有没有展开照片。每次点开一题都先只显示被引用的照片。
- 不嵌入两栏回答的 prompt、`raw_reply`、`plan_call`，也不嵌入 `ask_failed.error`。异常文本里会出现库文件名。
- 不改 session 日志，不写 `run.db`。
- 练习 session 默认不进文件。控制台导出同样默认不含练习，可以勾选「含练习」。

## 1. 照片从哪里读

与 `GET /media/<run_id>/photo/<id>` 使用同一条规则，不按文件名去扫 `cache/jpeg/`。入库时 JPEG 预览写在 run 的 `cache/jpeg/<内容哈希>.jpg`（`MGX_CACHE_ROOT` 设置时改到该根目录下），路径存在 `run.db` 的 `photos.jpeg_path`。原图路径在 `photos.path`。

`photo_path(run_id, photo_id, *, data_root)`：只读打开 `data/runs/<run_id>/run.db`（`file:...?mode=ro`，不调用 `connect_run_db`，避免导出时给库补列）。没有库、没有这一行，返回 `None`。否则取 `jpeg_path or path`：`jpeg_path` 非空就用它，不再试 `path`；文件不存在返回 `None`。

`embed_photos(items, *, data_root, thumb_edge=200, large_edge=720, quality=60, thumb_quality=55, large_keys=None)`：`items` 是 `(run_id, photo_id)`。同一对只处理一次。`photo_path` 为 `None` 的不出现在结果里。其余用 Pillow 打开，`ImageOps.exif_transpose` 后转 RGB，`thumbnail((edge, edge), LANCZOS)`，长边不超过目标，不放大小图。缩略图 JPEG 质量 55，大图质量 60。`quality` 只作用于大图。

`large_keys` 是需要大图的 `(run_id, photo_id)`。为 `None` 时每张都生成大图。传入集合时，不在集合里的照片只有 `thumb`，结果里不放 `large`。问答导出把至少在一栏 `cited` 为真的照片放进这个集合：同一张在任一栏被引用过就有大图，未被引用的只有缩略图。

返回：

```python
{"<run_id>:<photo_id>": {"thumb": "data:image/jpeg;base64,...", "large": "data:image/jpeg;base64,..."}}
```

没有大图时字典里没有 `large`。一个参与者可以有多个 run，照片 id 会重复，所以键带 `run_id`。知识回放若要嵌裁剪后人脸，可以自己准备同样形状的字典，不必走 `embed_photos`。

## 2. 离线 HTML 外壳

`mgx/study/offline_html.py`：

```python
def build_offline_html(
    *,
    title: str,
    data: dict,
    page_script: str,
    photos: dict[str, dict[str, str]],
    extra_script: str = "",
    extra_css: str = "",
) -> str:
```

一个 HTML 字符串，内联：

| 片段 | 来源 | 标记 |
| --- | --- | --- |
| 样式 | `web/style.css`、`web/study/study.css`、`extra_css` | 一个 `<style>` |
| Markdown | `web/vendor/marked-18.1.1.min.js`、`web/vendor/purify-3.4.17.min.js`、`web/markdown.js` | `id="vendor-marked"`、`id="vendor-purify"`、`id="mgx-markdown"` |
| 回放数据 | `data` | `<script type="application/json" id="replay-data">` |
| 照片 | `photos` | `<script type="application/json" id="replay-photos">` |
| 研究者附加脚本 | `extra_script`，空则不输出这个标签 | `id="replay-extra"` |
| 页面脚本 | `page_script` | `id="replay-page"`，放在最后 |

`body` 的 class 是 `participant qa-replay`，这样现有的回答、芯片、照片网格、灯箱样式直接生效。壳里只有导航 `#nav`、主区 `#main`、灯箱 `#lightbox`。标题用 `html.escape`。JSON 用 `ensure_ascii=False`，并把 `<` 写成 `\u003c`，避免回答正文里的 `</script>` 提前结束脚本。

## 3. 从 session 日志组数据

`mgx/study/qa_replay.py` 只调用 `store.list_session_ids`、`store.read_events`、`store.fold`。按 `session_created` 折出来的 `participant_id` 收集，不靠文件名前缀（`P1` 会撞上 `P10-...`）。没有这个参与者的任何 session 时，命令退出码 1，不写文件。

阶段顺序：情境提示（`prompt`）、自由提问（`free`）、练习（`practice`）、未标阶段（旧日志 `phase` 为 null）。其它值排在后面，标签用原字符串。组内 session 按 `created_at`、再按 `session_id`。没有题目的 session 不出现。`include_practice` 为假时丢掉 `phase == "practice"` 的 session；若因此一个题都没有，仍写出只有空列表的文件，退出码 0。

命令行另打印写出的路径、题数，以及因默认规则没写进文件的练习 session 数。页面上不放这句说明。

每题对应 fold 后的一个 turn。状态沿用 fold：`submitted`、`skipped`、`failed`、`asking`、`answered`。打分只用 `turn_submitted` 的 `ratings`，左右改写成 A/B，`preference` 的 `left`/`right`/`tie` 改写成 `A`/`B`/`tie`。跳过只用 `turn_skipped` 的 `reason` 与 `note`。

### 参与者版 `mode="participant"`

题目里只有他当时能看到的内容：

```json
{
  "participant_id": "P01",
  "groups": [
    {
      "phase": "prompt",
      "label": "情境提示",
      "sessions": [
        {
          "session_id": "P01-20261203-150100",
          "when": "2026-12-03 15:01",
          "run_id": "run1",
          "turns": [
            {
              "turn": 1,
              "question": "我在上海喝过咖啡吗",
              "status": "submitted",
              "panels": {
                "A": {
                  "answer": "喝过 [P1]",
                  "failed": false,
                  "knowledge_count": 1,
                  "photos": [
                    {"photo_id": 1, "time": "2024-03-01", "location": "上海市", "cited": true}
                  ]
                },
                "B": {"answer": "", "failed": true, "knowledge_count": 0, "photos": []}
              },
              "ratings": {
                "A": {"upa": 4, "upc": 3},
                "B": {"upa": 2, "upc": 5},
                "preference": "A",
                "comment": ""
              },
              "skip": null
            }
          ]
        }
      ]
    }
  ]
}
```

`when` 取 session id 末尾 `YYYYmmdd-HHMMSS`，格式 `YYYY-MM-DD HH:MM`。对不上时用 `created_at`。

`panels` 来自 `answer_shown.display` 的 `left`→A、`right`→B。照片只留 `photo_id`、`time`、`location`、`cited`，去掉 `url`。没有 `answer_shown`（还在问、整题失败）时 `panels` 为 null。`failed` 的栏回答为空，与参与者页一样不放异常文本。

`ratings` 未提交时为 null。`skip` 未跳过时为 null。

参与者版的键只有上面这些。不放方法名、`slots`、`plan`、检索来源、知识正文。

### 研究者版 `mode="researcher"`

在参与者版的同一结构上追加：

- 每栏 `method`：`slots.left` 给 A，`slots.right` 给 B。原样使用日志里的名字。
- 每张照片按 `photo_id` 对齐 `methods.<method>.photos`（同一 id 取第一张），加上 `expanded`（缺省 false）、`in_pool`（日志里没有这个键则为 null，不写成 false）、`via`（缺省 `[]`）、`matched_domains`（缺省 `{}`）。`via` 只留 `edge`、`from_photo_id`、`weight`。
- 每栏 `knowledge`：该栏知识列表，顺序不变，每条只有 `title`、`summary`、`knowledge_type`。空字符串补缺省。
- 每题 `plan`：`answer_shown.plan`，没有则为 null。

不追加 prompt、模型原文、耗时、`domain_hits`。显示照片仍以 `display` 为准，不把只存在于 `methods` 里的照片补进网格。

`mode` 不是 `participant` 或 `researcher` 时 `ValueError`。

## 4. 页面

脚本在 `web/study/qa_replay.js`，布局样式在 `web/study/qa_replay.css`。研究者附加脚本在 `web/study/qa_replay_researcher.js`，只在研究者版作为 `extra_script` 嵌入。参与者版没有 `replay-extra` 这段。

左侧按组列出题目。每项是题号、状态、问题原文。状态文字：已提交、已跳过、生成失败、未完成、未提交。点一项，右侧显示：

- 阶段、场次时间、题号和问题原文。
- 两栏，标题为「回答 A」「回答 B」。栏的 class 用现有的 `ask-panel`、`ask-answer`、`grid`、`cite`。
- 回答走页面里的 `renderAnswer`（marked + DOMPurify + `[P..]`/`[K..]` 芯片）。整栏 `failed` 时显示「回答生成失败」，不渲染回答正文。
- `[K..]` 保持灰色、不可点。`[P..]` 点开大图；若该照片当前不在网格里，先展开全部检索照片再高亮对应缩略图。
- 默认网格只含 `cited` 照片。存在未引用照片时显示按钮「查看全部检索照片」，展开后变为「只看引用的照片」。按钮上不写张数。
- 缩略图用 `thumb`。点开灯箱优先用 `large`；没有大图时用 `thumb` 放大显示，不设置空地址。两张都没有时不设置图片地址，图注仍在，并写「没有原图」。灯箱显示 `P<id>`、时间、地点，点击空白或 Esc 关闭。
- 下方是当时的打分：准确度（UPA）、完整性（UPC）、偏好（A 更好 / 差不多 / B 更好）、非空备注。跳过的题显示原因（问题打错了 / 与照片无关 / 系统出错 / 其他；不认识的代码原样显示）和非空补充说明。未提交则写「尚未提交评分」。

上下方向键在题目列表里移动，到头停止。焦点在输入框、文本框或下拉框时不拦截。换题时关闭灯箱。

研究者附加脚本在每栏标题后写上 `method`。`expanded` 为真的照片加上已有的 `expanded` 样式，并标「联想」、每条 `via`（`edge ← P<from_photo_id>`）、`in_pool` 为布尔时标「in_pool 是」或「in_pool 否」。`matched_domains` 非空时在该照片下写成 `域名 分数`。每栏一个默认收起的「知识」列表，序号从 1 起，对应 `[K1]`。每题一个默认收起的「拆解」，内容是 `plan` 的 JSON 文本。这些节点只用 `textContent`。

参与者版页面脚本不调用这些字段，也不出现下面单盲清单里的词。

## 5. 单盲断言的范围

参与者版里，下面四段不得出现这些子串（区分大小写，与 `tests/test_study_view.py` 的 `word in text` 相同）：

`graph`、`baseline`、`omniquery`、`knowledge_type`、`method`、`expanded`、`via`、`in_pool`、`matched_domains`

1. `#replay-data` 的 JSON 文本。
2. `#replay-page` 的脚本。
3. `#mgx-markdown`（本仓的 `web/markdown.js`）。
4. 去掉全部 `<style>` 与 `<script>` 之后剩下的 HTML 壳。

不扫描：

- `#vendor-marked`、`#vendor-purify`。DOMPurify 源码里有 `method`。
- `<style>`。`web/style.css` 有选择器 `.ask-panel figure.expanded`。
- `#replay-photos`。base64 字母会偶然拼出 `via`、`method` 这类短词。

构建器不改写问题、回答、备注、地点和跳过说明。测试夹具的这些原文不含上述子串，因此整段 JSON 可以断言。真实回答里若本来就有这些词，文件按日志原样保留。

## 6. 命令行

`scripts/export_study_replay.py`：

```text
--participant   必填
--mode          participant 或 researcher，必填
--include-practice
--out           默认 <data-root>/study_exports/<participant_id>-qa-<mode>.html
--data-root     默认 mgx.config.DATA_ROOT
```

`.gitignore` 增加 `data/study_exports/`。

照片 id 从导出数据里每题的 `panels` 收集，配上该 session 的 `run_id`，交给 `embed_photos`。至少一栏 `cited` 的照片才生成大图。

## 7. 测试

离线，`MGX_SKIP_EMBEDDING=1`。session 日志和 JPEG 都写在 `tmp_path`，不调用模型，不读 `data/study_sessions/`。

- 大图长边收到 720、缩略图收到 200，更小的图不放大；缩略图质量 55、大图质量 60。`jpeg_path` 有值就用它，文件缺失则结果里没有这张。未被引用的照片只有缩略图。
- 参与者版含情境提示与自由提问、A/B 打分和跳过原因，不含练习题，也不含方法字段。
- 参与者版按第 5 节的范围做单盲断言；整份 HTML 不含 `/media/`。
- 研究者版含方法名、`expanded`、`in_pool`（含 null）、`via`、`matched_domains`、知识三条字段和 `plan`；夹具里的 prompt 原文不出现。
- `--include-practice` 时练习题出现在「练习」组。
- `write_replay` 能把文件写到指定路径。
- 控制台接口：问答和知识各两种 mode 都是 200 附件；未知参与者 404「参与者不存在」；`mode` 非法 400。参与者版响应按第 5 节做单盲断言。200 的正文与 `write_replay` 写出的文件一致，且接口不创建 `study_exports/`。只有练习且 `include_practice=0` 时问答 404「没有可导出的场次」。

## 8. 控制台

研究者在 `/study/admin` 最下方的「离线回放」按参与者下载。参与者编号从已有的问答 session 和知识 session 汇总，按 `participant_id` 去重，再按字符串排序。没有场次时表里写「还没有场次」。

每一行两个入口：

- 问答回放：下拉「参与者版」「研究者版」，勾选「含练习」（默认不勾），按钮「问答回放」。
- 知识回放：同样的下拉，按钮「知识回放」。没有练习勾选。

点按钮请求下面的接口，浏览器把响应存成文件。失败时在这张卡片里显示返回的 `error`，不跳走。

```text
GET /api/study/participants/<participant_id>/replay/qa?mode=participant|researcher&include_practice=0|1
GET /api/study/participants/<participant_id>/replay/knowledge?mode=participant|researcher
```

接口直接返回 HTML 附件，不写 `data/study_exports/`。文件名与命令行默认相同：`<participant_id>-qa-<mode>.html`、`<participant_id>-knowledge-<mode>.html`。正文用各自的 `render_replay_html`，与 `write_replay` 写出的文件相同。命令行脚本保留，继续调用同一个 `write_replay`。

`mode` 缺省或不在这两个值里：400，`{"error": "mode 必须是 participant 或 researcher"}`。`include_practice` 只在问答接口读取，缺省 `0`；不是 `0` 或 `1`：400，`{"error": "include_practice 必须是 0 或 1"}`。

404 自己返回中文 `error`，不用 `session not found`：

- 问答和知识日志里都没有这个参与者：`参与者不存在`
- 人在，但这一类没有可导出的场次：`没有可导出的场次`。问答在去掉练习后一个题都没有，也算这一种。

只有练习、又没加 `--include-practice` 时，命令行仍写出空列表文件，退出码 0。同一个情况接口返回 404。
