from pathlib import Path
from unittest.mock import patch

from exifread.heic import NoParser

from mgx.photo_io.exif_meta import (
    _dms_to_deg,
    _gps_from_pil,
    extract_photo_metadata,
)


def test_extract_photo_metadata_tolerates_exifread_no_parser(tmp_path, caplog):
    photo = tmp_path / "sample.heic"
    photo.write_bytes(b"\x00")

    with patch("mgx.photo_io.exif_meta.exifread.process_file", side_effect=NoParser("hdlr")):
        with patch(
            "mgx.photo_io.exif_meta._time_from_pil_exif",
            return_value="2024-06-15T12:00:00",
        ):
            with patch("mgx.photo_io.exif_meta._gps_from_pil", return_value=None):
                with caplog.at_level("WARNING"):
                    meta = extract_photo_metadata(photo)

    assert meta == {"exif_time": "2024-06-15T12:00:00"}
    assert "exifread failed" in caplog.text


def test_dms_to_deg():
    assert abs(_dms_to_deg((31.0, 19.0, 10.38)) - (31 + 19 / 60 + 10.38 / 3600)) < 1e-9


def test_pil_gps_fallback_triggers_reverse_geocode(tmp_path):
    photo = tmp_path / "x.heic"
    photo.write_bytes(b"fake")

    with patch("mgx.photo_io.exif_meta.exifread.process_file", side_effect=NoParser("hdlr")):
        with patch(
            "mgx.photo_io.exif_meta._time_from_pil_exif",
            return_value="2024-05-18T16:20:33",
        ):
            with patch(
                "mgx.photo_io.exif_meta._gps_from_pil",
                return_value=(31.31955, 121.549736),
            ):
                with patch(
                    "mgx.photo_io.exif_meta._address_from_gps",
                    return_value={
                        "address_full": "Yangpu, Shanghai, China",
                        "address_nearest_poi": "Yangpu, Shanghai, China",
                        "address_admin_json": '{"country": "China", "province": "Shanghai", "city": "Yangpu"}',
                        "gps_lat": "31.31955",
                        "gps_lon": "121.549736",
                    },
                ) as geo:
                    meta = extract_photo_metadata(photo)

    geo.assert_called_once()
    assert meta["exif_time"] == "2024-05-18T16:20:33"
    assert "Shanghai" in meta["address_full"]
    assert meta["gps_lat"] == "31.31955"
