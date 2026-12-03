import json

from PIL import Image

from mgx.api.app import create_app
from mgx.graph.schema import connect_graph_db
from mgx.media.face_crop import crop_box, crop_face_jpeg
from mgx.photo_io.db import connect_run_db, upsert_photo
from mgx.photo_io.manifest import run_dir


def test_crop_box_pads_and_clamps():
    assert crop_box((10, 10, 30, 40), (100, 80), margin=0) == (10, 10, 30, 40)
    assert crop_box((10, 10, 20, 30), (100, 80), margin=0.5) == (0, 0, 30, 40)
    assert crop_box((-8, -4, 12, 18), (40, 40), margin=0) == (0, 0, 12, 18)
    assert crop_box((70, 70, 100, 120), (80, 90), margin=0) == (70, 70, 80, 90)
    assert crop_box((90, 90, 110, 110), (80, 80), margin=0) is None


def test_crop_jpeg_uses_clamped_box(tmp_path):
    path = tmp_path / "face.jpg"
    Image.new("RGB", (40, 40), (255, 255, 255)).save(path)
    payload = crop_face_jpeg(path, (8, 6, 18, 20), margin=0)
    with Image.open(path) as original:
        assert original.size == (40, 40)
    with Image.open(__import__("io").BytesIO(payload)) as cropped:
        assert cropped.size == (10, 14)


def test_face_route_returns_jpeg(tmp_path):
    run_id = "rface1"
    base = run_dir(run_id, data_root=tmp_path)
    base.mkdir(parents=True)
    (base / "run_manifest.json").write_text(json.dumps({"run_id": run_id, "photo_count": 1}), encoding="utf-8")
    image = tmp_path / "one.jpg"
    Image.new("RGB", (80, 80), (220, 30, 40)).save(image)
    graph = connect_graph_db(base / "graph.db")
    graph.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (1, 1, 'memory', '{}')")
    graph.execute(
        "INSERT INTO context_visual_units (id, node_id, photo_id, unit_type, source_id, bbox_json, created_at)"
        " VALUES (7, 1, 1, 'face', '1', ?, 'now')",
        (json.dumps([10, 10, 40, 50]),),
    )
    graph.commit()
    graph.close()
    run = connect_run_db(base / "run.db")
    upsert_photo(
        run, photo_id=1, path="/photos/one.jpg", jpeg_path=str(image), exif_time=None,
        address_full=None, address_nearest_poi=None, embedding_json=None,
    )
    run.commit()
    run.close()
    client = create_app(data_root=tmp_path).test_client()
    response = client.get(f"/media/{run_id}/face/7")
    assert response.status_code == 200
    assert response.mimetype == "image/jpeg"
    assert response.data[:2] == b"\xff\xd8"
    with Image.open(__import__("io").BytesIO(response.data)) as cropped:
        assert cropped.size == (56, 66)
        red, green, blue = cropped.getpixel((0, 0))
        assert red > 180 and green < 80 and blue < 80
    missing = client.get(f"/media/{run_id}/face/99")
    assert missing.status_code == 404
    assert missing.get_json()["error"] == "face not found"
    assert "source" not in missing.get_data(as_text=True)
