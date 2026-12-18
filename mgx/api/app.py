"""Lightweight Flask API for the memory graph experiment UI."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_file, send_from_directory

from mgx.api.study import study_bp
from mgx.ask.service import ask
from mgx.config import DATA_ROOT, DEFAULT_PHOTO_DIR, PUBLIC_PREFIX
from mgx.media.face_crop import face_jpeg_bytes
from mgx.media.thumbs import thumb_path
from mgx.graph.viz import expand_graph, graph_stats
from mgx.photo_io.db import connect_run_db
from mgx.photo_io.manifest import create_run, load_manifest, run_dir, runs_root
from mgx.photo_io.scan import scan_photos
from mgx.pipeline.runner import is_running, read_progress, start_pipeline
from mgx.pipeline.timings import load_timings
from mgx.retrieve.nl import retrieve_photos_by_nl

WEB_DIR = Path(__file__).resolve().parents[2] / "web"


def _cache_base(run_id: str, data_root: Path) -> Path:
    from mgx.config import CACHE_ROOT_PATH

    if CACHE_ROOT_PATH is not None:
        return CACHE_ROOT_PATH / run_id
    return run_dir(run_id, data_root=data_root)


def list_runs(data_root: Path) -> list[dict[str, Any]]:
    root = runs_root(data_root)
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        manifest_file = child / "run_manifest.json"
        if not manifest_file.is_file():
            continue
        m = json.loads(manifest_file.read_text(encoding="utf-8"))
        progress = read_progress(child.name, data_root=data_root)
        out.append(
            {
                "run_id": m.get("run_id", child.name),
                "photo_count": m.get("photo_count", 0),
                "created_at": m.get("created_at"),
                "status": progress.get("phase") or "idle",
            }
        )
    return out


def _run_status(run_id: str, data_root: Path) -> str:
    if is_running(run_id):
        return "running"
    progress = read_progress(run_id, data_root=data_root)
    return str(progress.get("phase") or "idle")


def _photo_row(run_id: str, photo_id: int, data_root: Path):
    db_path = run_dir(run_id, data_root=data_root) / "run.db"
    if not db_path.is_file():
        return None
    conn = connect_run_db(db_path)
    try:
        return conn.execute("SELECT * FROM photos WHERE id=?", (int(photo_id),)).fetchone()
    finally:
        conn.close()


def _load_json_if_exists(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _table_count(conn: sqlite3.Connection, table: str) -> int:
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] if found else 0


def _current_error(record: dict | None, artifacts: list[Path]) -> bool:
    if not record or record["result"] != "error":
        return False
    ended_at = datetime.fromisoformat(record["ended_at"]).timestamp()
    modified = [path.stat().st_mtime for path in artifacts if path.is_file()]
    return not modified or max(modified) <= ended_at


def preparation_status(run_id: str, *, data_root: Path) -> dict[str, Any]:
    base = run_dir(run_id, data_root=data_root)
    records = load_timings(run_id, data_root=data_root)
    latest = {
        phase: next((r for r in reversed(records) if r["phase"] == phase), None)
        for phase in ("omniquery_baseline", "ask_index")
    }
    baseline_path = base / "baseline.db"
    baseline = {
        "status": "pending", "photo_info": 0, "composite_contexts": 0, "knowledge": 0,
        "progress": _load_json_if_exists(base / "reports" / "omniquery_progress.json"),
    }
    baseline_meta = 0
    if baseline_path.is_file():
        conn = sqlite3.connect(f"file:{baseline_path}?mode=ro", uri=True)
        try:
            baseline.update({
                "photo_info": _table_count(conn, "photo_info"),
                "composite_contexts": _table_count(conn, "composite_contexts"),
                "knowledge": _table_count(conn, "akb_knowledge"),
            })
            baseline_meta = _table_count(conn, "baseline_meta")
        finally:
            conn.close()
        baseline["status"] = "done" if baseline_meta else "running"
    if _current_error(latest["omniquery_baseline"], [baseline_path]):
        baseline["status"] = "error"

    matrix_paths = list((base / "ask_matrices").glob("*.npz"))
    ask = {
        "status": "pending", "graph_knowledge_embeddings": 0,
        "baseline_knowledge_embeddings": 0, "baseline_field_embeddings": 0,
        "matrices": len(matrix_paths),
    }
    graph_path = base / "graph.db"
    if graph_path.is_file():
        conn = sqlite3.connect(f"file:{graph_path}?mode=ro", uri=True)
        try:
            ask["graph_knowledge_embeddings"] = _table_count(conn, "knowledge_embeddings")
        finally:
            conn.close()
    if baseline_path.is_file():
        conn = sqlite3.connect(f"file:{baseline_path}?mode=ro", uri=True)
        try:
            ask["baseline_knowledge_embeddings"] = _table_count(conn, "knowledge_embeddings")
            ask["baseline_field_embeddings"] = _table_count(conn, "photo_field_embeddings")
        finally:
            conn.close()
    if _current_error(latest["ask_index"], [graph_path, baseline_path, *matrix_paths]):
        ask["status"] = "error"
    elif latest["ask_index"] and latest["ask_index"]["result"] == "ok":
        ask["status"] = "done"
    elif any((ask["graph_knowledge_embeddings"], ask["baseline_knowledge_embeddings"], ask["baseline_field_embeddings"], ask["matrices"])):
        ask["status"] = "running"

    if "error" in (baseline["status"], ask["status"]):
        status = "error"
    elif ask["status"] == "done":
        status = "ready"
    elif "running" in (baseline["status"], ask["status"]):
        status = "running"
    else:
        status = "waiting"
    errors = {}
    if baseline["status"] == "error":
        errors["omniquery_baseline"] = latest["omniquery_baseline"]["error"]
    if ask["status"] == "error":
        errors["ask_index"] = latest["ask_index"]["error"]
    return {
        "run_id": run_id, "status": status, "baseline": baseline, "ask": ask,
        "errors": errors, "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def intermediate_for_photo(run_id: str, photo_id: int, data_root: Path) -> dict[str, Any]:
    row = _photo_row(run_id, photo_id, data_root)
    cache = _cache_base(run_id, data_root) / "cache"
    vlm = _load_json_if_exists(cache / "vlm" / f"{photo_id}.json")
    faces_file = _load_json_if_exists(cache / "faces" / f"{photo_id}.json")
    faces: list[Any] = []
    if faces_file and isinstance(faces_file, dict):
        faces = faces_file.get("faces") or []
    elif row is not None:
        conn = connect_run_db(run_dir(run_id, data_root=data_root) / "run.db")
        try:
            face_rows = conn.execute(
                "SELECT id, bbox_json, score FROM faces WHERE photo_id=? ORDER BY id",
                (int(photo_id),),
            ).fetchall()
            faces = [
                {
                    "id": r["id"],
                    "bbox": json.loads(r["bbox_json"]),
                    "score": r["score"],
                }
                for r in face_rows
            ]
        finally:
            conn.close()

    exif = None
    if row is not None:
        exif = {
            "path": row["path"],
            "jpeg_path": row["jpeg_path"],
            "exif_time": row["exif_time"],
            "address_full": row["address_full"],
            "address_nearest_poi": row["address_nearest_poi"],
            "address_admin_json": row["address_admin_json"] if "address_admin_json" in row.keys() else None,
            "gps_lat": row["gps_lat"] if "gps_lat" in row.keys() else None,
            "gps_lon": row["gps_lon"] if "gps_lon" in row.keys() else None,
        }
    return {
        "run_id": run_id,
        "photo_id": int(photo_id),
        "exif": exif,
        "vlm": vlm,
        "faces": faces,
    }


def list_knowledge(
    run_id: str,
    *,
    data_root: Path,
    knowledge_type: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    graph_path = run_dir(run_id, data_root=data_root) / "graph.db"
    if not graph_path.is_file():
        return {"run_id": run_id, "items": []}
    from mgx.graph.schema import connect_graph_db

    conn = connect_graph_db(graph_path)
    try:
        sql = (
            "SELECT id, knowledge_type, title, summary, knowledge_json, confidence, created_at "
            "FROM akb_knowledge"
        )
        params: list[Any] = []
        if knowledge_type:
            sql += " WHERE knowledge_type=?"
            params.append(knowledge_type)
        sql += " ORDER BY created_at DESC"
        rows = conn.execute(sql, params).fetchall()
        items = []
        for r in rows:
            kj = json.loads(r["knowledge_json"] or "{}")
            if source and str(kj.get("source") or "") != source:
                continue
            items.append(
                {
                    "id": r["id"],
                    "knowledge_type": r["knowledge_type"],
                    "title": r["title"],
                    "summary": r["summary"],
                    "confidence": r["confidence"],
                    "source": kj.get("source"),
                    "knowledge_json": kj,
                    "created_at": r["created_at"],
                }
            )
    finally:
        conn.close()
    return {"run_id": run_id, "items": items}


class _PrefixMiddleware:
    """Strip MGX_PUBLIC_PREFIX from PATH_INFO so Flask routes stay root-relative."""

    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix.rstrip("/")

    def __call__(self, environ, start_response):
        if not self.prefix:
            return self.app(environ, start_response)
        path = environ.get("PATH_INFO", "")
        if path == self.prefix or path.startswith(self.prefix + "/"):
            environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + self.prefix
            environ["PATH_INFO"] = path[len(self.prefix) :] or "/"
        return self.app(environ, start_response)


def create_app(*, data_root: Path | None = None) -> Flask:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    app = Flask(__name__, static_folder=None)
    app.config["MGX_DATA_ROOT"] = root
    if PUBLIC_PREFIX:
        app.wsgi_app = _PrefixMiddleware(app.wsgi_app, PUBLIC_PREFIX)

    def _data_root() -> Path:
        return Path(app.config["MGX_DATA_ROOT"])

    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/preparation/<run_id>")
    def preparation(run_id: str):
        return send_from_directory(WEB_DIR, "preparation.html")

    @app.get("/web/<path:filename>")
    def web_static(filename: str):
        return send_from_directory(WEB_DIR, filename)

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "default_photo_dir": str(DEFAULT_PHOTO_DIR)})

    @app.get("/api/runs")
    def api_list_runs():
        return jsonify({"runs": list_runs(_data_root())})

    @app.post("/api/runs")
    def api_create_run():
        body = request.get_json(silent=True) or {}
        paths_raw = body.get("paths")
        photo_dir = body.get("photo_dir")
        photo_list = body.get("photo_list")
        limit = body.get("limit")
        seed = body.get("seed")

        if paths_raw:
            photo_paths = [Path(p).expanduser().resolve() for p in paths_raw]
        else:
            if not photo_dir and not photo_list:
                photo_dir = str(DEFAULT_PHOTO_DIR)
            photo_paths = scan_photos(
                photo_dir=Path(photo_dir) if photo_dir else None,
                photo_list=Path(photo_list) if photo_list else None,
                limit=int(limit) if limit is not None else None,
                seed=int(seed) if seed is not None else None,
            )
        if not photo_paths:
            return jsonify({"error": "No photos found"}), 400
        run_id = create_run(photo_paths, data_root=_data_root())
        return (
            jsonify(
                {
                    "run_id": run_id,
                    "photo_count": len(photo_paths),
                }
            ),
            201,
        )

    @app.get("/api/runs/<run_id>")
    def api_get_run(run_id: str):
        try:
            manifest = load_manifest(run_id, data_root=_data_root())
        except FileNotFoundError:
            return jsonify({"error": "run not found"}), 404
        progress = read_progress(run_id, data_root=_data_root())
        return jsonify(
            {
                **manifest,
                "status": _run_status(run_id, _data_root()),
                "progress": progress,
            }
        )

    @app.post("/api/runs/<run_id>/pipeline")
    def api_start_pipeline(run_id: str):
        try:
            load_manifest(run_id, data_root=_data_root())
        except FileNotFoundError:
            return jsonify({"error": "run not found"}), 404
        body = request.get_json(silent=True) or {}
        phases = body.get("phases")
        try:
            result = start_pipeline(run_id, phases=phases, data_root=_data_root())
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(result), 202

    @app.get("/api/runs/<run_id>/progress")
    def api_progress(run_id: str):
        return jsonify(read_progress(run_id, data_root=_data_root()))

    @app.get("/api/runs/<run_id>/preparation")
    def api_preparation(run_id: str):
        return jsonify(preparation_status(run_id, data_root=_data_root()))

    @app.get("/api/runs/<run_id>/photos/<int:photo_id>/intermediate")
    def api_intermediate(run_id: str, photo_id: int):
        return jsonify(intermediate_for_photo(run_id, photo_id, _data_root()))

    @app.get("/api/runs/<run_id>/graph/stats")
    def api_graph_stats(run_id: str):
        return jsonify(graph_stats(run_id, data_root=_data_root()))

    @app.get("/api/runs/<run_id>/graph/expand")
    def api_graph_expand(run_id: str):
        edge_types = request.args.getlist("edge_type") or None
        if not edge_types and request.args.get("edge_types"):
            edge_types = [t.strip() for t in request.args.get("edge_types", "").split(",") if t.strip()]
        seed_node_id = request.args.get("seed_node_id", type=int)
        seed_photo_id = request.args.get("seed_photo_id", type=int)
        min_weight = request.args.get("min_weight", default=0.0, type=float)
        max_neighbors = request.args.get("max_neighbors", default=32, type=int)
        return jsonify(
            expand_graph(
                run_id,
                seed_node_id=seed_node_id,
                seed_photo_id=seed_photo_id,
                edge_types=edge_types,
                min_weight=min_weight,
                max_neighbors=max_neighbors,
                data_root=_data_root(),
            )
        )

    @app.get("/api/runs/<run_id>/knowledge")
    def api_knowledge(run_id: str):
        return jsonify(
            list_knowledge(
                run_id,
                data_root=_data_root(),
                knowledge_type=request.args.get("knowledge_type") or request.args.get("type"),
                source=request.args.get("source"),
            )
        )

    @app.post("/api/runs/<run_id>/retrieve")
    def api_retrieve(run_id: str):
        body = request.get_json(silent=True) or {}
        nl = body.get("nl_description") or body.get("query") or ""
        result = retrieve_photos_by_nl(
            run_id,
            nl_description=nl,
            time_range=body.get("time_range"),
            address=body.get("address"),
            time_alias=body.get("time_alias"),
            people_names=body.get("people_names"),
            limit=int(body.get("limit") or 16),
            data_root=_data_root(),
        )
        return jsonify(result)

    @app.post("/api/runs/<run_id>/ask")
    def api_ask(run_id: str):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            body = {}
        question = str(body.get("question") or "").strip()
        if not question:
            return jsonify({"error": "question is required"}), 400
        if not (run_dir(run_id, data_root=_data_root()) / "run_manifest.json").is_file():
            return jsonify({"error": "run not found"}), 404
        return jsonify(ask(run_id, question, data_root=_data_root()))

    @app.get("/media/<run_id>/photo/<int:photo_id>")
    def media_photo(run_id: str, photo_id: int):
        row = _photo_row(run_id, photo_id, _data_root())
        if row is None:
            return jsonify({"error": "photo not found"}), 404
        path = Path(row["jpeg_path"] or row["path"])
        if not path.is_file():
            return jsonify({"error": "file missing"}), 404
        return send_file(path)

    @app.get("/media/<run_id>/thumb/<int:photo_id>")
    def media_thumb(run_id: str, photo_id: int):
        row = _photo_row(run_id, photo_id, _data_root())
        if row is None:
            return jsonify({"error": "photo not found"}), 404
        path = Path(row["jpeg_path"] or row["path"])
        if not path.is_file():
            return jsonify({"error": "file missing"}), 404
        size = request.args.get("s", default=480, type=int)
        cache = run_dir(run_id, data_root=_data_root()) / "cache" / "thumbs"
        return send_file(thumb_path(path, cache, size))

    @app.get("/media/<run_id>/face/<int:unit_id>")
    def media_face(run_id: str, unit_id: int):
        payload = face_jpeg_bytes(run_id, unit_id, _data_root())
        if payload is None:
            return jsonify({"error": "face not found"}), 404
        return send_file(BytesIO(payload), mimetype="image/jpeg")

    @app.get("/api/config")
    def api_config():
        return jsonify(
            {
                "default_photo_dir": str(DEFAULT_PHOTO_DIR),
                "data_root": str(_data_root()),
                "phases": list(
                    __import__("mgx.pipeline.runner", fromlist=["DEFAULT_PHASES"]).DEFAULT_PHASES
                ),
            }
        )

    app.register_blueprint(study_bp)
    return app


def main() -> None:
    app = create_app()
    app.run(host="127.0.0.1", port=5050, debug=True, threaded=True)


if __name__ == "__main__":
    main()
