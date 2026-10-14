# 自然语言检索

## Purpose

从一次 run 的记忆图谱取出照片，供 UI Retrieve 页签或脚本冒烟。

## Steps

1. 该 run 已经有 `graph.db` 和 memory 节点。没有图就没有候选。
2. `python scripts/retrieve_smoke.py --run-id <run_id>`，或 `POST /api/runs/<run_id>/retrieve`，body 里是查询文本。
3. `retrieve_photos_by_nl` 加载 memory 节点，做时间结构命中，并用 `embed_texts` 做域向量，再 `cross_select_photos`。
4. 返回 photo id。页面再用 `/media/<run_id>/photo/<photo_id>` 显示 JPEG。

离线测试设 `MGX_SKIP_EMBEDDING=1`，向量是假的，只能验证接线，不能当作语义质量。

## Files

- `mgx/retrieve/nl.py`
- `scripts/retrieve_smoke.py`
- `mgx/api/app.py` 的 retrieve 路由（约 299 行）
