"""One-file offline HTML: inline styles, markdown libraries, data, and photos."""

from __future__ import annotations

import base64
import html
import io
import json
import sqlite3
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps

from mgx.photo_io.manifest import run_dir

THUMB_EDGE = 200
LARGE_EDGE = 720
JPEG_QUALITY = 60
THUMB_QUALITY = 55

_ROOT = Path(__file__).resolve().parents[2]
_STYLE = _ROOT / "web" / "style.css"
_STUDY_CSS = _ROOT / "web" / "study" / "study.css"
_MARKED = _ROOT / "web" / "vendor" / "marked-18.1.1.min.js"
_PURIFY = _ROOT / "web" / "vendor" / "purify-3.4.17.min.js"
_MARKDOWN = _ROOT / "web" / "markdown.js"


def photo_path(run_id: str, photo_id: int, *, data_root: Path) -> Path | None:
    """Same file as GET /media/<run_id>/photo/<id>. Read-only; missing file is None."""
    db_path = run_dir(run_id, data_root=data_root) / "run.db"
    if not db_path.is_file():
        return None
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT jpeg_path, path FROM photos WHERE id=?", (int(photo_id),)
    ).fetchone()
    conn.close()
    if row is None:
        return None
    chosen = Path(row["jpeg_path"] or row["path"])
    if not chosen.is_file():
        return None
    return chosen


def encode_jpeg_data_uri(image: Image.Image, long_edge: int, quality: int) -> str:
    rgb = image.convert("RGB")
    rgb.thumbnail((long_edge, long_edge), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    payload = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{payload}"


def encode_jpeg_bytes(blob: bytes, long_edge: int, quality: int) -> str:
    with Image.open(io.BytesIO(blob)) as img:
        return encode_jpeg_data_uri(img, long_edge, quality)


def _jpeg_data_uri(path: Path, long_edge: int, quality: int) -> str:
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        return encode_jpeg_data_uri(img, long_edge, quality)


def embed_photos(
    items: Iterable[tuple[str, int]],
    *,
    data_root: Path,
    thumb_edge: int = THUMB_EDGE,
    large_edge: int = LARGE_EDGE,
    quality: int = JPEG_QUALITY,
    thumb_quality: int = THUMB_QUALITY,
    large_keys: Iterable[tuple[str, int]] | None = None,
) -> dict[str, dict[str, str]]:
    """`(run_id, photo_id)` → ``{"thumb"}`` plus ``large`` when requested.

    ``large_keys`` is the set of photos that get a large JPEG. ``None`` means every photo.
    Photos outside that set only have ``thumb``. Missing files are omitted.
    """
    wanted = None if large_keys is None else {(str(run_id), int(photo_id)) for run_id, photo_id in large_keys}
    out: dict[str, dict[str, str]] = {}
    seen: set[tuple[str, int]] = set()
    for run_id, photo_id in items:
        key = (str(run_id), int(photo_id))
        if key in seen:
            continue
        seen.add(key)
        path = photo_path(key[0], key[1], data_root=data_root)
        if path is None:
            continue
        entry = {"thumb": _jpeg_data_uri(path, thumb_edge, thumb_quality)}
        if wanted is None or key in wanted:
            entry["large"] = _jpeg_data_uri(path, large_edge, quality)
        out[f"{key[0]}:{key[1]}"] = entry
    return out


def script_json(data: object) -> str:
    text = json.dumps(data, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build_offline_html(
    *,
    title: str,
    data: dict,
    page_script: str,
    photos: dict[str, dict[str, str]],
    extra_script: str = "",
    extra_css: str = "",
) -> str:
    css = "\n".join(
        (
            _STYLE.read_text(encoding="utf-8"),
            _STUDY_CSS.read_text(encoding="utf-8"),
            extra_css,
        )
    )
    parts = [
        "<!DOCTYPE html>\n",
        '<html lang="zh-CN">\n<head>\n',
        '<meta charset="utf-8">\n',
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        "<title>",
        html.escape(title),
        "</title>\n<style>\n",
        css,
        "\n</style>\n</head>\n",
        '<body class="participant qa-replay">\n',
        '<div class="qa-shell">\n',
        '<nav class="qa-nav" id="nav"></nav>\n',
        '<main class="qa-main" id="main"></main>\n',
        "</div>\n",
        '<div id="lightbox" class="lightbox" hidden></div>\n',
        '<script id="vendor-marked">\n',
        _MARKED.read_text(encoding="utf-8"),
        "\n</script>\n",
        '<script id="vendor-purify">\n',
        _PURIFY.read_text(encoding="utf-8"),
        "\n</script>\n",
        '<script id="mgx-markdown">\n',
        _MARKDOWN.read_text(encoding="utf-8"),
        "\n</script>\n",
        '<script type="application/json" id="replay-data">',
        script_json(data),
        "</script>\n",
        '<script type="application/json" id="replay-photos">',
        script_json(photos),
        "</script>\n",
    ]
    if extra_script:
        parts.extend(
            (
                '<script id="replay-extra">\n',
                extra_script,
                "\n</script>\n",
            )
        )
    parts.extend(
        (
            '<script id="replay-page">\n',
            page_script,
            "\n</script>\n</body>\n</html>\n",
        )
    )
    return "".join(parts)
