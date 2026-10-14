# 人脸检测

## Purpose

给构图的 `person_edge` 提供人脸框和 embedding。检测在流水线的 `face_detect` 阶段，聚类在挖掘的 consolidation。

## Interface

- `run_face_detect`（`mgx/pipeline/phases_face_vlm.py:33`）：读 JPEG，写 `cache/faces/<photo_id>.json`，并写入 `run.db` 的 `faces`
- `mgx/media/face.py`：InsightFace 调用
- `sync_face_units` 与 `mgx/mining/consolidation/face_clustering.py`：挖掘前把人脸收成可聚类单元

`person_edge` 只用带 embedding 的脸，余弦低于 0.5 不建边。

## File Locations

- `mgx/media/face.py`
- `mgx/pipeline/phases_face_vlm.py`
- `mgx/mining/face_units.py`
- `mgx/mining/consolidation/face_clustering.py`
- 测试：`tests/test_face_phase_unit.py`
