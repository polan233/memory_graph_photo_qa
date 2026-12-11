"""On-demand downscaled JPEG thumbnails, cached beside the run's cache dir."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

SIZES = (240, 480, 960)


def thumb_path(source: Path, cache_dir: Path, size: int = 480) -> Path:
    """Return a cached downscaled JPEG for `source`, generating it on first use."""
    if size not in SIZES:
        size = 480
    out = cache_dir / f"{source.stem}_s{size}.jpg"
    if out.is_file() and out.stat().st_mtime >= source.stat().st_mtime:
        return out
    cache_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as im:
        im = im.convert("RGB")
        im.thumbnail((size, size))
        im.save(out, "JPEG", quality=85)
    return out
