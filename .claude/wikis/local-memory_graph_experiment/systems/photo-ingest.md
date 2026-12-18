# 照片入库

## Purpose

把一个目录里的照片变成一次 run：manifest、JPEG 缓存、EXIF 时间、GPS 与逆地理地址，写入 `run.db`。

## Components

- `scan_photos`（`mgx/photo_io/scan.py`）：枚举目录中的照片
- `create_run` / `load_manifest` / `run_dir`（`mgx/photo_io/manifest.py`）：分配 `run_id`，写 `run_manifest.json`
- `extract_photo_metadata`（`mgx/photo_io/exif_meta.py:190`）：时间与 GPS。HEIC 在 exifread 报 `NoParser: hdlr` 时用 pillow_heif + PIL 的 DateTime 标签和 GPS IFD
- `_address_from_gps`（`mgx/photo_io/exif_meta.py:174`）：WGS84 经 `reverse_geocode_wgs84` 逆地理，写入 `address_full`、最近 POI、`address_admin_json`。两级都没有结果时才记 warning
- `reverse_geocode_wgs84`（`mgx/photo_io/geocode.py`）：两级回退，第一个有结果的来源胜出，结果经 `canonical_admin` 规整成统一行政区字典（见下方「行政区字典」），`source`：`amap` | `reverse_geocode`
  1. 高德 `regeo_from_wgs84`（`mgx/photo_io/amap_regeo.py`）：`_out_of_china` 判定为境外的坐标直接返回 None，不发请求。网络异常、HTTP 429/5xx、限流 infocode（10004、10014、10019、10020、10021）按 1 s 起翻倍、单次最多 60 s、累计最多等 60 s、最多 10 次重试；其他 4xx、其他 infocode（如 10003 日配额、10001 无效 key）和 status 为 1 但没有省份的空结果都直接返回 None。重试耗尽也返回 None，不抛异常。HTTP 200 但响应体不是 JSON 时（`requests.JSONDecodeError` 是 `RequestException` 子类）按网络异常重试，JSON 不是对象则直接返回 None
  2. 离线 `reverse_geocode` 库（`offline_regeo`）：全球覆盖，只到城市级，库里的名字是英文或罗马字（如京都岚山是 state `Kyoto`、county `Kyōto Shi`、city `Arashiyama`）。按高德直辖市口径（上海市/上海市/黄浦区）映射：`country`=country，`province`=state，`city`=county，`district` 为空（离线库没有区这一级），`township`=city（最近居民点），空的级保持空，其余键为空串。统一口径（与高德一致）：district 只放行政区划意义上的区，township 放最近居民点。唯一特例是东京都，按直辖市对待：state 去空白、转小写等于 `tokyo` 时 `city`=state、`district`=county（23 区和 `Hachiōji Shi` 这类都下市都在 county）。库里其他日本城市的 county 是市（`Osaka-shi`、`Yokohama Shi`、`Kyōto Shi`），city 是最近居民点（`Umeda`、`Kikuna`、`Arashiyama`）；上海 county 是 `Shanghai Municipality`，纽约 county 是 `New York County`、city 是 `Manhattan`，巴黎、首尔、奈良 county 为空。库首次调用会懒加载全局 KD-tree，单例没加锁，`rg.search` 在模块锁内调用，入库并发线程安全
- `localize_admin`（`mgx/photo_io/geo_names.py`）：只处理 `source='reverse_geocode'`，把 (country, province, city, district, township) 用一次文本模型调用（`TOPIC_TEXT_MODEL`，默认 `qwen3.8-max`）逐级翻成常用简体中文名，prompt 不调整层级，每个名字留在原字段上；罗马字原名与上一级相同的级（东京的 city=state）直接沿用上一级的译名，保证不同元组里同一个都道府县译名一致。结果缓存在 `(MGX_CACHE_ROOT 或 MGX_DATA_ROOT)/cache/geo_names_zh.json`（已 gitignore），跨 run 共用，键是 `v<GEO_NAMES_VERSION>|country|province|city|district|township`，改 prompt 或离线层级规则时把版本号加一，旧条目自然失效。线程锁只包住查缓存和写缓存（写时与文件当前内容合并，按进程号+线程号命名的临时文件替换，CLI 与 Flask 同时写不冲突），模型调用在锁外，同一元组并发未命中时可能各调一次；缓存文件损坏或读不了时记 warning、当空缓存，下次写入覆盖。回复必须五个键都是字符串，且每级「非空」与输入一致（输入空的级必须回空，输入有的级不能回空），否则算失败、不缓存。成功时五级名字换成中文，`formatted_address` 按高德风格无分隔拼接、与上一级同名的级跳过（如 `日本京都府京都市岚山`、`日本东京都文京区汤岛`），罗马字原名留在 `name_en`。缓存未命中且没有 `DASHSCOPE_API_KEY`、或模型调用失败时原样返回罗马字，不抛异常，也不缓存，下次入库会重试。高德结果不经过这一步
- 离线来源的局限：township 是 geonames 的最近居民点，上面几级跟着这个居民点走，不是真实区划，层级只是近似，够地点边用即可。东京以外没有区级，同市不同居民点只在 city 级相交；county 为空时 city 也为空，相似度比较时按 province 补
- `embed_jpeg_path`（`mgx/photo_io/embedding.py`）：调用异常和 HTTP 429/5xx 按同样的 1 s 起翻倍、单次最多 60 s、累计最多等 60 s、最多 10 次重试；其他 4xx、200 但没有向量和重试耗尽都记 warning 返回 None（该照片没有向量，视觉边跳过它），不抛异常
- `deduplicate_embeddings`（`mgx/photo_io/dedup.py`）：按 manifest 顺序与已保留代表图比较，视觉 embedding 余弦相似度 ≥0.9 的后续照片记为重复。每组连拍/近重复只保留最早的代表图；没有向量的照片保留
- `connect_run_db` / `upsert_photo`（`mgx/photo_io/db.py`）：`photos` 表含 `jpeg_path`、`exif_time`、`address_full`、`address_nearest_poi`、`address_admin_json`、`gps_lat`、`gps_lon`

`NO_METADATA=1` 时 `extract_photo_metadata` 返回空字典。

## Data Flow

```
照片目录
  → scan_photos
  → create_run（run_manifest.json）
  → JPEG 缓存 cache/jpeg/
  → extract_photo_metadata（EXIF，失败则 PIL）
  → 逆地理（有 GPS）：高德（AMAP_WEB_KEY，仅境内）→ 离线 reverse_geocode → localize_admin 译成中文
  → 视觉 embedding ≥0.9 近重复去重，同步过滤 manifest
  → run.db photos（仅保留代表图）
```

去重后的 manifest 只含保留照片，`photo_count` 为保留数，`deduplication` 记录阈值、原输入数、重复数和报告路径。`dedup.json` 记录每个重复照片对应的保留 id、路径与相似度。源图片不删除，已有 run 不自动迁移。

无 GPS 时地址字段为空。有 GPS 时离线库总能给出城市级结果，所以 `address_admin_json` 基本都有。离线地名译成简体中文后和高德用同一种语言、同一套层级，境内外照片在地点边、挖掘维度、时段命名、证据和检索里按同样的方式比较；只有翻译失败的照片保留罗马字。

## 行政区字典

`mgx/photo_io/admin_schema.py` 定义一次，run.db 的 `address_admin_json`、节点 payload 的 `location.admin` 都是这一份，地点边、挖掘的地点维度、时段命名、证据、检索都按它算，不按来源分支。地名统一是简体中文：高德原生中文，离线结果由 `localize_admin` 翻译（失败时保留罗马字）。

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

其余 `ADMIN_KEYS`（`formatted_address`、`citycode`、`street_number`、`neighborhood`、`business_area`、`aoi_id`）是明细字段，外加 `source`。可选嵌套字段 `name_en`：`{country, province, city, district, township}`，离线来源的罗马字原名，只在翻译成功时出现。

`canonical_admin(raw, source)`：所有 `ADMIN_KEYS` 都在，值是去空白的字符串，缺的填空串；未知键丢掉（`name_en` 保留，只留五个层级键）；写入 `source`；`country` 为空且来源是 `amap` 时填「中国」；`province` 为空而 `city` 有值时用 city 补 province，保证层级有根。

各来源到层级的映射：

- `amap`：`addressComponent` 原生字段（province/city/district/adcode/township/towncode/street/building/aoi/poi）。直辖市 city 为空时解析器用 province 补
- `reverse_geocode`：country → country，state → province，county → city，district 空，最近居民点 city → township，空的级保持空。唯一特例（直辖市类比）：state 为 Tokyo 时 city = state、district = county（区或都下市）。之后经 `localize_admin` 逐级译成中文（不调整层级），再过一次 `canonical_admin`。没有编码、street、place

`admin_address_text` 给出整条地址文本：`formatted_address`，为空时按 country…place 非空层级用空格拼接。检索的 `address` 单元和挖掘证据的地址都用它。

## File Locations

- `mgx/photo_io/`
- `scripts/ingest_photos.py`
- 测试：`tests/test_scan_and_manifest.py`、`tests/test_exif_meta.py`、`tests/test_amap_regeo.py`、`tests/test_geocode.py`、`tests/test_geo_names.py`、`tests/test_admin_schema.py`

## Configuration

- `MGX_DEFAULT_PHOTO_DIR`，默认 `/Volumes/Dockcase 2t/long-photo`
- `MGX_DATA_ROOT`，默认 `data`
- `AMAP_WEB_KEY`、`AMAP_REGEO_RADIUS`
- `MGX_INGEST_CONCURRENCY`（默认 3）：EXIF/逆地理、JPEG、图片向量按照片并发的 worker 数，不读 `MGX_CONCURRENCY`。每张照片调一次高德逆地理，高德 key 的 QPS 上限通常很低，所以单独压低。`run.db` 仍在调用线程按 manifest 顺序写，见 `pipeline.md` 的「并发」

## Dependencies

高德模块 `mgx/photo_io/amap_regeo.py` 已在提交 `f362aa4` 中入库。离线回退用 `pyproject.toml` 里的 `reverse-geocode`（数据集随包附带，不联网）；工作区 `requirements.txt` 使用 `requests`。
