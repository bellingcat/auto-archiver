from pathlib import Path
import datetime
import os
from unittest.mock import patch

from os.path import dirname

import pytest

from auto_archiver.modules.generic_extractor.generic_extractor import GenericExtractor
from .test_extractor_base import TestExtractorBase

CI = os.getenv("GITHUB_ACTIONS", "") == "true"
TEST_TRUTH_SOCIAL = os.getenv("TEST_TRUTH_SOCIAL", "") == "true"


class TestGenericExtractor(TestExtractorBase):
    """Tests Generic Extractor"""

    extractor_module = "generic_extractor"
    extractor: GenericExtractor

    config = {
        "subtitles": False,
        "comments": False,
        "livestreams": False,
        "live_from_start": False,
        "end_means_success": True,
        "allow_playlist": False,
        "max_downloads": "inf",
        "proxy": None,
        "cookies_from_browser": False,
        "cookie_file": None,
        "pot_provider": False,
    }

    def test_load_dropin(self):
        # test loading dropins that are in the generic_archiver package
        package = "auto_archiver.modules.generic_extractor"
        assert self.extractor.dropin_for_name("bluesky", package=package)

        # test loading dropins via filepath
        path = os.path.join(dirname(dirname(__file__)), "data/")
        assert self.extractor.dropin_for_name("dropin", additional_paths=[path])

    @pytest.mark.parametrize(
        "url, suitable_extractors",
        [
            ("https://www.youtube.com/watch?v=5qap5aO4i9A", ["youtube"]),
            ("https://www.tiktok.com/@funnycats0ftiktok/video/7345101300750748970?lang=en", ["tiktok"]),
            ("https://www.instagram.com/p/CU1J9JYJ9Zz/", ["instagram"]),
        ],
    )
    def test_suitable_extractors(self, url, suitable_extractors):
        suitable_extractors = suitable_extractors + ["generic"]  # the generic is valid for all
        extractors = list(self.extractor.suitable_extractors(url))
        assert len(extractors) == len(suitable_extractors)
        assert [e.ie_key().lower() for e in extractors] == suitable_extractors

    @pytest.mark.parametrize(
        "url, is_suitable",
        [
            ("https://www.youtube.com/watch?v=5qap5aO4i9A", True),
            ("https://www.tiktok.com/@funnycats0ftiktok/video/7345101300750748970?lang=en", True),
            ("https://www.instagram.com/p/CU1J9JYJ9Zz/", True),
            ("https://www.facebook.com/nytimes/videos/10160796550110716", True),
            ("https://www.twitch.tv/videos/1167226570", True),
            (
                "https://bellingcat.com/news/2021/10/08/ukrainian-soldiers-are-being-killed-by-landmines-in-the-donbas/",
                True,
            ),
            ("https://google.com", True),
        ],
    )
    def test_suitable_urls(self, url, is_suitable):
        """
        Note: expected behaviour is to return True for all URLs, as YoutubeDLArchiver should be able to handle all URLs
        This behaviour may be changed in the future (e.g. if we want the youtubedl archiver to just handle URLs it has extractors for,
        and then if and only if all archivers fails, does it fall back to the generic archiver)
        """
        assert self.extractor.suitable(url) == is_suitable

    @pytest.mark.download
    def test_download_tiktok(self, make_item):
        item = make_item("https://www.tiktok.com/@funnycats0ftiktok/video/7345101300750748970")
        result = self.extractor.download(item)
        assert result.get_url() == "https://www.tiktok.com/@funnycats0ftiktok/video/7345101300750748970"

    @pytest.mark.download
    @pytest.mark.parametrize(
        "url",
        [
            "https://bsky.app/profile/colborne.bsky.social/post/3lcxcpgt6j42l",
            "twitter.com/bellingcat/status/123",
            "https://www.youtube.com/watch?v=1",
        ],
    )
    def test_download_nonexistent_media(self, make_item, url):
        """
        Test to make sure that the extractor doesn't break on non-existent posts/media

        It should return 'False'
        """
        item = make_item(url)
        result = self.extractor.download(item)
        assert not result

    @pytest.mark.skipif(
        CI,
        reason="Currently no way to authenticate when on CI. Youtube (yt-dlp) doesn't support logging in with username/password.",
    )
    @pytest.mark.download
    def test_youtube_download(self, make_item):
        item = make_item("https://www.youtube.com/watch?v=J---aiyznGQ")
        result = self.extractor.download(item)
        assert result.get_url() == "https://www.youtube.com/watch?v=J---aiyznGQ"
        assert result.get_title() == "Keyboard Cat! - THE ORIGINAL!"
        assert "keyboardcatstore.com" in result.get("content")
        result.remove_duplicate_media_by_hash()
        assert len(result.media) == 2
        assert "J---aiyznGQ" in Path(result.media[0].filename).name
        assert Path(result.media[1].filename).name == "hqdefault.jpg"

    @pytest.mark.download
    def test_bbc_article_archives_video_not_subtitles(self, make_item, monkeypatch):
        """On BBC article pages yt-dlp writes both <id>.mp4 and <id>.en.ttml. When the predicted filename
        isn't found (seen in production after the FixupM3u8 remux), the download folder is scanned and
        the subtitles must not be archived instead of the video."""
        from auto_archiver.modules.generic_extractor import generic_extractor
        from auto_archiver.utils.misc import ydl_entry_to_filename

        # force the folder-scan fallback, as the predicted filename exists in some environments
        class PredictionMiss:
            def __init__(self, ydl):
                self._ydl = ydl

            def prepare_filename(self, entry):
                return os.path.splitext(self._ydl.prepare_filename(entry))[0] + ".NA"

        # the folder listing order is filesystem dependent, so list the video last to make the test deterministic
        real_listdir = os.listdir

        def media_last_listdir(path):
            return sorted(real_listdir(path), key=lambda f: f.endswith(".mp4"))

        def entry_to_filename(ydl, entry):
            with patch("auto_archiver.utils.misc.os.listdir", media_last_listdir):
                return ydl_entry_to_filename(PredictionMiss(ydl), entry)

        monkeypatch.setattr(generic_extractor, "ydl_entry_to_filename", entry_to_filename)

        self.extractor.subtitles = True
        url = "https://www.bbc.co.uk/news/articles/c8ryekj1m1do"
        result = self.extractor.download(make_item(url))
        assert result is not False
        assert result.get_url() == url
        video_exts = {".mp4", ".mkv", ".webm", ".mov", ".ts", ".m4v"}
        assert any(Path(m.filename).suffix.lower() in video_exts for m in result.media)
        assert not any(Path(m.filename).suffix.lower() in {".ttml", ".vtt", ".srt"} for m in result.media)

    @pytest.fixture
    def mock_image_downloads(self, mocker):
        # serves a different image for each URL
        def get(url, **kwargs):
            return mocker.Mock(headers={"Content-Type": "image/jpeg"}, iter_content=lambda chunk_size: [url.encode()])

        return mocker.patch("auto_archiver.core.extractor.requests.get", side_effect=get)

    def _read(self, filename):
        with open(filename, "rb") as f:
            return f.read().decode()

    @pytest.mark.parametrize(
        "urls",
        [
            ["https://example.com/before/1.jpg", "https://example.com/after/1.jpg"],
            ["https://example.com/image?id=1", "https://example.com/image?id=2", "https://example.com/image?id=3"],
        ],
    )
    def test_download_from_url_same_name(self, mock_image_downloads, urls):
        filenames = [self.extractor.download_from_url(url) for url in urls]
        assert [self._read(f) for f in filenames] == urls
        assert all(f.endswith(".jpg") for f in filenames)

    def test_download_from_url_given_name_is_kept(self, mock_image_downloads):
        first = self.extractor.download_from_url("https://example.com/1.jpg", "chosen.jpg")
        second = self.extractor.download_from_url("https://example.com/2.jpg", "chosen.jpg")
        assert first == second == os.path.join(self.extractor.tmp_dir, "chosen.jpg")

    def test_bluesky_keeps_all_images(self, mock_image_downloads):
        cids = ["image-1", "image-2", "image-3", "image-4"]
        post = {
            "author": {"did": "did:plc:test", "handle": "example.com"},
            "record": {
                "text": "Four photos",
                "createdAt": "2026-12-24T00:31:41Z",
                "embed": {"images": [{"image": {"ref": {"$link": cid}}} for cid in cids]},
            },
        }
        dropin = self.extractor.dropin_for_name("bluesky")
        url = "https://bsky.app/profile/example.com/post/1"
        result = dropin.create_metadata(post, None, self.extractor, url)
        result.remove_duplicate_media_by_hash()  # runs before the media are stored
        assert len(result.media) == 4
        for media, cid in zip(result.media, cids):
            assert f"cid={cid}&" in self._read(media.filename)

    @pytest.mark.download
    def test_bluesky_download_multiple_images(self, make_item):
        item = make_item("https://bsky.app/profile/bellingcat.com/post/3lffjoxcu7k2w")
        result = self.extractor.download(item)
        assert result is not False
        result.remove_duplicate_media_by_hash()
        assert len(result.media) == 2

    @pytest.mark.download
    def test_bluesky_download_single_image(self, make_item):
        item = make_item("https://bsky.app/profile/bellingcat.com/post/3lfn3hbcxgc2q")
        result = self.extractor.download(item)
        assert result is not False

    @pytest.mark.download
    def test_bluesky_download_no_media(self, make_item):
        item = make_item("https://bsky.app/profile/bellingcat.com/post/3lfphwmcs4c2z")
        result = self.extractor.download(item)
        assert result is not False

    @pytest.mark.download
    def test_bluesky_download_video(self, make_item):
        item = make_item("https://bsky.app/profile/bellingcat.com/post/3le2l4gsxlk2i")
        result = self.extractor.download(item)
        assert result.get_url() == "https://bsky.app/profile/bellingcat.com/post/3le2l4gsxlk2i"
        assert result is not False

    @pytest.mark.skipif(not TEST_TRUTH_SOCIAL, reason="Truth social download tests disabled in environment variables.")
    @pytest.mark.skipif(CI, reason="Truth social blocks GH actions.")
    @pytest.mark.download
    def test_truthsocial_download_video(self, make_item):
        item = make_item("https://truthsocial.com/@DaynaTrueman/posts/110602446619561579")
        result = self.extractor.download(item)
        assert len(result.media) == 1
        assert result is not False

    @pytest.mark.skipif(not TEST_TRUTH_SOCIAL, reason="Truth social download tests disabled in environment variables.")
    @pytest.mark.skipif(CI, reason="Truth social blocks GH actions.")
    @pytest.mark.download
    def test_truthsocial_download_no_media(self, make_item):
        item = make_item("https://truthsocial.com/@bbcnewa/posts/109598702184774628")
        result = self.extractor.download(item)
        assert result is not False

    @pytest.mark.skipif(not TEST_TRUTH_SOCIAL, reason="Truth social download tests disabled in environment variables.")
    @pytest.mark.skipif(CI, reason="Truth social blocks GH actions.")
    @pytest.mark.download
    def test_truthsocial_download_poll(self, make_item):
        item = make_item("https://truthsocial.com/@CNN_US/posts/113724326568555098")
        result = self.extractor.download(item)
        assert result is not False

    @pytest.mark.skipif(not TEST_TRUTH_SOCIAL, reason="Truth social download tests disabled in environment variables.")
    @pytest.mark.skipif(CI, reason="Truth social blocks GH actions.")
    @pytest.mark.download
    def test_truthsocial_download_single_image(self, make_item):
        item = make_item("https://truthsocial.com/@mariabartiromo/posts/113861116433335006")
        result = self.extractor.download(item)
        assert len(result.media) == 1
        assert result is not False

    @pytest.mark.skipif(not TEST_TRUTH_SOCIAL, reason="Truth social download tests disabled in environment variables.")
    @pytest.mark.skipif(CI, reason="Truth social blocks GH actions.")
    @pytest.mark.download
    def test_truthsocial_download_multiple_images(self, make_item):
        item = make_item("https://truthsocial.com/@trrth/posts/113861302149349135")
        result = self.extractor.download(item)
        assert len(result.media) == 3

    @pytest.mark.download
    def test_twitter_download_nonexistend_tweet(self, make_item):
        # this tweet does not exist
        url = "https://x.com/Bellingcat/status/17197025860711058"
        response = self.extractor.download(make_item(url))
        assert not response

    @pytest.mark.download
    def test_twitter_download_malformed_tweetid(self, make_item):
        # this tweet does not exist
        url = "https://x.com/Bellingcat/status/1719702a586071100058"
        response = self.extractor.download(make_item(url))
        assert not response

    @pytest.mark.download
    def test_twitter_download_tweet_no_media(self, make_item):
        item = make_item("https://twitter.com/MeCookieMonster/status/1617921633456640001?s=20&t=3d0g4ZQis7dCbSDg-mE7-w")
        post = self.extractor.download(item)

        self.assertValidResponseMetadata(
            post,
            "Cookie Monster - Onion rings are just vegetable donuts.",
            datetime.datetime(2023, 1, 24, 16, 25, 51, tzinfo=datetime.timezone.utc),
            "yt-dlp_Twitter: success",
        )
        assert post.get("content") == "Onion rings are just vegetable donuts."

    @pytest.mark.download
    def test_twitter_download_video(self, make_item):
        url = "https://x.com/bellingcat/status/1871552600346415571"
        post = self.extractor.download(make_item(url))
        self.assertValidResponseMetadata(
            post,
            "Bellingcat - This month's Bellingchat Premium is with @KolinaKoltai",
            datetime.datetime(2024, 12, 24, 13, 44, 46, tzinfo=datetime.timezone.utc),
        )

    @pytest.mark.xfail(
        reason="Currently failing, sensitive content requires logged in users/cookies - not yet implemented"
    )
    @pytest.mark.download
    @pytest.mark.parametrize(
        "url, title, timestamp, image_hash",
        [
            (
                "https://x.com/SozinhoRamalho/status/1876710769913450647",
                "ignore tweet, testing sensitivity warning nudity",
                datetime.datetime(2024, 12, 31, 14, 18, 33, tzinfo=datetime.timezone.utc),
                "image_hash",
            ),
            (
                "https://x.com/SozinhoRamalho/status/1876710875475681357",
                "ignore tweet, testing sensitivity warning violence",
                datetime.datetime(2024, 12, 31, 14, 18, 33, tzinfo=datetime.timezone.utc),
                "image_hash",
            ),
            (
                "https://x.com/SozinhoRamalho/status/1876711053813227618",
                "ignore tweet, testing sensitivity warning sensitive",
                datetime.datetime(2024, 12, 31, 14, 18, 33, tzinfo=datetime.timezone.utc),
                "image_hash",
            ),
            (
                "https://x.com/SozinhoRamalho/status/1876711141314801937",
                "ignore tweet, testing sensitivity warning nudity, violence, sensitivity",
                datetime.datetime(2024, 12, 31, 14, 18, 33, tzinfo=datetime.timezone.utc),
                "image_hash",
            ),
        ],
    )
    def test_twitter_download_sensitive_media(self, url, title, timestamp, image_hash, make_item):
        """Download tweets with sensitive media"""

        post = self.extractor.download(make_item(url))
        self.assertValidResponseMetadata(post, title, timestamp)
        assert len(post.media) == 1
        assert post.media[0].hash == image_hash

    @pytest.mark.download
    def test_download_facebook_video(self, make_item):
        post = self.extractor.download(make_item("https://www.facebook.com/bellingcat/videos/588371253839133"))
        assert len(post.media) == 2
        assert post.media[0].filename.endswith("588371253839133.mp4")
        assert post.media[0].mimetype == "video/mp4"

        assert post.media[1].filename.endswith(".jpg")
        assert post.media[1].mimetype == "image/jpeg"

        assert "Bellingchat Premium is with Kolina Koltai" in post.get_title()

    @pytest.mark.skip(reason="Newer yt-dlp versions don't support image download.")
    @pytest.mark.download
    def test_download_facebook_image(self, make_item):
        post = self.extractor.download(
            make_item("https://www.facebook.com/BylineFest/photos/t.100057299682816/927879487315946/")
        )

        assert len(post.media) == 1
        assert post.media[0].filename.endswith(".png")
        assert "Byline Festival - BylineFest Partner" == post.get_title()

    @pytest.mark.download
    def test_download_facebook_text_only(self, make_item):
        url = "https://www.facebook.com/bellingcat/posts/pfbid02rzpwZxAZ8bLkAX8NvHv4DWAidFaqAUfJMbo9vWkpwxL7uMUWzWMiizXLWRSjwihVl"
        post = self.extractor.download(make_item(url))
        assert "Bellingcat researcher Kolina Koltai delves deeper into Clothoff" in post.get("content")
        assert post.get_title() == "Bellingcat"


class TestGenericExtractorPoToken:
    @pytest.fixture
    def extractor(self, mocker):
        extractor = GenericExtractor()
        extractor.extractor_args = {}
        extractor.setup_token_generation_script = mocker.Mock()
        return extractor

    def test_po_token_disabled_does_not_call_setup(self, extractor):
        extractor.bguils_po_token_method = "disabled"
        extractor.in_docker = True
        extractor.setup_po_tokens()
        extractor.setup_token_generation_script.assert_not_called()

    def test_po_token_default_in_docker_calls_setup(self, extractor, mocker):
        extractor.bguils_po_token_method = "auto"
        mocker.patch.dict(os.environ, {"RUNNING_IN_DOCKER": "1"})
        extractor.setup_po_tokens()
        extractor.setup_token_generation_script.assert_called_once()

    def test_po_token_default_local_does_not_call_setup(self, extractor, caplog, mocker):
        extractor.bguils_po_token_method = "auto"
        # clears env vars for this test
        mocker.patch.dict(os.environ, {}, clear=True)
        extractor.setup_po_tokens()
        extractor.setup_token_generation_script.assert_not_called()
        assert "Proof of Origin Token method not explicitly set" in caplog.text

    def test_po_token_script_always_calls_setup(self, extractor):
        extractor.bguils_po_token_method = "script"
        extractor.in_docker = False
        extractor.setup_po_tokens()
        extractor.setup_token_generation_script.assert_called_once()
        extractor.setup_token_generation_script.reset_mock()
        extractor.in_docker = True
        extractor.setup_po_tokens()
        extractor.setup_token_generation_script.assert_called_once()


class TestGenericExtractorSubtitleFailure:
    """yt-dlp (ignoreerrors='only_download') returns None from extract_info when a subtitle download fails
    (eg. YouTube 429s), dropping the video too."""

    @pytest.fixture
    def extractor(self, mocker):
        extractor = GenericExtractor()
        extractor.subtitles = True
        extractor.comments = False
        mocker.patch.object(extractor, "add_metadata", side_effect=lambda data, ie, url, result: result)
        return extractor

    @pytest.fixture
    def ydl(self, mocker, tmp_path):
        video = tmp_path / "vid.mp4"
        video.write_bytes(b"video")
        mocker.patch(
            "auto_archiver.modules.generic_extractor.generic_extractor.ydl_entry_to_filename",
            return_value=str(video),
        )
        ydl = mocker.Mock()
        ydl.params = {"writesubtitles": True, "writeautomaticsub": True}
        return ydl

    def test_failed_download_retries_without_subtitles(self, extractor, mocker, ydl):
        ydl.extract_info.side_effect = [None, {"id": "vid"}]
        result = extractor.get_metadata_for_video({}, mocker.Mock(), "https://example.com/v", ydl)

        assert ydl.extract_info.call_count == 2
        assert ydl.params["writesubtitles"] is False
        assert ydl.params["writeautomaticsub"] is False
        assert len(result.media) == 1

    def test_no_retry_when_subtitles_disabled(self, extractor, mocker, ydl):
        extractor.subtitles = False
        ydl.extract_info.return_value = None
        with pytest.raises(TypeError):  # pre-existing behaviour, handled by download_for_extractor
            extractor.get_metadata_for_video({}, mocker.Mock(), "https://example.com/v", ydl)
        assert ydl.extract_info.call_count == 1

    def test_no_retry_on_success(self, extractor, mocker, ydl):
        ydl.extract_info.return_value = {"id": "vid"}
        result = extractor.get_metadata_for_video({}, mocker.Mock(), "https://example.com/v", ydl)
        assert ydl.extract_info.call_count == 1
        assert ydl.params["writesubtitles"] is True
        assert len(result.media) == 1
