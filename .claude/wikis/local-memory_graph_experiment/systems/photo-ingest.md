# 照片入库

## Purpose

把一个目录里的照片变成一次 run：manifest、JPEG 缓存、EXIF 时间、GPS 与逆地理地址，写入 `run.db`。

## Components

- `scan_photos`（`mgx/photo_io/scan.py`）：枚举目录中的照片
- `create_run` / `load_manifest` / `run_dir`（`mgx/photo_io/manifest.py`）：分配 `run_id`，写 `run_manifest.json`
- `extract_photo_metadata`（`mgx/photo_io/exif_meta.py:190`）：时间与 GPS。HEIC 在 exifread 报 `NoParser: hdlr` 时用 pillow_heif + PIL 的 DateTime 标签和 GPS IFD
- `_address_from_gps`（`mgx/photo_io/exif_meta.py:174`）：WGS84 经 `reverse_geocode_wgs84` 逆地理，写入 `address_full`、最近 POI、`address_admin_json`。三级都没有结果时才记 warning
- `reverse_geocode_wgs84`（`mgx/photo_io/geocode.py`）：三级回退，第一个有结果的来源胜出，返回的行政区字典与高德 `parse_regeocode_response` 同键（`ADMIN_KEYS`），外加 `source`：`amap` | `baidu` | `reverse_geocode`
  1. 高德 `regeo_from_wgs84`（`mgx/photo_io/amap_regeo.py`）：`_out_of_china` 判定为境外的坐标直接返回 None，不发请求。网络异常、HTTP 429/5xx、限流 infocode（10004、10014、10019、10020、10021）按 1 s 起翻倍、单次最多 60 s、最多 10 次重试；其他 4xx、其他 infocode（如 10003 日配额、10001 无效 key）和 status 为 1 但没有省份的空结果都直接返回 None。重试耗尽也返回 None，不抛异常。HTTP 200 但响应体不是 JSON 时（`requests.JSONDecodeError` 是 `RequestException` 子类）按网络异常重试，JSON 不是对象则直接返回 None
  2. 百度 `regeo_baidu`（`mgx/photo_io/baidu_regeo.py`），可选：没设 `BAIDU_AK` 就静默跳过。`reverse_geocoding/v3`，`coordtype=wgs84ll`（生产仓传的 bd09ll 是错的）。重试规则同高德：网络异常、HTTP 429/5xx、百度 status 1（服务内部错误）和 401（并发超限）重试；status 0 成功；其他 status（240 不支持境外坐标、302 日配额、1xx/2xx 参数或 key 错误）直接返回 None。`addressComponent` 的 country、province、city、district、town（→ `township`）、street、street_number 加 `formatted_address` 和第一个 POI 名映射过来，其余键为空串；省和市都为空则返回 None
  3. 离线 `reverse_geocode` 库（`offline_regeo`）：全球覆盖，只到城市级，名字是英文或罗马字（如京都岚山得到 province `Kyoto`、city `Kyōto Shi`、district `Arashiyama`、`formatted_address` 为 `Kyōto Shi, Kyoto, Arashiyama, Japan`）。映射：`country`=country，`province`=state，`city`=county 或 city，`district`=有 county 时取 city，其余键为空串。东京这类都会区 geonames 的 county 是区（如 `Shibuya-ku`），所以 `city` 会落到区一级。库首次调用会懒加载全局 KD-tree，单例没加锁，`rg.search` 在模块锁内调用，入库并发线程安全
- `embed_jpeg_path`（`mgx/photo_io/embedding.py`）：调用异常和 HTTP 429/5xx 按同样的 1 s 起翻倍、最多 60 s、最多 10 次重试；其他 4xx、200 但没有向量和重试耗尽都记 warning 返回 None（该照片没有向量，视觉边跳过它），不抛异常
- `connect_run_db` / `upsert_photo`（`mgx/photo_io/db.py`）：`photos` 表含 `jpeg_path`、`exif_time`、`address_full`、`address_nearest_poi`、`address_admin_json`、`gps_lat`、`gps_lon`

`NO_METADATA=1` 时 `extract_photo_metadata` 返回空字典。

## Data Flow

```
照片目录
  → scan_photos
  → create_run（run_manifest.json）
  → JPEG 缓存 cache/jpeg/
  → extract_photo_metadata（EXIF，失败则 PIL）
  → 逆地理（有 GPS）：高德（AMAP_WEB_KEY，仅境内）→ 百度（BAIDU_AK，可选）→ 离线 reverse_geocode
  → run.db photos
```

无 GPS 时地址字段为空。有 GPS 时离线库总能给出城市级结果，所以 `address_admin_json` 基本都有，境外照片的地名是英文或罗马字，和高德的中文地名不在同一套命名里。

## File Locations

- `mgx/photo_io/`
- `scripts/ingest_photos.py`
- 测试：`tests/test_scan_and_manifest.py`、`tests/test_exif_meta.py`、`tests/test_amap_regeo.py`、`tests/test_geocode.py`

## Configuration

- `MGX_DEFAULT_PHOTO_DIR`，默认 `/Volumes/Dockcase 2t/long-photo`
- `MGX_DATA_ROOT`，默认 `data`
- `AMAP_WEB_KEY`、`AMAP_REGEO_RADIUS`
- `BAIDU_AK`（可选）：百度逆地理，留空就跳过百度这一级
- `MGX_INGEST_CONCURRENCY`（默认 3）：EXIF/逆地理、JPEG、图片向量按照片并发的 worker 数，不读 `MGX_CONCURRENCY`。每张照片调一次高德逆地理，高德 key 的 QPS 上限通常很低，所以单独压低。`run.db` 仍在调用线程按 manifest 顺序写，见 `pipeline.md` 的「并发」

## Dependencies

高德模块 `mgx/photo_io/amap_regeo.py` 已在提交 `f362aa4` 中入库。离线回退用 `pyproject.toml` 里的 `reverse-geocode`（数据集随包附带，不联网）；工作区 `requirements.txt` 使用 `requests`。
