# Web API

## Purpose

给实验 UI 提供 run 列表、流水线、中间结果、图谱展开、知识、检索和照片问答。页面是 `web/` 下的静态文件，由 Flask 直接送出。

## API/Interface

`create_app`（`mgx/api/app.py:169`）：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/` | `web/index.html` |
| GET | `/api/health` | 健康检查 |
| GET/POST | `/api/runs` | 列表 / 从目录创建 run |
| GET | `/api/runs/<run_id>` | manifest 与状态 |
| POST | `/api/runs/<run_id>/pipeline` | 启动阶段 |
| GET | `/api/runs/<run_id>/progress` | `progress.json` |
| GET | `/api/runs/<run_id>/photos/<photo_id>/intermediate` | EXIF、VLM、人脸 |
| GET | `/api/runs/<run_id>/graph/stats` | 图统计 |
| GET | `/api/runs/<run_id>/graph/expand` | 邻域展开 |
| GET | `/api/runs/<run_id>/knowledge` | `akb_knowledge` |
| POST | `/api/runs/<run_id>/retrieve` | 自然语言检索 |
| POST | `/api/runs/<run_id>/ask` | 一次提问，图谱和 baseline 各答一栏。见 [照片问答](photo-qa.md) |
| GET | `/media/<run_id>/photo/<photo_id>` | JPEG |
| GET | `/api/config` | 默认照片目录等 |

页签：Dataset、Pipeline、Intermediates、Graph、Knowledge、Retrieve、Ask。默认 `python scripts/run_server.py --port 5050`。Ask 的回答由 `web/markdown.js` 渲染，脚本顺序是 marked、DOMPurify、`markdown.js`、`app.js`。

## File Locations

- `mgx/api/app.py`
- `web/index.html`、`web/app.js`、`web/markdown.js`、`web/style.css`、`web/vendor/`
- 测试：`tests/test_api_runs.py`、`tests/test_ask_api.py`

## Data Flow

知识页签读的是 `graph.db` 的 `akb_knowledge`（pattern 与图谱 baseline）。OmniQuery 的 `baseline.db` 没有单独页签，用 sqlite 查看。
