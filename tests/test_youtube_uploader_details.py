"""Tests for complete YouTube Studio upload-page field population."""

import importlib.util
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_stubs():
    """Minimal stubs for optional packages absent in slim CI/VM environments."""
    stubs = {}
    if importlib.util.find_spec("dotenv") is None:
        dotenv_mod = types.ModuleType("dotenv")
        dotenv_mod.load_dotenv = lambda *a, **kw: False
        stubs["dotenv"] = dotenv_mod
    req_existing = sys.modules.get("requests")
    req_incomplete = req_existing is not None and not hasattr(
        getattr(req_existing, "exceptions", None), "ConnectionError"
    )
    if req_incomplete or (req_existing is None and importlib.util.find_spec("requests") is None):
        req_mod = types.ModuleType("requests")
        req_mod.exceptions = types.SimpleNamespace(
            RequestException=Exception,
            ConnectionError=ConnectionError,
            Timeout=TimeoutError,
            ChunkedEncodingError=Exception,
        )
        req_mod.Session = MagicMock
        stubs["requests"] = req_mod
        adapters_mod = types.ModuleType("requests.adapters")
        adapters_mod.HTTPAdapter = object
        stubs["requests.adapters"] = adapters_mod
    if "urllib3" not in sys.modules and importlib.util.find_spec("urllib3") is None:
        u3 = types.ModuleType("urllib3")
        u3.exceptions = types.SimpleNamespace(
            HTTPError=Exception,
            MaxRetryError=Exception,
            ProtocolError=Exception,
        )
        stubs["urllib3"] = u3
    if importlib.util.find_spec("google") is None:
        g_mod = types.ModuleType("google")
        g_auth = types.ModuleType("google.auth")
        g_exc = types.ModuleType("google.auth.exceptions")
        g_exc.RefreshError = Exception
        g_exc.TransportError = Exception
        g_tr = types.ModuleType("google.auth.transport")
        g_req = types.ModuleType("google.auth.transport.requests")
        g_req.Request = MagicMock
        g_oa = types.ModuleType("google.oauth2")
        g_cr = types.ModuleType("google.oauth2.credentials")
        g_cr.Credentials = MagicMock
        stubs.update({
            "google": g_mod,
            "google.auth": g_auth,
            "google.auth.exceptions": g_exc,
            "google.auth.transport": g_tr,
            "google.auth.transport.requests": g_req,
            "google.oauth2": g_oa,
            "google.oauth2.credentials": g_cr,
        })
    if importlib.util.find_spec("google_auth_oauthlib") is None:
        m = types.ModuleType("google_auth_oauthlib")
        f = types.ModuleType("google_auth_oauthlib.flow")
        f.InstalledAppFlow = MagicMock
        stubs["google_auth_oauthlib"] = m
        stubs["google_auth_oauthlib.flow"] = f
    if importlib.util.find_spec("rich") is None:
        rich_mod = types.ModuleType("rich")
        rich_con = types.ModuleType("rich.console")
        rich_con.Console = MagicMock
        rich_pan = types.ModuleType("rich.panel")
        rich_pan.Panel = lambda *a, **kw: a[0] if a else ""
        stubs["rich"] = rich_mod
        stubs["rich.console"] = rich_con
        stubs["rich.panel"] = rich_pan
    if importlib.util.find_spec("googleapiclient") is None:
        gp = types.ModuleType("googleapiclient")
        gp_disc = types.ModuleType("googleapiclient.discovery")
        gp_disc.build = MagicMock()
        gp_err = types.ModuleType("googleapiclient.errors")
        gp_err.HttpError = type("HttpError", (Exception,), {})
        gp_http = types.ModuleType("googleapiclient.http")
        gp_http.MediaFileUpload = MagicMock()
        stubs.update({
            "googleapiclient": gp,
            "googleapiclient.discovery": gp_disc,
            "googleapiclient.errors": gp_err,
            "googleapiclient.http": gp_http,
        })
    return stubs


@pytest.fixture
def uploader_mod():
    with patch.dict(sys.modules, _load_stubs()):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import importlib
        import youtube.uploader as mod
        yield importlib.reload(mod)


def test_sanitizers_respect_youtube_limits(uploader_mod):
    assert "<" not in uploader_mod.sanitize_title("Why <Discipline> Wins")
    long_title = "How to Build Unshakeable Daily Discipline and Focus Without Burnout " * 3
    t = uploader_mod.sanitize_title(long_title)
    assert len(t) <= 100

    # Multi-byte Devanagari text must clamp strictly <= 5000 UTF-8 bytes without corrupting characters
    hi_desc = ("अनुशासन हर रोज़ की जीत है। " * 220) + "<script>"
    d = uploader_mod.sanitize_description(hi_desc)
    assert len(d.encode("utf-8")) <= 5000
    assert "<" not in d and ">" not in d

    # Tags must deduplicate, strip #, <>, and respect exact 500-char quota (including quotes on spaces)
    raw_tags = ["#Stoicism", "stoicism", "<Discipline>", "Daily Growth Habit"] + [f"long topic tag number {i}" for i in range(40)]
    tags = uploader_mod.sanitize_tags(raw_tags)
    assert tags[0] == "Stoicism"
    assert "stoicism" not in tags
    assert all("<" not in tg and not tg.startswith("#") for tg in tags)
    total = sum(len(tg) + (2 if " " in tg else 0) + (0 if idx == 0 else 1) for idx, tg in enumerate(tags))
    assert total <= 500


def test_build_video_insert_body_fills_all_writable_parts(uploader_mod):
    parts, body = uploader_mod.build_video_insert_body(
        title="Why Discipline Beats Motivation",
        description="Complete educational breakdown of willpower and habit science.",
        tags=["discipline", "stoicism", "focus"],
        category_id="27",
        privacy_status="private",
        default_language="hi",
        default_audio_language="hi",
        made_for_kids=False,
        contains_synthetic_media=True,
        has_paid_product_placement=False,
        license_type="youtube",
        embeddable=True,
        public_stats_viewable=True,
        publish_at="2026-12-28T09:00:00Z",
        recording_date="2026-12-27",
        location_description="India",
        localizations={"en": {"title": "Discipline Beats Motivation", "description": "English summary"}},
    )
    assert parts == "snippet,status,recordingDetails,paidProductPlacementDetails,localizations"
    assert body["snippet"]["defaultLanguage"] == "hi"
    assert body["snippet"]["defaultAudioLanguage"] == "hi"
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["status"]["containsSyntheticMedia"] is True
    assert body["status"]["license"] == "youtube"
    assert body["status"]["embeddable"] is True
    assert body["status"]["publicStatsViewable"] is True
    assert body["status"]["publishAt"] == "2026-12-28T09:00:00Z"
    assert body["recordingDetails"]["recordingDate"] == "2026-12-27T00:00:00.000Z"
    assert body["recordingDetails"]["locationDescription"] == "India"
    assert body["paidProductPlacementDetails"]["hasPaidProductPlacement"] is False
    assert body["localizations"]["en"]["title"] == "Discipline Beats Motivation"

    # publishAt is ignored when privacyStatus != private
    _, pub_body = uploader_mod.build_video_insert_body(
        title="Public Test",
        description="Desc",
        privacy_status="public",
        publish_at="2026-12-28T09:00:00Z",
    )
    assert "publishAt" not in pub_body["status"]


def test_upload_video_fills_thumbnail_captions_playlist_and_comment(uploader_mod, tmp_path):
    video = tmp_path / "final_short_en.mp4"
    video.write_bytes(b"\x00" * 1024)
    thumb = tmp_path / "thumbnail.jpg"
    thumb.write_bytes(b"\xff\xd8\xff" + b"\x00" * 2048)
    srt = tmp_path / "captions_en.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nDiscipline beats motivation.\n", encoding="utf-8")

    fake_service = MagicMock()
    insert_req = MagicMock()
    insert_req.next_chunk.return_value = (None, {"id": "VID123"})
    fake_service.videos.return_value.insert.return_value = insert_req
    fake_service.thumbnails.return_value.set.return_value.execute.return_value = {}
    fake_service.captions.return_value.insert.return_value.execute.return_value = {"id": "CAP999"}
    fake_service.playlists.return_value.list.return_value.execute.return_value = {"items": []}
    fake_service.playlists.return_value.insert.return_value.execute.return_value = {"id": "PL777"}
    fake_service.playlistItems.return_value.insert.return_value.execute.return_value = {"id": "PI1"}
    fake_service.commentThreads.return_value.insert.return_value.execute.return_value = {"id": "CMT1"}

    uploader = uploader_mod.YouTubeUploader(auth=MagicMock())
    uploader._service = fake_service
    uploader_mod.MediaFileUpload = MagicMock()

    res = uploader.upload_video(
        video_path=video,
        title="Stop Wasting Mornings #Shorts",
        description="A calm 30-second discipline reset.",
        tags=["shorts", "discipline", "stoicism"],
        category_id="27",
        privacy_status="unlisted",
        pinned_comment="Which habit are you locking in tomorrow?",
        thumbnail_path=thumb,
        default_language="en",
        default_audio_language="en",
        contains_synthetic_media=True,
        has_paid_product_placement=False,
        srt_path=srt,
        playlist_name="Daily Growth — English Shorts",
        is_short=True,
    )

    assert res["video_id"] == "VID123"
    assert res["thumbnail_attached"] is True
    assert res["caption_uploaded"] is True
    assert res["playlist_id"] == "PL777"
    assert res["comment_posted"] is True
    fd = res["filled_details"]
    assert fd["contains_synthetic_media"] is True
    assert fd["has_paid_product_placement"] is False
    assert fd["caption_id"] == "CAP999"
    assert fd["comment_id"] == "CMT1"
    assert fd["default_language"] == "en"
    assert fd["license"] == "youtube"

    # Calling playlist lookup a second time hits session cache
    assert uploader.get_or_create_playlist("Daily Growth — English Shorts") == "PL777"
    assert fake_service.playlists.return_value.list.call_count == 1

    # Verify insert called with all expected parts
    call_kwargs = fake_service.videos.return_value.insert.call_args.kwargs
    for expected_part in ("snippet", "status", "recordingDetails", "paidProductPlacementDetails"):
        assert expected_part in call_kwargs["part"]


def test_thumbnail_over_2mb_rejected(uploader_mod, tmp_path):
    big_thumb = tmp_path / "huge.jpg"
    big_thumb.write_bytes(b"\x00" * (2 * 1024 * 1024 + 100))
    uploader = uploader_mod.YouTubeUploader(auth=MagicMock())
    uploader._service = MagicMock()
    assert uploader.set_thumbnail("VID1", big_thumb) is False


def test_upload_healer_does_not_append_shorts_to_long_video():
    with patch.dict(sys.modules, _load_stubs()):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from youtube.upload_healer import YouTubeUploadHealer

        captured = {}

        def retry_cb(path, meta):
            captured.update(meta)
            return {"video_id": "OK"}

        healer = YouTubeUploadHealer()
        healer.display_diagnosis = lambda *a, **kw: None
        healer.attempt_auto_correction(
            error=Exception("400 badRequest invalidTitle"),
            video_path=Path("final_video.mp4"),
            metadata={"title": "How Deep Focus Works <Part 1>", "description": "D", "tags": ["focus"], "is_short": False},
            retry_callback=retry_cb,
        )
        assert "#Shorts" not in captured["title"]
        assert "<" not in captured["title"]


def test_upload_to_youtube_extracts_full_metadata_and_no_glitch_fallback(tmp_path):
    with patch.dict(sys.modules, _load_stubs()):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import upload_to_youtube as u2y

        run_dir = tmp_path / "run_trilingual_test"
        run_dir.mkdir()
        vid = run_dir / "final_short_hi.mp4"
        vid.write_bytes(b"\x00" * 20000)
        srt = run_dir / "captions_hi.srt"
        srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nअनुशासन ही ताकत है।\n", encoding="utf-8")
        (run_dir / "package.json").write_text(
            json.dumps({
                "topic": "Discipline",
                "hindi": {
                    "title": "सुबह की 1 आदत #Shorts",
                    "description": "रोज़ अनुशासन बनाएं।",
                    "hashtags": "#Shorts #Discipline",
                    "tags": ["discipline", "hindi"],
                    "pinned_comment": "आप कल कौन सी आदत शुरू करेंगे?",
                },
            }),
            encoding="utf-8",
        )
        (run_dir / "summary.json").write_text(
            json.dumps({"ai_disclosure": {"requires_youtube_disclosure": True}}),
            encoding="utf-8",
        )

        meta = u2y._extract_metadata_for_video(vid, run_dir)
        assert meta["default_language"] == "hi"
        assert meta["default_audio_language"] == "hi"
        assert meta["srt_path"] == str(srt.resolve())
        assert meta["pinned_comment"] == "आप कल कौन सी आदत शुरू करेंगे?"
        assert meta["contains_synthetic_media"] is True
        assert meta["has_paid_product_placement"] is False

        # Fallback title must not use banned "Glitch" word
        empty_run = tmp_path / "run_empty"
        empty_run.mkdir()
        std_vid = empty_run / "final_video.mp4"
        std_vid.write_bytes(b"\x00" * 20000)
        fb_meta = u2y._extract_metadata_for_video(std_vid, empty_run)
        assert "glitch" not in fb_meta["title"].lower()
        assert fb_meta["is_standard"] is True


def test_agent_build_combined_srt(tmp_path):
    with patch.dict(sys.modules, _load_stubs()):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        # Ensure agent imports cleanly with stubbed optional packages
        for opt in ("schedule", "edge_tts", "gtts", "moviepy", "moviepy.editor", "imageio_ffmpeg", "google.genai"):
            root_mod = opt.split(".")[0]
            if opt not in sys.modules and (root_mod not in sys.modules or getattr(sys.modules[root_mod], "__spec__", None) is not None):
                if root_mod in sys.modules or importlib.util.find_spec(root_mod) is None:
                    sys.modules.setdefault(opt, MagicMock())
            else:
                sys.modules.setdefault(opt, MagicMock())
        import agent

        s1 = tmp_path / "scene_01.srt"
        s1.write_text("1\n00:00:00,000 --> 00:00:02,000\nFirst hook line.\n", encoding="utf-8")
        s2 = tmp_path / "scene_02.srt"
        s2.write_text("1\n00:00:00,000 --> 00:00:03,000\nSecond insight line.\n", encoding="utf-8")

        out = agent._build_combined_srt(
            [
                {"duration": 2.5, "subtitle_path": str(s1)},
                {"duration": 3.0, "subtitle_path": str(s2)},
            ],
            tmp_path / "captions_en.srt",
        )
        assert out is not None and out.exists()
        content = out.read_text(encoding="utf-8")
        assert "00:00:00,000 --> 00:00:02,000\nFirst hook line." in content
        assert "00:00:02,500 --> 00:00:05,500\nSecond insight line." in content
