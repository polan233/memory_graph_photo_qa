# 入库照片 embedding 去重设计

日期：2026-12-18

## 目标

后续新建 run 在信息提取前去重。按 manifest 顺序处理，每组连拍/视觉近重复只保留最早的代表照片；后续照片与任一已保留代表照片的视觉 embedding 余弦相似度 **≥ 0.9** 时视为重复。只有各组保留的代表照片进入 Memory Graph 和 OmniQuery baseline 的后续 pipeline。

## 用户决定与约束

- 已有 run 不重写，保持既有 pilot 数据与回放。
- 两条流水线使用同一组保留照片，避免方法差异来自输入集合不同。
- 不删除源图片。
- 没有 embedding 的照片无法比较，保留，避免模型失败时误删记忆。

## 方案

采用 `ingest_run` 内一次完成：沿用当前并发元数据、JPEG 和 embedding 计算，不增加第二次模型调用。计算完成后按 manifest 原顺序做贪心去重，再写数据库和过滤后的 manifest。

考虑过在 `create_run` 前独立去重，但它需要提前建立 JPEG/embedding 缓存并增加一次流程编排，未采用。只在 `run.db` 删照片也不采用，因为 baseline 和实验环境仍读取 manifest，必须同步过滤。

## 数据与审计

- `run.db`：只插入保留照片，保留原 photo id，id 可以不连续。
- `run_manifest.json`：`photos` 只含保留照片，`photo_count` 为保留数；新增 `deduplication`，记录阈值、原输入数、删除数和报告路径。
- `dedup.json`：记录阈值、embedding 模型、保留 id，以及每个重复项的 `photo_id`、`path`、`kept_photo_id`、`similarity`，便于复查。
- `ingest_run` 返回值增加 `duplicate_count`；CLI 在有重复时输出该数。
- manifest 更新使用临时文件替换，避免截断写。

去重只比较已保留照片，与参考预处理的贪心顺序一致。阈值比较使用 `>= 0.9`。

## 后续阶段

人脸、VLM、图谱构建、知识挖掘、OmniQuery baseline 和 Ask 都读取过滤后的 `run.db` / manifest，因此只处理首张照片。重复照片仅留在源目录和审计报告中。

## 测试与验收

1. 单元测试：0.9 边界、低于阈值保留、只与已保留照片比较、无 embedding 保留、重复项记录正确的首图与相似度。
2. 入库集成：fake embedding 下，`run.db` 与 manifest 只含首图；`dedup.json` 完整；无重复时现有行为不变。
3. 下游集成：baseline 能从过滤后的 manifest 和 `run.db` 建库，不出现缺失 photo id。
4. 回归：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`。
5. 用 yrdtest 已保存向量只读复算 0.9 的去重结果，验证实现与原贪心算法一致；不重写该 run。
6. 更新 `AGENTS.md`、photo-ingest wiki 和 ingest-to-graph trace，说明新行为与审计文件。
