# 照片入库

## Purpose

把一个目录里的照片变成一次 run：manifest、JPEG 缓存、EXIF 时间、GPS 与高德地址，写入 `run.db`。

## Components

- `scan_photos`（`mgx/photo_io/scan.py`）：枚举目录中的照片
- `create_run` / `load_manifest` / `run_dir`（`mgx/photo_io/manifest.py`）：分配 `run_id`，写 `run_manifest.json`
- `extract_photo_metadata`（`mgx/photo_io/exif_meta.py:189`）：时间与 GPS。HEIC 在 exifread 报 `NoParser: hdlr` 时用 pillow_heif + PIL 的 DateTime 标签和 GPS IFD
- `_address_from_gps`（`mgx/photo_io/exif_meta.py:174`）：WGS84 经 `regeo_from_wgs84` 调高德，写入 `address_full`、最近 POI、`address_admin_json`
- `connect_run_db` / `upsert_photo`（`mgx/photo_io/db.py`）：`photos` 表含 `jpeg_path`、`exif_time`、`address_full`、`address_nearest_poi`、`address_admin_json`、`gps_lat`、`gps_lon`

`NO_METADATA=1` 时 `extract_photo_metadata` 返回空字典。

## Data Flow

```
照片目录
  → scan_photos
  → create_run（run_manifest.json）
  → JPEG 缓存 cache/jpeg/
  → extract_photo_metadata（EXIF，失败则 PIL）
  → 高德 regeo（有 GPS 且 AMAP_WEB_KEY 可用）
  → run.db photos
```

无 GPS 或逆地理失败时仍保留经纬度字符串（若已解析），地址字段可能为空。

## File Locations

- `mgx/photo_io/`
- `scripts/ingest_photos.py`
- 测试：`tests/test_scan_and_manifest.py`、`tests/test_exif_meta.py`、`tests/test_amap_regeo.py`（后者在工作区，随高德改动一起未提交）

## Configuration

- `MGX_DEFAULT_PHOTO_DIR`，默认 `/Volumes/Dockcase 2t/long-photo`
- `MGX_DATA_ROOT`，默认 `data`
- `AMAP_WEB_KEY`、`AMAP_REGEO_RADIUS`
- `MGX_INGEST_CONCURRENCY`（默认 3）：EXIF/高德、JPEG、图片向量按照片并发的 worker 数，不读 `MGX_CONCURRENCY`。每张照片调一次高德逆地理，高德 key 的 QPS 上限通常很低，所以单独压低。`run.db` 仍在调用线程按 manifest 顺序写，见 `pipeline.md` 的「并发」

## Dependencies

高德模块 `mgx/photo_io/amap_regeo.py` 在工作区，HEAD `a28ba16` 尚未包含它。`pyproject.toml` 仍列出 `reverse-geocode`；工作区 `requirements.txt` 使用 `requests`。
