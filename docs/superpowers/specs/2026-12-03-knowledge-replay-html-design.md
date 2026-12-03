# 知识回放的离线单文件 HTML（G10）

日期：2026-12-03
状态：按此实现

依据 `research/IMPLEMENTATION_GAPS.md` 的 G10、`research/EXPERIMENT_PLAN.md` 第 8 节、`docs/superpowers/specs/2026-12-03-knowledge-rating-design.md`、`docs/superpowers/specs/2026-12-03-qa-replay-html-design.md`。访谈时用参与者版看当时打过的句子；研究者版用于对照日志。

## 目标

按参与者导出一个可以断网双击打开的 HTML。按当时的出示顺序列出知识句子（命名替换后的显示文本）、最终分数和用时。顶部是这场起过的称呼和裁剪后的人脸。人脸用 `mgx/media/face_crop.py` 生成，以 base64 JPEG 嵌进文件，不请求 `/media/`。

外壳复用 `mgx/study/offline_html.py` 的 `build_offline_html`。照片字典的形状与问答回放相同：`{"<run_id>:<unit_id>": {"thumb", "large"}}`。人脸已经是裁剪结果，再压到长边 200、JPEG 质量 60，不放大小图。thumb 与 large 用这一张。

## 不做

- 不改 `mgx/study/qa_replay.py` 的行为，也不改它的测试。
- 不改在线打分页 `/study/k/<session_id>`。
- 不回放 `rating_changed` 的中间分数，只显示 fold 后的最终分数。
- 不改写句子。v1 日志没有无时间层，照当时抽到的句子显示。

## 1. 收集哪些场

`mgx/study/knowledge_replay.py` 只读 `knowledge_store.list_session_ids` 和 `read_events` / `fold`。按 `participant_id` 匹配，不靠文件名前缀。一个参与者的多场都导出，按 `created_at`、再按 `session_id` 排序。没有这场参与者的知识日志时，命令退出码 1，不写文件。

`when` 与问答回放相同：session id 末尾 `YYYYmmdd-HHMMSS` 写成 `YYYY-MM-DD HH:MM`，对不上则用 `created_at`。

## 2. 数据

### 参与者版 `mode="participant"`

```json
{
  "participant_id": "P01",
  "sessions": [
    {
      "session_id": "P01-20261203-150000",
      "when": "2026-12-03 15:00",
      "persons": [
        {"name": "妈妈", "faces": ["run1:7"]}
      ],
      "items": [
        {"order": 1, "text": "妈妈常在周末出门", "score": 5, "rate_ms": 12000}
      ]
    }
  ]
}
```

`name` 没起称呼时为 null。`faces` 是嵌图字典的键；裁剪失败的脸不放进列表。`text` 是 fold 后的 `display_text`。`score`、`rate_ms` 未打分为 null。items 按 `order`。

参与者版的键只有这些。不放 `knowledge_id`、`source`、`subtype`、`time_quartile`、原文、聚类编号。

### 研究者版 `mode="researcher"`

在同一结构上追加：

- 顶层 `means`：该参与者全部已打分句子按 `source` 的平均分。`[{"source": "pattern", "label": "记忆图谱", "mean": 4.25, "count": 12}, {"source": "omniquery", "label": "滑窗", "mean": 3.5, "count": 12}]`。没有分数的来源不出现。均值四舍五入到两位小数。
- 每个人物追加 `number`、`canonical_label`。
- 每条追加 `source`、`subtype`、`layer`（即 `time_quartile`，无时间层为 `"none"`，pattern 为 null）、`knowledge_id`、`original_text`。
- 页面上的类型用中文：`stable` 频率、`contextual` 条件、`evolving` 演变、`omniquery` 这一来源显示 OmniQuery。其它 subtype 原样。时间层 1–4 显示「第 N 段」，`none` 显示「无时间」，空显示「—」。

`mode` 不是这两个值时 `ValueError`。

## 3. 页面

`web/study/knowledge_replay.js` 是两种模式共用的页面脚本。`web/study/knowledge_replay.css` 作 `extra_css`。研究者附加脚本 `web/study/knowledge_replay_researcher.js` 只在研究者版作为 `extra_script`。

左侧列出各场的时间。右侧：

- 这场的人物：称呼（没起则写「未起称呼」）和人脸。点人脸开灯箱，优先用 `large`，没有则用 `thumb`；两张都没有时不放地址。点击空白或 Esc 关闭。
- 按出示顺序的句子、分数、用时（毫秒换成秒，一位小数；没有用时写「—」）。未打分写「未打分」。

页面脚本画完一场后，若存在 `window.annotateKnowledge`，把当前场的数据和主区节点传给它。研究者脚本用这个钩子补来源、类型、时间层、知识 id、原文，以及顶部的各来源平均分。只用 `textContent`。

左右方向键切换场次。

## 4. 单盲

参与者版与 G5 同一份禁止子串，区分大小写：

`pattern`、`omniquery`、`source`、`knowledge_type`、`subtype`、`graph`、`baseline`、`stable`、`contextual`、`evolving`、`knowledge_id`

扫描：

1. `#replay-data` 的 JSON 文本。
2. `#replay-page` 的脚本（本仓的 `knowledge_replay.js`）。
3. 去掉全部 `<style>` 与 `<script>` 之后的 HTML 壳。

不扫描 `#vendor-marked`、`#vendor-purify`、`#mgx-markdown` 以外的第三方库；`#mgx-markdown` 随外壳带上，但知识页不调用它。与问答回放一样，不扫描 `<style>`（含 `web/style.css`）和 `#replay-photos`（base64 会偶然拼出短词）。不扫描 `#replay-extra`，因为参与者版没有这一段。

构建器不改写句子和称呼。测试夹具的原文不含上述子串。

## 5. 命令行

`scripts/export_study_replay.py` 增加 `--kind qa|knowledge`，默认 `qa`。默认路径：

- qa：`<data-root>/study_exports/<participant_id>-qa-<mode>.html`（不变）
- knowledge：`<data-root>/study_exports/<participant_id>-knowledge-<mode>.html`

`--include-practice` 只对 qa 生效。`--out` 仍可覆盖路径。

## 6. 测试

离线，`MGX_SKIP_EMBEDDING=1`，日志和 JPEG 在 `tmp_path`。

- 两种模式的字段：参与者版没有来源和知识 id；研究者版有来源、类型、层、原文和平均分。
- 参与者版单盲断言，且全文没有 `/media/`。
- 多场按建场时间排序。
- 人脸嵌成 `data:image/jpeg;base64`，长边不超过 200。
- 已有问答回放测试保持通过。
- 控制台知识回放接口两种 mode 为 200；未知参与者 404「参与者不存在」；只有问答、没有知识场时 404「没有可导出的场次」；`mode` 非法 400。参与者版按第 4 节做单盲断言。200 的正文与 `write_replay` 写出的文件一致。

## 7. 控制台

与问答回放共用 `/study/admin` 的「离线回放」卡片，见 `docs/superpowers/specs/2026-12-03-qa-replay-html-design.md` 第 8 节。知识这一列只有模式下拉和「知识回放」按钮。

```text
GET /api/study/participants/<participant_id>/replay/knowledge?mode=participant|researcher
```

附件名 `<participant_id>-knowledge-<mode>.html`。不写 `data/study_exports/`。`include_practice` 不读取。没有这个人的知识场、但问答日志里有他：404「没有可导出的场次」。两边都没有：404「参与者不存在」。`mode` 非法 400，文案与问答回放相同。
