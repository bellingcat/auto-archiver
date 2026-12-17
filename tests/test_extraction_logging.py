import json

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.extractor.generic import GenericIE

from auto_archiver.core import Media, Metadata
from auto_archiver.core.orchestrator import ArchivingOrchestrator
from auto_archiver.utils.custom_logger import logger


@pytest.fixture
def records():
    messages = []
    sink = logger.add(lambda message: messages.append(json.loads(message)), format="{extra[serialized]}", level="INFO")
    try:
        yield messages
    finally:
        logger.remove(sink)


@pytest.fixture
def archive(mocker):
    archiver = ArchivingOrchestrator()
    archiver.databases = []
    archiver.enrichers = []
    formatter = mocker.Mock()
    formatter.format.return_value = None
    archiver.formatters = [formatter]
    storage = mocker.Mock()
    storage.store.side_effect = lambda media, url, metadata: media.add_url("stored")
    archiver.storages = [storage]
    return archiver


@pytest.mark.parametrize("args", ["", "--abort-on-error"])
def test_yt_dlp_error_and_empty_result_share_trace(archive, records, setup_module, mocker, args):
    url = "https://example.com/post"
    extractor = setup_module(
        "generic_extractor", {"bguils_po_token_method": "disabled", "ytdlp_update_interval": -1, "ytdlp_args": args}
    )
    mocker.patch.object(extractor, "suitable_extractors", return_value=[GenericIE])

    def unsupported(ydl, *args, **kwargs):
        ydl.report_error("Unsupported URL: https://cdn.example.com/media?token=secret")

    mocker.patch.object(YoutubeDL, "extract_info", unsupported)
    feeder = mocker.MagicMock()
    feeder.__iter__.return_value = [Metadata().set_url(url)]
    archive.feeders = [feeder]
    archive.extractors = [extractor]
    (result,) = archive.feed()

    assert result.status == "nothing archived"
    (error,) = [r for r in records if r.get("event") == "extractor_error"]
    (summary,) = [r for r in records if r.get("event") == "archive_result"]
    assert error["url"] == summary["url"] == url
    assert error["trace"] == summary["trace"]
    assert error["extractor"] == "generic_extractor"
    assert error["yt_dlp_extractor"] == "generic"
    assert "Unsupported URL" in error["message"]
    assert "secret" not in error["message"]
    assert summary["status"] == result.status
    assert summary["extracted_media_count"] == summary["stored_media_count"] == 0


@pytest.mark.parametrize("stored", [False, True])
def test_fallback_excludes_generated_files(archive, records, mocker, tmp_path, stored):
    url = "https://example.com/post"
    failed = mocker.Mock()
    failed.name = "first"
    failed.sanitize_url.return_value = url
    failed.download.side_effect = ValueError("invalid response")
    fallback = mocker.Mock()
    fallback.name = "fallback"
    fallback.sanitize_url.return_value = url
    extracted = Metadata().success()
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    extracted.add_media(Media(str(video)))
    extracted.add_media(Media(str(tmp_path / "missing.mp4")))
    fallback.download.return_value = extracted
    archive.extractors = [failed, fallback]
    if not stored:
        archive.storages = []
    archive.formatters[0].format.return_value = Media("summary.html")

    result = archive.archive(Metadata().set_url(url))

    assert result.is_success()
    (error,) = [r for r in records if r.get("event") == "extractor_error"]
    assert error["extractor"] == "first"
    assert "invalid response" in error["message"]
    (summary,) = [r for r in records if r.get("event") == "archive_result"]
    assert "extractor" not in summary
    assert summary["extracted_media_count"] == 2
    assert summary["stored_media_count"] == int(stored)


def test_metadata_only_success_does_not_count_json_report(archive, records, mocker, setup_module):
    url = "https://example.com/post"
    extractor = mocker.Mock()
    extractor.name = "metadata_only"
    extractor.sanitize_url.return_value = url

    def extract(item):
        logger.error("Video unavailable")
        return Metadata().set_title("Post").success()

    extractor.download.side_effect = extract
    archive.extractors = [extractor]
    archive.enrichers = [setup_module("json_enricher")]
    result = archive.archive(Metadata().set_url(url))

    assert result.get_media_by_id("metadata_json").urls
    (error,) = [r for r in records if r.get("event") == "extractor_error"]
    assert error["extractor"] == "metadata_only"
    (summary,) = [r for r in records if r.get("event") == "archive_result"]
    assert summary["status"] == "success"
    assert summary["extracted_media_count"] == summary["stored_media_count"] == 0
