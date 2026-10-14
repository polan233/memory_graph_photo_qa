# 照片入库

## Purpose

把一个目录里的照片变成一次 run：manifest、JPEG 缓存、EXIF 时间、GPS 与逆地理地址，写入 `run.db`。

## Components

- `scan_photos`（`mgx/photo_io/scan.py`）：枚举目录中的照片
- `create_run` / `load_manifest` / `run_dir`（`mgx/photo_io/manifest.py`）：分配 `run_id`，写 `run_manifest.json`
- `extract_photo_metadata`（`mgx/photo_io/exif_meta.py:190`）：时间与 GPS。HEIC 在 exifread 报 `NoParser: hdlr` 时用 pillow_heif + PIL 的 DateTime 标签和 GPS IFD
- `_address_from_gps`（`mgx/photo_io/exif_meta.py:174`）：WGS84 经 `reverse_geocode_wgs84` 逆地理，写入 `address_full`、最近 POI、`address_admin_json`。两级都没有结果时才记 warning
- `reverse_geocode_wgs84`（`mgx/photo_io/geocode.py`）：两级回退，第一个有结果的来源胜出，结果经 `canonical_admin` 规整成统一行政区字典（见下方「行政区字典」），`source`：`amap` | `reverse_geocode`
  1. 高德 `regeo_from_wgs84`（`mgx/photo_io/amap_regeo.py`）：`_out_of_china` 判定为境外的坐标直接返回 None，不发请求。网络异常、HTTP 429/5xx、限流 infocode（10004、10014、10019、10020、10021）按 1 s 起翻倍、单次最多 60 s、最多 10 次重试；其他 4xx、其他 infocode（如 10003 日配额、10001 无效 key）和 status 为 1 但没有省份的空结果都直接返回 None。重试耗尽也返回 None，不抛异常。HTTP 200 但响应体不是 JSON 时（`requests.JSONDecodeError` 是 `RequestException` 子类）按网络异常重试，JSON 不是对象则直接返回 None
  2. 离线 `reverse_geocode` 库（`offline_regeo`）：全球覆盖，只到城市级，名字是英文或罗马字（如京都岚山得到 province `Kyoto`、city `Kyōto Shi`、district `Arashiyama`、`formatted_address` 为 `Kyōto Shi, Kyoto, Arashiyama, Japan`）。映射：`country`=country，`province`=state，`city`=county 或 city，`district`=有 county 时取 city，其余键为空串。东京这类都会区 geonames 的 county 是区（如 `Shibuya-ku`），所以 `city` 会落到区一级。库首次调用会懒加载全局 KD-tree，单例没加锁，`rg.search` 在模块锁内调用，入库并发线程安全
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
  → 逆地理（有 GPS）：高德（AMAP_WEB_KEY，仅境内）→ 离线 reverse_geocode
  → run.db photos
```

无 GPS 时地址字段为空。有 GPS 时离线库总能给出城市级结果，所以 `address_admin_json` 基本都有，境外照片的地名是英文或罗马字，和高德的中文地名不在同一套命名里。

## 行政区字典

`mgx/photo_io/admin_schema.py` 定义一次，run.db 的 `address_admin_json`、节点 payload 的 `location.admin` 都是这一份，地点边、挖掘的地点维度、时段命名、证据、检索都按它算，不按来源分支。地名保留来源的语言，不翻译。

层级从粗到细：

| 层级 | 含义 | 键 |
| --- | --- | --- |
| country | 国家 | `country` |
| province | 一级行政区（省/直辖市、州、都道府県） | `province` |
| city | 二级行政区（地级市、county、市区） | `city` |
| district | 三级行政区（区县、locality） | `district`，编码 `adcode` |
| township | 乡镇街道 | `township`，编码 `towncode` |
| street | 路名 | `street` |
| place | 建筑/AOI/POI 名 | `building` > `aoi_name` > `poi_name` |

其余 `ADMIN_KEYS`（`formatted_address`、`citycode`、`street_number`、`neighborhood`、`business_area`、`aoi_id`）是明细字段，外加 `source`。

`canonical_admin(raw, source)`：所有 `ADMIN_KEYS` 都在，值是去空白的字符串，缺的填空串；未知键丢掉；写入 `source`；`country` 为空且来源是 `amap` 时填「中国」；`province` 为空而 `city` 有值时用 city 补 province，保证层级有根。

各来源到层级的映射：

- `amap`：`addressComponent` 原生字段（province/city/district/adcode/township/towncode/street/building/aoi/poi）。直辖市 city 为空时解析器用 province 补
- `reverse_geocode`：state → province，county → city（二级），最近居民点 city → 有 county 时作 district，否则作 city。没有编码、township、street、place

`admin_address_text` 给出整条地址文本：`formatted_address`，为空时按 country…place 非空层级用空格拼接。检索的 `address` 单元和挖掘证据的地址都用它。

## File Locations

- `mgx/photo_io/`
- `scripts/ingest_photos.py`
- 测试：`tests/test_scan_and_manifest.py`、`tests/test_exif_meta.py`、`tests/test_amap_regeo.py`、`tests/test_geocode.py`、`tests/test_admin_schema.py`

## Configuration

- `MGX_DEFAULT_PHOTO_DIR`，默认 `/Volumes/Dockcase 2t/long-photo`
- `MGX_DATA_ROOT`，默认 `data`
- `AMAP_WEB_KEY`、`AMAP_REGEO_RADIUS`
- `MGX_INGEST_CONCURRENCY`（默认 3）：EXIF/逆地理、JPEG、图片向量按照片并发的 worker 数，不读 `MGX_CONCURRENCY`。每张照片调一次高德逆地理，高德 key 的 QPS 上限通常很低，所以单独压低。`run.db` 仍在调用线程按 manifest 顺序写，见 `pipeline.md` 的「并发」

## Dependencies

高德模块 `mgx/photo_io/amap_regeo.py` 已在提交 `f362aa4` 中入库。离线回退用 `pyproject.toml` 里的 `reverse-geocode`（数据集随包附带，不联网）；工作区 `requirements.txt` 使用 `requests`。
