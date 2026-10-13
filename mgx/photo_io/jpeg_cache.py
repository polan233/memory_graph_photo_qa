"""HEIC/PNG → JPEG preview cache under run cache/jpeg/."""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:
    pass


def _cache_key(source: Path) -> str:
    stat = source.stat()
    raw = f"{source.resolve()}:{stat.st_size}:{int(stat.st_mtime)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def ensure_jpeg_preview(source: Path, cache_jpeg_dir: Path) -> Path:
    """Return path to a JPEG suitable for VLM/face; convert HEIC/PNG as needed."""
    cache_jpeg_dir.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    key = _cache_key(source)
    out_path = cache_jpeg_dir / f"{key}.jpg"

    if suffix in {".jpg", ".jpeg"}:
        if out_path.exists() and out_path.stat().st_mtime >= source.stat().st_mtime:
            return out_path
        out_path.write_bytes(source.read_bytes())
        return out_path

    if out_path.exists() and out_path.stat().st_mtime >= source.stat().st_mtime:
        return out_path

    with Image.open(source) as img:
        img = ImageOps.exif_transpose(img)
        rgb = img.convert("RGB")
        rgb.save(out_path, format="JPEG", quality=90)
    return out_path
