"""Researcher-driven photo preparation for the remotely deployed study entry."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

from mgx.config import DATA_ROOT
from mgx.participant_local.workflow import _raw_metadata
from mgx.photo_io.manifest import load_manifest, run_dir, write_manifest
from mgx.pipeline.runner import write_progress

LONG_EDGE = 2048
JPEG_QUALITY = 90


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_metadata(source: dict, copied: dict) -> bool:
    if source["timestamp"] != copied["timestamp"]:
        return False
    for key in ("gps_lat", "gps_lon"):
        before, after = source[key], copied[key]
        if before is None or after is None:
            if before is not after:
                return False
        elif abs(before - after) > 1e-6:
            return False
    return True


def _verified_copy(output: Path, source_metadata: dict, expected_sha256: str | None) -> bool:
    if not output.is_file() or (expected_sha256 and _sha256(output) != expected_sha256):
        return False
    try:
        with Image.open(output) as image:
            image.load()
    except (OSError, ValueError):
        return False
    return _same_metadata(source_metadata, _raw_metadata(output))


def prepare_researcher_run(run_id: str, *, data_root: Path | None = None) -> dict:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    manifest = load_manifest(run_id, data_root=root)
    entries = manifest.get("photos") or []
    if not entries:
        raise ValueError("researcher run has no photos")
    prepared_dir = run_dir(run_id, data_root=root) / "prepared"
    prepared_dir.mkdir(parents=True, exist_ok=True)
    write_progress(
        run_id,
        phase="inspect",
        percent=0,
        message=f"Checking {len(entries)} downloaded photos",
        data_root=root,
    )

    prepared = []
    timestamp_count = 0
    gps_count = 0
    original_bytes = 0
    prepared_bytes = 0
    for index, entry in enumerate(entries, start=1):
        source = Path(entry.get("source_path") or entry["path"]).expanduser().resolve()
        source_sha256 = entry.get("source_sha256") or _sha256(source)
        if _sha256(source) != source_sha256:
            raise ValueError(f"original changed: {source}")
        source_metadata = _raw_metadata(source)
        output = prepared_dir / f"{int(entry['id'])}.jpg"
        expected_output_sha256 = entry.get("sha256") if entry.get("source_path") else None
        if not _verified_copy(output, source_metadata, expected_output_sha256):
            temporary = output.with_suffix(".jpg.tmp")
            with Image.open(source) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((LONG_EDGE, LONG_EDGE), Image.Resampling.LANCZOS)
                exif = image.getexif()
                image.convert("RGB").save(
                    temporary,
                    format="JPEG",
                    quality=JPEG_QUALITY,
                    exif=exif.tobytes(),
                )
            if not _verified_copy(temporary, source_metadata, None):
                temporary.unlink(missing_ok=True)
                raise ValueError(f"metadata mismatch after compression: {source}")
            os.replace(temporary, output)
        if _sha256(source) != source_sha256:
            raise ValueError(f"original changed during preparation: {source}")

        timestamp_count += bool(source_metadata["timestamp"])
        gps_count += source_metadata["gps_lat"] is not None and source_metadata["gps_lon"] is not None
        original_bytes += source.stat().st_size
        prepared_bytes += output.stat().st_size
        prepared.append({
            "id": int(entry["id"]),
            "path": str(output),
            "sha256": _sha256(output),
            "source_path": str(source),
            "source_sha256": source_sha256,
            "compression": {"long_edge": LONG_EDGE, "quality": JPEG_QUALITY},
        })
        write_progress(
            run_id,
            phase="compress",
            percent=round(100.0 * index / len(entries), 1),
            message=f"Compressed and verified {index} / {len(entries)}",
            data_root=root,
        )

    manifest["photos"] = prepared
    manifest["photo_count"] = len(prepared)
    manifest["researcher"] = {
        **(manifest.get("researcher") or {}),
        "prepared_photo_count": len(prepared),
        "timestamp_count": timestamp_count,
        "gps_count": gps_count,
        "original_bytes": original_bytes,
        "prepared_bytes": prepared_bytes,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    write_manifest(run_id, manifest, data_root=root)
    return {"photo_count": len(prepared), "timestamp_count": timestamp_count, "gps_count": gps_count, "photos": prepared}
