import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from auto_archiver.utils.misc import (
    mkdir_if_not_exists,
    getattr_or,
    DateTimeEncoder,
    dump_payload,
    get_current_timestamp,
    get_datetime_from_str,
    update_nested_dict,
    calculate_file_hash,
    random_str,
    get_timestamp,
    ydl_entry_to_filename,
)


@pytest.fixture
def sample_file(tmp_path):
    file_path = tmp_path / "test.txt"
    file_path.write_text("test content")
    return file_path


class TestDirectoryUtils:
    def test_mkdir_creates_new_directory(self, tmp_path):
        new_dir = tmp_path / "new_folder"
        mkdir_if_not_exists(new_dir)
        assert new_dir.exists()
        assert new_dir.is_dir()

    def test_mkdir_exists_quietly(self, tmp_path):
        existing_dir = tmp_path / "existing"
        existing_dir.mkdir()
        mkdir_if_not_exists(existing_dir)
        assert existing_dir.exists()


class TestAttributeHandling:
    class Sample:
        exists = "value"
        none = None

    @pytest.mark.parametrize(
        "obj,attr,default,expected",
        [
            (Sample(), "exists", "default", "value"),
            (Sample(), "none", "default", "default"),
            (Sample(), "missing", "default", "default"),
            (None, "anything", "fallback", "fallback"),
        ],
    )
    def test_getattr_or(self, obj, attr, default, expected):
        # Test gets attribute or returns a default value
        assert getattr_or(obj, attr, default) == expected


class TestDateTimeHandling:
    def test_datetime_encoder(self, sample_datetime):
        result = json.dumps({"dt": sample_datetime}, cls=DateTimeEncoder)
        loaded = json.loads(result)
        assert loaded["dt"] == str(sample_datetime)

    def test_dump_payload(self, sample_datetime):
        payload = {"timestamp": sample_datetime}
        result = dump_payload(payload)
        assert str(sample_datetime) in result

    @pytest.mark.parametrize(
        "dt_str,fmt,expected",
        [
            ("2023-01-01 12:00:00+00:00", None, datetime(2023, 1, 1, 12, 0, tzinfo=timezone.utc)),
            ("20230101 120000", "%Y%m%d %H%M%S", datetime(2023, 1, 1, 12, 0)),
            ("invalid", None, None),
        ],
    )
    def test_datetime_from_string(self, dt_str, fmt, expected):
        result = get_datetime_from_str(dt_str, fmt)
        if expected is None:
            assert result is None
        else:
            assert result == expected.replace(tzinfo=result.tzinfo)


class TestDictUtils:
    @pytest.mark.parametrize(
        "original,update,expected",
        [
            ({"a": 1}, {"b": 2}, {"a": 1, "b": 2}),
            ({"nested": {"a": 1}}, {"nested": {"b": 2}}, {"nested": {"a": 1, "b": 2}}),
            ({"a": {"b": {"c": 1}}}, {"a": {"b": {"c": 2}}}, {"a": {"b": {"c": 2}}}),
        ],
    )
    def test_update_nested_dict(self, original, update, expected):
        update_nested_dict(original, update)
        assert original == expected


class TestHashingUtils:
    def test_file_hashing(self, sample_file):
        expected = hashlib.sha256(b"test content").hexdigest()
        assert calculate_file_hash(str(sample_file)) == expected

    def test_large_file_hashing(self, tmp_path):
        file_path = tmp_path / "large.bin"
        content = b"0" * 16_000_000 * 2  # 32MB
        file_path.write_bytes(content)

        expected = hashlib.sha256(content).hexdigest()
        assert calculate_file_hash(str(file_path)) == expected


class TestMiscUtils:
    def test_random_str_length(self):
        for length in [8, 16, 32]:
            assert len(random_str(length)) == length

    def test_random_str_raises_too_long(self):
        with pytest.raises(AssertionError) as exc_info:
            random_str(64)
            assert "length must be less than 32 as UUID4 is used" == str(exc_info.value)

    def test_random_str_uniqueness(self):
        assert random_str() != random_str()

    @pytest.mark.parametrize(
        "ts_input,utc,iso,expected_type",
        [
            (datetime.now(), True, True, str),
            ("2023-01-01T12:00:00+00:00", False, False, datetime),
            (1672574400, True, True, str),
        ],
    )
    def test_timestamp_parsing(self, ts_input, utc, iso, expected_type):
        result = get_timestamp(ts_input, utc=utc, iso=iso)
        assert isinstance(result, expected_type)

    @pytest.mark.parametrize(
        "ts_input,expected",
        [
            ("2026-12-24T00:31:41+09:00", "2026-12-23T15:31:41+00:00"),
            ("2026-12-23T15:31:41+00:00", "2026-12-23T15:31:41+00:00"),
            ("2026-12-23T15:31:41", "2026-12-23T15:31:41+00:00"),
            (1672574400, "2023-01-01T12:00:00+00:00"),
        ],
    )
    def test_timestamp_is_converted_to_utc(self, ts_input, expected, kyiv_timezone):
        assert get_timestamp(ts_input) == expected

    def test_current_timestamp_is_utc(self, kyiv_timezone):
        current = datetime.fromisoformat(get_current_timestamp())
        assert abs(datetime.now(timezone.utc) - current) < timedelta(minutes=1)

    def test_invalid_timestamp_returns_none(self):
        assert get_timestamp("invalid-date") is None


class TestYdlEntryToFilename:
    """Tests for ydl_entry_to_filename, especially .part file filtering."""

    def _make_mock_ydl(self, prepared_filename):
        class MockYDL:
            def prepare_filename(self, entry):
                return prepared_filename

        return MockYDL()

    def test_returns_exact_file_if_exists(self, tmp_path):
        video = tmp_path / "video.mp4"
        video.write_bytes(b"data")
        ydl = self._make_mock_ydl(str(video))
        assert ydl_entry_to_filename(ydl, {}) == str(video)

    def test_skips_part_file_returns_complete(self, tmp_path):
        """Simulates yt-dlp leaving a .part file from a failed format
        while a complete .webm exists."""
        (tmp_path / "f5U3IKfoSYs.f399.mp4.part").write_bytes(b"incomplete")
        webm = tmp_path / "f5U3IKfoSYs.webm"
        webm.write_bytes(b"complete video")

        # ydl.prepare_filename returns the expected .mp4 which doesn't exist
        ydl = self._make_mock_ydl(str(tmp_path / "f5U3IKfoSYs.mp4"))
        result = ydl_entry_to_filename(ydl, {})

        assert result == str(webm)
        assert not result.endswith(".part")

    def test_skips_part_file_returns_false_if_no_other_match(self, tmp_path):
        """Only a .part file exists — should return False."""
        (tmp_path / "video.f399.mp4.part").write_bytes(b"incomplete")

        ydl = self._make_mock_ydl(str(tmp_path / "video.mp4"))
        assert ydl_entry_to_filename(ydl, {}) is False

    @pytest.mark.parametrize("sidecar", ["abc123.en.ttml", "abc123.en.vtt", "abc123.info.json"])
    def test_skips_sidecar_if_no_media(self, tmp_path, sidecar):
        """Only a sidecar file exists, so it must not be returned as the media file."""
        (tmp_path / sidecar).write_bytes(b"sidecar")

        ydl = self._make_mock_ydl(str(tmp_path / "abc123.NA"))
        assert ydl_entry_to_filename(ydl, {}) is False

    def test_returns_video_not_sidecar(self, tmp_path):
        """Seen on BBC article pages: the predicted filename doesn't exist, so the folder is scanned,
        and the subtitles must not be picked over the video."""
        (tmp_path / "abc123.en.ttml").write_bytes(b"subtitles")
        (tmp_path / "abc123.info.json").write_bytes(b"{}")
        video = tmp_path / "abc123.mp4"
        video.write_bytes(b"video")

        ydl = self._make_mock_ydl(str(tmp_path / "abc123.NA"))
        assert ydl_entry_to_filename(ydl, {}) == str(video)

    @pytest.mark.parametrize("name", ["abc123.mkv", "abc123.m4a", "abc123.ts"])
    def test_accepts_other_media_types(self, tmp_path, name):
        media = tmp_path / name
        media.write_bytes(b"media")

        ydl = self._make_mock_ydl(str(tmp_path / "abc123.NA"))
        assert ydl_entry_to_filename(ydl, {}) == str(media)

    def test_returns_false_when_no_files_match(self, tmp_path):
        (tmp_path / "unrelated.txt").write_bytes(b"data")

        ydl = self._make_mock_ydl(str(tmp_path / "video.mp4"))
        assert ydl_entry_to_filename(ydl, {}) is False
