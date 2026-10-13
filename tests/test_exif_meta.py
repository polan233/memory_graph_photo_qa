from unittest.mock import patch

from exifread.heic import NoParser

from mgx.photo_io.exif_meta import extract_photo_metadata


def test_extract_photo_metadata_tolerates_exifread_no_parser(tmp_path, caplog):
    photo = tmp_path / "sample.heic"
    photo.write_bytes(b"\x00")

    with patch("mgx.photo_io.exif_meta.exifread.process_file", side_effect=NoParser("hdlr")):
        with patch(
            "mgx.photo_io.exif_meta._time_from_pil_exif",
            return_value="2024-06-15T12:00:00",
        ):
            with caplog.at_level("WARNING"):
                meta = extract_photo_metadata(photo)

    assert meta == {"exif_time": "2024-06-15T12:00:00"}
    assert "exifread failed" in caplog.text
    assert str(photo) in caplog.text
