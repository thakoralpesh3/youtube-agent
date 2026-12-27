"""
Comprehensive pytest suite for the 2026 Multi-Platform Social Overhaul:
- config.py Meta/WA/Carousel/safe-zone/brand-mode constants (alongside intact YT constants)
- syndication/platform_adapter.py (EN/HI/GU, #Shorts & URL stripping, IG 5-tag cap, FB 125-char hook,
  engagement-bait filter, WA 0-tag short copy, Dec 2, 2026 AI disclosure, 4:5 carousel builder,
  keep_contact preservation, word-safe truncation)
- growth/social_analytics.py (FB/IG sum isolation, carousel media_type==8 inclusion,
  2026 sends/saves/reach/completion scoring, adaptive underperformer gate, <=5 hashtag cap, dual-mode)
- syndication/festival_detector.py (Dhanteras Hindi typo fix, 2027 dates, is_upcoming_festival)
- syndication/festival_creator.py (Chamunda #BulletKalol + 8490001582 compat, growth mode <=5 tags)
- syndication/story_watcher.py ('gemini' filename no longer injects Chamunda phone)
- syndication/social_queue.py (sweep force=True TypeError fix, >24h retention, growth fallback)
- syndication/api_uploader.py (WA MIME type detection for .png/.webp/.jpg/.mp4, Reel API contract)
- syndication/browser_uploader.py (word-safe truncation)
- syndication/social_manager.py (publish_reel/publish_photo logging, UNKNOWN default status, #Shorts stripped)
"""

import datetime
import importlib.util
import json
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _make_missing_dep_stubs() -> dict:
    """
    Builds lightweight stubs ONLY for third-party packages absent in slim CI/VM environments.
    When full .venv dependencies are installed, real packages are imported untouched.
    """
    stubs = {}

    def _missing(mod_name: str) -> bool:
        try:
            return mod_name not in sys.modules and importlib.util.find_spec(mod_name) is None
        except ValueError:
            return False

    if _missing("dotenv"):
        dotenv = types.ModuleType("dotenv")
        dotenv.load_dotenv = lambda *a, **kw: False
        dotenv.set_key = lambda *a, **kw: None
        stubs["dotenv"] = dotenv

    if _missing("requests"):
        req = types.ModuleType("requests")
        req.__path__ = []
        req.post = MagicMock()
        req.get = MagicMock()
        req.Session = MagicMock
        req.exceptions = SimpleNamespace(
            RequestException=Exception,
            ConnectionError=ConnectionError,
            Timeout=TimeoutError,
            ChunkedEncodingError=Exception,
            ReadTimeout=TimeoutError,
        )
        req_adapters = types.ModuleType("requests.adapters")
        req_adapters.HTTPAdapter = object
        req.adapters = req_adapters
        stubs["requests"] = req
        stubs["requests.adapters"] = req_adapters

    if _missing("urllib3"):
        u3 = types.ModuleType("urllib3")
        u3.__path__ = []
        u3_exc = types.ModuleType("urllib3.exceptions")
        u3_exc.ProtocolError = Exception
        u3_exc.HTTPError = Exception
        u3_exc.MaxRetryError = Exception
        u3_exc.NewConnectionError = Exception
        u3_exc.ReadTimeoutError = TimeoutError
        u3.exceptions = u3_exc
        stubs["urllib3"] = u3
        stubs["urllib3.exceptions"] = u3_exc

    if _missing("google"):
        google_mod = types.ModuleType("google")
        google_mod.__path__ = []
        genai_mod = types.ModuleType("google.genai")
        genai_mod.Client = MagicMock
        genai_types_mod = types.ModuleType("google.genai.types")
        genai_types_mod.HttpOptions = lambda **kw: SimpleNamespace(**kw)
        genai_types_mod.HttpRetryOptions = lambda **kw: SimpleNamespace(**kw)
        genai_types_mod.GenerateContentConfig = lambda **kw: SimpleNamespace(**kw)
        genai_mod.types = genai_types_mod
        google_mod.genai = genai_mod

        google_oauth = types.ModuleType("google.oauth2")
        google_oauth.__path__ = []
        google_creds = types.ModuleType("google.oauth2.credentials")
        google_creds.Credentials = MagicMock
        google_auth = types.ModuleType("google.auth")
        google_auth.__path__ = []
        google_auth_exc = types.ModuleType("google.auth.exceptions")
        google_auth_exc.RefreshError = Exception
        google_auth_exc.TransportError = Exception
        google_auth_transport = types.ModuleType("google.auth.transport")
        google_auth_transport.__path__ = []
        google_auth_req = types.ModuleType("google.auth.transport.requests")
        google_auth_req.Request = MagicMock
        stubs.update({
            "google": google_mod,
            "google.genai": genai_mod,
            "google.genai.types": genai_types_mod,
            "google.oauth2": google_oauth,
            "google.oauth2.credentials": google_creds,
            "google.auth": google_auth,
            "google.auth.exceptions": google_auth_exc,
            "google.auth.transport": google_auth_transport,
            "google.auth.transport.requests": google_auth_req,
        })

    if _missing("google_auth_oauthlib"):
        gao = types.ModuleType("google_auth_oauthlib")
        gao.__path__ = []
        gao_flow = types.ModuleType("google_auth_oauthlib.flow")
        gao_flow.InstalledAppFlow = MagicMock
        stubs["google_auth_oauthlib"] = gao
        stubs["google_auth_oauthlib.flow"] = gao_flow

    if _missing("googleapiclient"):
        gac = types.ModuleType("googleapiclient")
        gac.__path__ = []
        gac_disc = types.ModuleType("googleapiclient.discovery")
        gac_disc.build = MagicMock()
        gac_err = types.ModuleType("googleapiclient.errors")
        gac_err.HttpError = Exception
        gac_http = types.ModuleType("googleapiclient.http")
        gac_http.MediaFileUpload = MagicMock
        stubs.update({
            "googleapiclient": gac,
            "googleapiclient.discovery": gac_disc,
            "googleapiclient.errors": gac_err,
            "googleapiclient.http": gac_http,
        })

    if _missing("edge_tts"):
        et = types.ModuleType("edge_tts")
        et.Communicate = MagicMock
        stubs["edge_tts"] = et

    if _missing("rich"):
        rich_mod = types.ModuleType("rich")
        rich_mod.__path__ = []
        rich_console = types.ModuleType("rich.console")
        rich_panel = types.ModuleType("rich.panel")
        rich_table = types.ModuleType("rich.table")

        class _DummyRich:
            def __init__(self, *a, **kw):
                pass

            def print(self, *a, **kw):
                pass

            def clear(self, *a, **kw):
                pass

            def add_column(self, *a, **kw):
                pass

            def add_row(self, *a, **kw):
                pass

            @classmethod
            def fit(cls, *a, **kw):
                return cls()

        rich_console.Console = _DummyRich
        rich_panel.Panel = _DummyRich
        rich_table.Table = _DummyRich
        stubs.update({
            "rich": rich_mod,
            "rich.console": rich_console,
            "rich.panel": rich_panel,
            "rich.table": rich_table,
        })

    return stubs


@pytest.fixture(autouse=True)
def _scoped_optional_stubs():
    stubs = _make_missing_dep_stubs()
    with patch.dict(sys.modules, stubs):
        yield


import config
from syndication import platform_adapter


# ---------------------------------------------------------------------------
# 1. config.py constants (new Meta/WA/Carousel + intact YT constants)
# ---------------------------------------------------------------------------

class TestConfigConstants:
    def test_new_social_constants_and_intact_youtube_constants(self):
        # Intact YouTube overhaul constants
        assert hasattr(config, "SHORTS_SAFE_ZONE")
        assert hasattr(config, "ANTI_TEMPLATE_ARCHETYPES")

        # New 2026 Meta / WA / Carousel constants
        assert config.META_GRAPH_API_VERSION == "v21.0"
        assert config.META_AI_LABEL_POLICY_EFFECTIVE == "2026-12-02"
        assert config.IG_REELS_SAFE_ZONE["top"] == 269
        assert config.IG_REELS_SAFE_ZONE["bottom"] == 672
        assert config.FB_REELS_SAFE_ZONE["x_min"] == 65
        assert config.STORIES_SAFE_ZONE["y_max"] == 1248
        assert config.WA_STATUS_SAFE_ZONE["top"] == 288
        assert config.UNIVERSAL_VERTICAL_SAFE_BOX["w"] == 823
        assert config.UNIVERSAL_VERTICAL_SAFE_BOX["h"] == 960
        assert config.IG_GRID_3X4_CROP_Y == (240, 1680)
        assert config.IG_FEED_4X5_CROP_Y == (285, 1635)
        assert config.CAROUSEL_API_SPEC["width"] == 1080
        assert config.CAROUSEL_API_SPEC["height"] == 1350
        assert config.CAROUSEL_API_SPEC["ratio"] == "4:5"
        assert config.SOCIAL_BRAND_MODE in ("chamunda", "growth", "auto")
        assert config.SOCIAL_PLATFORM_SPECS["instagram_reels"]["hashtag_max"] == 5
        assert config.SOCIAL_PLATFORM_SPECS["whatsapp_status"]["hashtag_max"] == 0
        assert config.SOCIAL_PLATFORM_SPECS["whatsapp_status"]["max_mb"] == 15
        assert config.SOCIAL_PLATFORM_SPECS["facebook_reels"]["hook_chars"] == 125


# ---------------------------------------------------------------------------
# 2. syndication/platform_adapter.py
# ---------------------------------------------------------------------------

class TestPlatformAdapter:
    def test_get_platform_spec_all_platforms(self):
        for plat in (
            "youtube_shorts",
            "youtube_long",
            "instagram_reels",
            "instagram_stories",
            "instagram_carousel",
            "facebook_reels",
            "facebook_feed",
            "whatsapp_status",
        ):
            spec = platform_adapter.get_platform_spec(plat)
            assert isinstance(spec, dict)
            assert "width" in spec and "height" in spec

    def test_truncate_word_safe_english_and_indic(self):
        text = "Discipline beats motivation every single morning without exception"
        trimmed = platform_adapter.truncate_word_safe(text, 35)
        assert len(trimmed) <= 35
        assert trimmed.endswith("...")
        # Must not cut inside the word 'motivation' or 'every'
        core = trimmed[:-3].rstrip()
        assert text.startswith(core)
        assert text[len(core):len(core) + 1] in ("", " ", "\n")

        hi_text = "सच्चा अनुशासन हर सुबह एक छोटे नियम से शुरू होता है और जीवन बदल देता है"
        hi_trimmed = platform_adapter.truncate_word_safe(hi_text, 40)
        assert len(hi_trimmed) <= 40

        gu_text = "સાચું શિસ્ત દરરોજ સવારે એક નાના નિયમથી શરૂ થાય છે અને જીવન બદલે છે"
        gu_trimmed = platform_adapter.truncate_word_safe(gu_text, 40)
        assert len(gu_trimmed) <= 40

    def test_strip_cross_platform_artifacts_and_urls(self):
        raw = (
            "5 AM focus reset! Subscribe below for more tips. "
            "Link in bio: https://example.com/reset #Shorts #YouTubeShorts #Focus"
        )
        cleaned, removed = platform_adapter.strip_cross_platform_artifacts(raw, "facebook_reels")
        assert "#Shorts" not in cleaned
        assert "#YouTubeShorts" not in cleaned
        assert "Subscribe below" not in cleaned
        assert "https://example.com/reset" not in cleaned
        assert len(removed) >= 2

    def test_filter_engagement_bait(self):
        raw = "Build quiet strength every day. Comment YES if you agree! Like if you agree. Tag a friend who needs this."
        cleaned, flags = platform_adapter.filter_engagement_bait(raw)
        low = cleaned.lower()
        assert "comment yes" not in low
        assert "like if you agree" not in low
        assert "tag a friend" not in low
        assert len(flags) >= 1

    def test_instagram_5_hashtag_cap_and_spam_removal(self):
        raw = (
            "Stop waiting for Monday — start a 5-minute morning reset today. #Shorts\n"
            "#explore #instagood #fyp #viral #Discipline #Stoicism #Focus #MorningRoutine #Habits #Mindset"
        )
        res = platform_adapter.adapt_caption(raw, "instagram_reels", lang="en")
        assert "#Shorts" not in res["caption"]
        assert len(res["hashtags"]) <= 5
        for spam in ("#explore", "#instagood", "#fyp", "#viral"):
            assert spam not in [t.lower() for t in res["hashtags"]]
        assert not res["caption"].startswith("#")
        assert not res["caption"].startswith("@")

    def test_facebook_125_char_hook_and_link_to_comment1(self):
        raw = (
            "Why your brain quits after 10 minutes — and the 2-minute dopamine reset that restores calm focus. "
            "Read the full protocol at https://example.com/protocol today! Comment YES to unlock. #Shorts #Focus #Mindset #Discipline #ExtraTag"
        )
        res = platform_adapter.adapt_caption(raw, "facebook_reels", lang="en")
        assert res["hook_chars"] <= 125
        assert "https://example.com/protocol" not in res["caption"]
        assert "https://example.com/protocol" in res["first_comment"]
        assert "comment yes" not in res["caption"].lower()
        assert len(res["hashtags"]) <= 3

    def test_whatsapp_zero_tag_short_copy(self):
        raw = (
            "Quiet discipline wins every morning. Start small, stay consistent, and share this calm reminder. "
            "#Shorts #Discipline #Mindset #Stoicism https://example.com/x"
        )
        res = platform_adapter.adapt_caption(raw, "whatsapp_status", lang="en")
        assert res["hashtags"] == []
        assert "#" not in res["caption"]
        assert "https://example.com/x" not in res["caption"]
        assert len(res["caption"]) <= 140

    def test_ai_disclosure_dec_2_2026_policy(self):
        meta_plain = platform_adapter.build_ai_disclosure_meta(
            is_photorealistic_ai=False, has_realistic_ai_audio=False, platform="instagram_reels"
        )
        assert meta_plain["ai_disclosure_required"] is False

        meta_ai = platform_adapter.build_ai_disclosure_meta(
            is_photorealistic_ai=True, has_realistic_ai_audio=False, platform="instagram_reels"
        )
        assert meta_ai["ai_disclosure_required"] is True
        assert meta_ai["policy_effective"] == "2026-12-02"

        adapted = platform_adapter.adapt_caption(
            "Stoic clarity for chaotic mornings.",
            "instagram_reels",
            has_realistic_ai_audio=True,
            include_ai_disclosure=True,
        )
        assert adapted["ai_disclosure_required"] is True
        assert adapted["ai_disclosure_note"]

    def test_build_carousel_slides_4x5(self):
        slides = platform_adapter.build_carousel_slides(
            title="3 Dopamine Rules That Rebuild Focus",
            points=[
                "Delay phone scrolling for 30 minutes after waking.",
                "Do one hard task before opening messages.",
                "Take a 10-minute silent walk without headphones.",
            ],
            cta="Save this protocol for tomorrow morning.",
            lang="en",
        )
        assert len(slides) == 5
        assert slides[0]["width"] == 1080
        assert slides[0]["height"] == 1350
        assert slides[0]["ratio"] == "4:5"
        assert "3 Dopamine Rules" in slides[0]["headline"]
        assert "Save" in slides[-1]["body"] or "Save" in slides[-1]["headline"] or slides[-1].get("type") == "cta"

    def test_keep_contact_preserved_verbatim_and_en_hi_gu(self):
        contact = "Call: 8490001582 (Kalol)"
        for lang, text in (
            ("en", "Royal Enfield tappet tune saves fuel on Kalol highways."),
            ("hi", "रॉयल एनफील्ड की सही सर्विस से माइलेज और दम दोनों बढ़ते हैं।"),
            ("gu", "રોયલ એનફિલ્ડની સમયસર સર્વિસથી ઉત્તમ પરફોર્મન્સ મળે છે."),
        ):
            res = platform_adapter.adapt_caption(
                text,
                "instagram_reels",
                lang=lang,
                keep_contact=contact,
                brand_mode="chamunda",
            )
            assert contact in res["caption"]


# ---------------------------------------------------------------------------
# 3. growth/social_analytics.py
# ---------------------------------------------------------------------------

class TestSocialAnalyticsOverhaul:
    def test_ig_fb_total_sum_isolation_and_carousel_inclusion(self):
        from growth.social_analytics import SocialGrowthEngine

        engine = SocialGrowthEngine(api_key="dummy-key")
        ig_data = {
            "account": {"username": "royal_chamunda_auto", "followers": 600, "media_count": 120},
            "posts": [
                {"id": "r1", "product_type": "clips", "media_type": 2, "views": 2400, "likes": 150, "comments": 8, "hashtags": ["#royalenfield"]},
                {"id": "p1", "product_type": "feed", "media_type": 1, "views": 0, "likes": 10, "comments": 1, "hashtags": ["#royalenfield"]},
                {"id": "c1", "product_type": "carousel_container", "media_type": 8, "views": 0, "likes": 30, "comments": 4, "hashtags": ["#classic350"]},
            ],
        }
        fb_data = {
            "connected": True,
            "posts": [
                {"id": "fb1", "product_type": "page_post", "views": 5000, "likes": 999, "comments": 50, "shares": 40, "hashtags": ["#fb"]},
            ],
        }
        summary = engine._summarize_social(ig_data, fb_data, {"delivery": {}, "recent_campaigns": []})
        ig_stats = summary["instagram_stats"]

        # BUG FIX: FB totals must NOT pollute instagram_stats totals
        assert ig_stats["total_recent_views"] == 2400
        assert ig_stats["total_recent_likes"] == 190
        assert summary["facebook_stats"]["total_views"] == 5000
        assert summary["facebook_stats"]["total_likes"] == 999

        # BUG FIX: Carousel (media_type == 8) included in feed stats + tracked separately
        assert ig_stats["recent_reels_avg_views"] == 2400.0
        assert ig_stats["recent_reels_avg_likes"] == 150.0
        assert ig_stats["recent_feed_avg_likes"] == 20.0  # (10 + 30) / 2
        assert ig_stats["recent_carousel_count"] == 1
        assert ig_stats["recent_carousel_avg_likes"] == 30.0

    def test_ranking_score_rewards_sends_saves_and_completion(self):
        from growth.social_analytics import SocialGrowthEngine

        engine = SocialGrowthEngine(api_key="dummy-key")
        ig_data = {
            "account": {"username": "growth_mindset", "followers": 1000},
            "posts": [
                {
                    "id": "vanity",
                    "product_type": "clips",
                    "media_type": 2,
                    "views": 1000,
                    "likes": 40,
                    "comments": 1,
                    "shares": 0,
                    "saved": 0,
                    "reach": 1000,
                    "avg_watch_time_sec": 3.0,
                    "completion_rate": 0.12,
                    "skip_rate_3s": 72.0,
                    "hashtags": ["#explore", "#discipline"],
                },
                {
                    "id": "viral_send",
                    "product_type": "clips",
                    "media_type": 2,
                    "views": 950,
                    "likes": 45,
                    "comments": 5,
                    "shares": 35,
                    "saved": 40,
                    "reach": 900,
                    "avg_watch_time_sec": 22.0,
                    "completion_rate": 0.68,
                    "skip_rate_3s": 34.0,
                    "hashtags": ["#stoicism", "#discipline"],
                },
            ],
        }
        summary = engine._summarize_social(ig_data, {}, {})
        assert summary["top_posts"][0]["id"] == "viral_send"
        assert summary["instagram_stats"]["avg_sends_per_reach"] > 0
        assert "#explore" not in summary["top_hashtags"]

    def test_adaptive_underperformers_and_5_hashtag_cap_in_evolve(self):
        from growth.social_analytics import SocialGrowthEngine

        with tempfile.TemporaryDirectory() as tmpdir:
            engine = SocialGrowthEngine(api_key="dummy-key", brand_mode="growth")
            engine.memory_file = Path(tmpdir) / "social_growth.json"
            mem_default = engine.load_social_memory()
            assert mem_default["brand_mode"] == "growth"
            assert len(mem_default["top_hashtags"]) <= 5

            ig_data = {
                "connected": True,
                "account": {"username": "mindset_lab", "followers": 2500},
                "posts": [
                    {"id": "p1", "product_type": "clips", "media_type": 2, "views": 5000, "likes": 300, "shares": 80, "saved": 60, "hashtags": ["#stoicism"]},
                    {"id": "p2", "product_type": "clips", "media_type": 2, "views": 4200, "likes": 260, "shares": 60, "saved": 45, "hashtags": ["#discipline"]},
                    {"id": "p3", "product_type": "clips", "media_type": 2, "views": 3800, "likes": 220, "shares": 50, "saved": 40, "hashtags": ["#focus"]},
                    {"id": "p4", "product_type": "clips", "media_type": 2, "views": 500, "likes": 25, "shares": 1, "saved": 0, "hashtags": ["#random"]},
                ],
            }
            summary = engine._summarize_social(ig_data, {}, {})
            # Even though p4 has 500 views & 25 likes (> old hardcoded 300/20), median-relative gate catches it!
            assert any(p["id"] == "p4" for p in summary["underperformers"])

            captured_prompt = {}

            def _fake_gemini(**kwargs):
                captured_prompt["text"] = kwargs["contents"]
                return (
                    SimpleNamespace(
                        text=json.dumps({
                            "winning_content_angles": ["3-second Stoic pause"],
                            "winning_hook_formulas": ["Frame-0 question hook"],
                            "top_hashtags": ["#Stoicism", "#Discipline", "#explore", "#Focus", "#Habits", "#Mindset", "#Extra"],
                            "caption_rules": ["Hook inside 125 chars"],
                            "visual_and_pacing_rules": ["Skip rate <45%"],
                            "avoid_patterns": ["Engagement bait"],
                            "recommended_daily_angles": ["Dopamine Reset"],
                        })
                    ),
                    "gemini-4-hydrogen",
                )

            with patch.object(engine, "_fetch_instagram_metrics", return_value=ig_data), \
                 patch.object(engine, "_fetch_facebook_metrics", return_value={}), \
                 patch.object(engine, "_collect_local_social_telemetry", return_value={}), \
                 patch("growth.social_analytics.call_gemini_resilient", side_effect=_fake_gemini):
                updated = engine.evolve_social_strategy(force=True)
                assert "MAXIMUM 5" in captured_prompt["text"]
                assert "AI info" in captured_prompt["text"]
                assert "skip_rate_3s" in captured_prompt["text"]
                assert "8 to 12 hashtags" not in captured_prompt["text"]
                assert len(updated["top_hashtags"]) <= 5
                assert "#explore" not in [t.lower() for t in updated["top_hashtags"]]
                ctx = engine.get_social_prompt_context()
                assert "Reels Avg=" in ctx


# ---------------------------------------------------------------------------
# 4. syndication/festival_detector.py
# ---------------------------------------------------------------------------

class TestFestivalDetectorOverhaul:
    def test_dhanteras_hindi_typo_fixed_and_2027_calendar(self):
        from syndication.festival_detector import CURATED_FESTIVALS, FestivalDetector, FestivalInfo

        dhanteras_2026 = CURATED_FESTIVALS["2026-11-06"]
        assert "धन्वंतरि" in dhanteras_2026["hi"]
        # Gujarati vowel sign 'િ' (\u0abf) must NOT appear in Hindi text
        assert "\u0abf" not in dhanteras_2026["hi"]

        # Expanded 2027 coverage
        dates_2027 = [d for d in CURATED_FESTIVALS if d.startswith("2027-")]
        assert len(dates_2027) >= 5

        # Optional fields have safe defaults
        info = FestivalInfo(
            is_festival=True,
            festival_name="Test Fest",
            date_str="2026-12-27",
            significance="Test",
            motorcycle_theme="Theme",
            greeting_headline="Headline",
            blessing_message_hi="हाय",
            blessing_message_gu="નમસ્તે",
            blessing_message_en="Hello",
        )
        assert hasattr(info, "hook_angle")
        assert hasattr(info, "share_cta")
        assert hasattr(info, "poll_question")
        assert hasattr(info, "mindset_tie_in")

        # Lead-time check (2-3 days ahead)
        det = FestivalDetector(api_key=None)
        upcoming = det.is_upcoming_festival(days_ahead=3, start_date=datetime.date(2026, 11, 4))
        assert isinstance(upcoming, list)
        assert any("Dhanteras" in str(item.get("name", item)) for item in upcoming)


# ---------------------------------------------------------------------------
# 5. festival_creator, story_watcher, social_queue, api_uploader, browser_uploader, social_manager
# ---------------------------------------------------------------------------

class TestSocialPipelineIntegrations:
    def test_festival_creator_chamunda_compat_and_growth_mode(self):
        from syndication.festival_creator import ChamundaFestivalCreator
        from syndication.festival_detector import FestivalInfo

        fest = FestivalInfo(
            is_festival=True,
            festival_name="Chamunda Special",
            date_str="2026-12-27",
            significance="RE care",
            motorcycle_theme="Classic 350",
            greeting_headline="Classic 350 Care",
            blessing_message_hi="हाय",
            blessing_message_gu="નમસ્તે",
            blessing_message_en="Ride proud!",
        )

        # Chamunda backward-compat contract (#BulletKalol + 8490001582)
        with patch("syndication.festival_creator.VideoAssembler"), \
             patch("syndication.festival_creator.get_ffmpeg_binary", return_value="ffmpeg"), \
             patch("growth.social_analytics.SocialGrowthEngine.load_social_memory", return_value={
                 "top_hashtags": ["#BulletKalol", "#RoyalEnfieldGujarat"],
                 "recommended_daily_angles": ["Clutch Plate Life Check"],
             }), \
             patch("syndication.festival_creator.call_gemini_resilient", return_value=(
                 SimpleNamespace(text="Save this Royal Enfield check before your next highway ride!"),
                 "gemini-4-hydrogen",
             )):
            creator = ChamundaFestivalCreator(api_key="dummy-key")
            cap = creator.generate_caption(fest, lang="en")
            assert "#BulletKalol" in cap
            assert "8490001582" in cap

        # Growth mode: hook-first, <=5 hashtags, no Chamunda phone
        with patch("syndication.festival_creator.VideoAssembler"), \
             patch("syndication.festival_creator.get_ffmpeg_binary", return_value="ffmpeg"), \
             patch.object(config, "SOCIAL_BRAND_MODE", "growth"), \
             patch("growth.social_analytics.SocialGrowthEngine.load_social_memory", return_value={
                 "top_hashtags": ["#Discipline", "#Stoicism", "#Focus", "#Habits", "#Mindset", "#Extra1", "#Extra2"],
             }), \
             patch("syndication.festival_creator.call_gemini_resilient", return_value=(
                 SimpleNamespace(text="One quiet morning habit builds unstoppable self-control."),
                 "gemini-4-hydrogen",
             )):
            creator_g = ChamundaFestivalCreator(api_key="dummy-key")
            cap_g = creator_g.generate_caption(fest, lang="en")
            assert "8490001582" not in cap_g
            import re
            tags = re.findall(r"#\w+", cap_g)
            assert len(tags) <= 5

    def test_story_watcher_gemini_filename_no_chamunda_phone(self):
        from syndication.story_watcher import StoryWatcher

        with tempfile.TemporaryDirectory() as tmpdir:
            watcher = StoryWatcher(story_dir=Path(tmpdir))
            cap = watcher._build_default_caption(Path(tmpdir) / "gemini_generated_mindset.png", brand_mode="auto")
            assert "8490001582" not in cap
            assert "chamunda" not in cap.lower()

    def test_social_queue_sweep_force_and_retention_and_growth_fallback(self):
        from syndication.social_queue import SocialQueueManager, _default_fallback_caption

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            with patch.object(config, "OUTPUT_DIR", tmp / "output"), \
                 patch.object(config, "BASE_DIR", tmp):
                qm = SocialQueueManager()
                media = qm.story_dir / "old_story.jpg"
                media.write_bytes(b"img_bytes_12345")

                qm.enqueue_failed(
                    media_path=media,
                    caption="Mindset reset",
                    target_platforms=["instagram", "facebook", "whatsapp"],
                    metadata={
                        "platform_captions": {"whatsapp": "Short WA copy"},
                        "ai_disclosure_required": True,
                    },
                )
                items = qm.load_queue()
                assert items[0]["platform_captions"]["whatsapp"] == "Short WA copy"
                assert items[0]["ai_disclosure_required"] is True

                # Age item beyond 48h — must remain PENDING (no ARCHIVED_STALE / EXPIRED)
                items[0]["created_at"] = "2026-10-01 09:00:00"
                qm.save_queue(items)
                pending = qm.get_pending_items()
                assert len(pending) == 1
                assert pending[0]["status"] == "PENDING"

                # sweep_and_publish_all_leftover_stories(force=True) must NOT raise TypeError
                mock_api = MagicMock()
                mock_api.post_instagram_direct.return_value = {"status": "PUBLISHED"}
                mock_api.post_facebook_direct.return_value = {"status": "PUBLISHED"}
                mock_api.post_whatsapp_direct.return_value = {"status": "PUBLISHED"}
                qm.api_uploader = mock_api
                with patch("syndication.social_queue.BrowserUploader"):
                    res = qm.sweep_and_publish_all_leftover_stories(force=True)
                    assert res["completed_count"] == 1

                # Growth fallback avoids Chamunda tags
                with patch.object(config, "SOCIAL_BRAND_MODE", "growth"):
                    fb_cap = _default_fallback_caption(Path("morning_focus.jpg"))
                    assert "chamunda" not in fb_cap.lower()
                    assert "royal enfield" not in fb_cap.lower()

    def test_api_uploader_wa_mime_and_reel_contract(self):
        from syndication.api_uploader import DirectSocialApiUploader, detect_media_mime_type

        assert detect_media_mime_type(Path("card.png")) == "image/png"
        assert detect_media_mime_type(Path("card.webp")) == "image/webp"
        assert detect_media_mime_type(Path("card.jpg")) == "image/jpeg"
        assert detect_media_mime_type(Path("reel.mp4")) == "video/mp4"

        uploader = DirectSocialApiUploader()
        mock_cl = MagicMock()
        mock_cl.clip_upload.return_value = SimpleNamespace(pk="999", code="REEL123")
        with patch.object(uploader, "get_instagram_client", return_value=mock_cl):
            res = uploader.post_instagram_reel_direct(Path("/tmp/fake_reel.mp4"), "Test Reel")
            assert res["status"] == "PUBLISHED"
            assert res["url"] == "https://www.instagram.com/reel/REEL123/"

        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            f.flush()
            captured = {}

            def _fake_post(url, headers=None, data=None, files=None, json=None, timeout=None):
                if url.endswith("/media"):
                    captured["mime"] = files["file"][2]
                    captured["data_type"] = data["type"]
                    return SimpleNamespace(status_code=200, json=lambda: {"id": "MID1"}, text="ok")
                return SimpleNamespace(status_code=200, json=lambda: {"messages": [{"id": "1"}]}, text="ok")

            with patch.object(uploader.auth, "get_meta_credentials", return_value={
                "wa_token": "tok", "wa_phone_id": "123", "wa_target_phone": "919999999999"
            }), patch("syndication.api_uploader.requests.post", side_effect=_fake_post):
                out = uploader.post_whatsapp_direct(Path(f.name), "PNG test")
                assert out["status"] == "PUBLISHED"
                assert captured["mime"] == "image/png"
                assert captured["data_type"] == "image/png"

    def test_browser_uploader_word_safe_truncation(self):
        from syndication.browser_uploader import _truncate_caption_safe

        long_cap = "Discipline beats raw motivation every single morning when nobody is watching your daily habits"
        out = _truncate_caption_safe(long_cap, 45, "Instagram Web")
        assert len(out) <= 45
        assert out.endswith("...")
        prefix = out[:-3].rstrip()
        assert long_cap.startswith(prefix)
        assert long_cap[len(prefix):len(prefix) + 1] in ("", " ")

    def test_social_manager_action_logs_unknown_status_and_shorts_strip(self):
        from syndication.social_manager import SocialManager

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            vid = tmp / "focus_clip.mp4"
            vid.write_bytes(b"mp4data")

            with patch.object(config, "OUTPUT_DIR", tmp):
                mgr = SocialManager.__new__(SocialManager)
                mgr.history_file = tmp / "social_history.json"
                mgr.history = []
                mgr.api_uploader = MagicMock()
                mgr.uploader = MagicMock()

                # Return dict missing "status" key to confirm default is "UNKNOWN", not "SUCCESS"
                mgr.api_uploader.post_instagram_direct.return_value = {"status": "PUBLISHED"}
                mgr.api_uploader.post_facebook_direct.return_value = {"status": "SKIPPED"}
                mgr.uploader.post_facebook_story.return_value = {}
                mgr.api_uploader.post_whatsapp_direct.return_value = {"status": "PUBLISHED"}

                with patch("syndication.social_manager.time.sleep"):
                    mgr.publish_single_media(vid, caption="Morning discipline #Shorts #Stoicism")

                ig_sent_caption = mgr.api_uploader.post_instagram_direct.call_args[0][1]
                assert "#Shorts" not in ig_sent_caption

                by_plat = {e["platform"]: e for e in mgr.history}
                assert by_plat["instagram"]["action"] == "publish_reel"
                assert by_plat["facebook"]["action"] == "publish_reel"
                assert by_plat["facebook"]["status"] == "UNKNOWN"
