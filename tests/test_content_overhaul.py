"""Comprehensive pure-Python & mocked pytest suite verifying the 2026 content overhaul."""

import importlib.util
import inspect
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_module_from_path(name: str, rel_path: str):
    """Loads a standalone skill script cleanly by file path."""
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader, f"Could not load spec for {rel_path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_missing_dep_stubs() -> dict:
    """Builds minimal stubs ONLY for third-party libs absent in slim test environments."""
    stubs = {}

    if importlib.util.find_spec("dotenv") is None:
        dotenv = types.ModuleType("dotenv")
        dotenv.load_dotenv = lambda *a, **kw: False
        dotenv.set_key = lambda *a, **kw: None
        stubs["dotenv"] = dotenv

    if importlib.util.find_spec("requests") is None:
        req = types.ModuleType("requests")
        req.__path__ = []
        req.get = MagicMock()
        req.post = MagicMock()
        req.Session = MagicMock
        req.exceptions = types.SimpleNamespace(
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

    if importlib.util.find_spec("urllib3") is None:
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

    if importlib.util.find_spec("google") is None:
        google = types.ModuleType("google")
        google.__path__ = []
        genai = types.ModuleType("google.genai")
        genai.Client = MagicMock
        genai_types = types.ModuleType("google.genai.types")
        genai_types.GenerateContentConfig = lambda **kw: types.SimpleNamespace(**kw)
        genai_types.HttpOptions = lambda **kw: types.SimpleNamespace(**kw)
        genai_types.HttpRetryOptions = lambda **kw: types.SimpleNamespace(**kw)
        genai.types = genai_types
        google.genai = genai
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
        stubs["google"] = google
        stubs["google.genai"] = genai
        stubs["google.genai.types"] = genai_types
        stubs["google.oauth2"] = google_oauth
        stubs["google.oauth2.credentials"] = google_creds
        stubs["google.auth"] = google_auth
        stubs["google.auth.exceptions"] = google_auth_exc
        stubs["google.auth.transport"] = google_auth_transport
        stubs["google.auth.transport.requests"] = google_auth_req

    if importlib.util.find_spec("googleapiclient") is None:
        gapi = types.ModuleType("googleapiclient")
        gapi.__path__ = []
        disc = types.ModuleType("googleapiclient.discovery")
        disc.build = MagicMock()
        http = types.ModuleType("googleapiclient.http")
        http.MediaFileUpload = MagicMock
        errors = types.ModuleType("googleapiclient.errors")
        errors.HttpError = type("HttpError", (Exception,), {})
        stubs["googleapiclient"] = gapi
        stubs["googleapiclient.discovery"] = disc
        stubs["googleapiclient.http"] = http
        stubs["googleapiclient.errors"] = errors

    if importlib.util.find_spec("google_auth_oauthlib") is None:
        gao = types.ModuleType("google_auth_oauthlib")
        gao.__path__ = []
        flow = types.ModuleType("google_auth_oauthlib.flow")
        flow.InstalledAppFlow = MagicMock
        stubs["google_auth_oauthlib"] = gao
        stubs["google_auth_oauthlib.flow"] = flow

    if importlib.util.find_spec("edge_tts") is None:
        et = types.ModuleType("edge_tts")
        et.Communicate = MagicMock
        stubs["edge_tts"] = et

    if importlib.util.find_spec("gtts") is None:
        gtts = types.ModuleType("gtts")
        gtts.gTTS = MagicMock
        stubs["gtts"] = gtts

    if importlib.util.find_spec("imageio_ffmpeg") is None:
        iof = types.ModuleType("imageio_ffmpeg")
        iof.get_ffmpeg_exe = lambda: "ffmpeg"
        stubs["imageio_ffmpeg"] = iof

    if importlib.util.find_spec("rich") is None:
        rich = types.ModuleType("rich")
        rich.__path__ = []
        stubs["rich"] = rich

    return stubs


# ---------------------------------------------------------------------------
# 1. analytics_feedback: backward compat + 2026 VVSA/APV/engaged_views/archetypes
# ---------------------------------------------------------------------------
def test_analytics_feedback_legacy_and_2026_metrics(tmp_path):
    from growth.analytics_feedback import (
        record_video_metrics,
        get_top_archetypes,
        load_feedback_summary,
    )

    mfile = tmp_path / "metrics.json"
    # Legacy call signature: 40% CTR + 60% retention
    res1 = record_video_metrics(mfile, "v1", "Stoic Calm", "Stoicism", 1000, 6.0, 70.0)
    assert res1["videos"][0]["performance_score"] == round(6.0 * 0.4 + 70.0 * 0.6, 2)
    assert res1["top_topics"] == ["Stoicism"]

    # 2026 Shorts metrics with VVSA, APV (>100% loop), engaged_views, and archetype
    res2 = record_video_metrics(
        mfile,
        "v2",
        "Why Phones Kill Focus",
        "Dopamine Reset",
        5000,
        7.5,
        82.0,
        vvsa_percent=81.0,
        apv_percent=108.0,
        engaged_views=3900,
        content_format="shorts",
        archetype="Stop/Negative Warning",
    )
    assert res2["top_topics"][0] == "Dopamine Reset"
    v2 = next(v for v in res2["videos"] if v["video_id"] == "v2")
    assert v2["performance_score"] == round(81.0 * 0.40 + 108.0 * 0.45 + 7.5 * 0.15, 2)
    assert v2["engaged_views"] == 3900
    assert v2["archetype"] == "Stop/Negative Warning"

    # Second archetype lower score
    record_video_metrics(
        mfile,
        "v3",
        "Eagle Focus Rule",
        "Nature Metaphors",
        2200,
        5.5,
        68.0,
        vvsa_percent=62.0,
        apv_percent=74.0,
        engaged_views=1400,
        content_format="shorts",
        archetype="Biological/Nature Curiosity",
    )

    # Deduplicated top_topics & ranked top archetypes
    record_video_metrics(
        mfile,
        "v4",
        "Dopamine Morning Trap",
        "dopamine reset",
        4000,
        8.0,
        85.0,
        vvsa_percent=79.0,
        apv_percent=102.0,
        archetype="Stop/Negative Warning",
    )
    summary = load_feedback_summary(mfile)
    assert summary["total_recorded"] == 4
    assert summary["total_engaged_views"] == 5300
    assert summary["avg_vvsa_percent"] is not None
    assert summary["avg_apv_percent"] is not None
    # Case-insensitive dedupe
    assert len([t for t in summary["top_topics"] if t.lower() == "dopamine reset"]) == 1
    top_arch = get_top_archetypes(mfile, limit=2)
    assert top_arch[0] == "Stop/Negative Warning"
    assert "Biological/Nature Curiosity" in top_arch

    # Missing file never crashes
    empty_summary = load_feedback_summary(tmp_path / "missing.json")
    assert empty_summary["total_recorded"] == 0
    assert get_top_archetypes(tmp_path / "missing.json") == []


# ---------------------------------------------------------------------------
# 2. growth_engine: fuzzy saturated_titles, archetype rotation & prompt context
# ---------------------------------------------------------------------------
def test_growth_engine_fuzzy_saturation_and_rotation(tmp_path):
    stubs = _make_missing_dep_stubs()
    with patch.dict(sys.modules, stubs):
        sys.modules.pop("growth.growth_engine", None)
        from growth.growth_engine import (
            GrowthEngine,
            _cluster_saturated_titles,
            _title_similarity,
            SHORTS_NARRATIVE_ARCHETYPES,
            LONG_FORM_NARRATIVE_ARCHETYPES,
        )

        # Near-duplicate titles differing only in punctuation/hashtags/case
        sim = _title_similarity(
            "Stop Checking Your Phone Every Morning! #Shorts",
            "stop checking your phone every morning #stoicism",
        )
        assert sim == 1.0

        sim_fuzzy = _title_similarity(
            "Why Morning Phone Scrolling Destroys Focus",
            "Morning Phone Scrolling Destroys Your Focus Today",
        )
        assert sim_fuzzy >= 0.65

        reps, extra = _cluster_saturated_titles([
            "Stop Checking Your Phone Every Morning! #Shorts",
            "stop checking your phone every morning #discipline",
            "Why Eagles Never Fight Crows",
            "Eagles Never Fight Crows on Ground #Shorts",
        ])
        assert len(reps) == 2
        assert extra == 2

        engine = GrowthEngine(api_key="")
        engine.memory_file = tmp_path / "channel_growth.json"
        engine.feedback_file = tmp_path / "analytics_feedback.json"

        # Seed rich run metadata
        run_dir = tmp_path / "run_trilingual_20261227_090000"
        run_dir.mkdir(parents=True)
        (run_dir / "summary.json").write_text(
            json.dumps({
                "topic": "Morning Dopamine Discipline",
                "hook_archetype": "Stop/Negative Warning",
                "narrative_archetype": "Stop/Negative Warning",
                "variant_style": "split_contrast",
                "durations_sec": {"en": 38.5, "hi": 41.0, "gu": 40.2},
                "ab_variants": [{"variant": "A", "title": "Stop Scrolling First Thing"}],
                "youtube": {
                    "en": {"video_id": "yt_en_1"},
                    "hi": {"video_id": "yt_hi_1"},
                    "gu": {"video_id": "yt_gu_1"},
                },
            }),
            encoding="utf-8",
        )

        # Seed feedback loop file
        from growth.analytics_feedback import record_video_metrics
        record_video_metrics(
            engine.feedback_file,
            "yt_en_1",
            "Morning Dopamine Reset",
            "Morning Dopamine Discipline",
            3200,
            7.4,
            80.0,
            vvsa_percent=78.0,
            apv_percent=104.0,
            archetype="Stop/Negative Warning",
        )

        with patch("growth.growth_engine.config.OUTPUT_DIR", tmp_path):
            local_meta = engine._collect_local_run_metadata()
            assert local_meta["yt_en_1"]["duration_sec"] == 38.5
            assert local_meta["yt_hi_1"]["narrative_archetype"] == "Stop/Negative Warning"
            assert local_meta["yt_gu_1"]["variant_style"] == "split_contrast"

            summary = engine._summarize_analytics([
                {
                    "video_id": "a1",
                    "title": "Why Morning Scrolling Kills Focus #Shorts",
                    "format": "short",
                    "lang": "en",
                    "duration_sec": 36,
                    "views": 100,
                    "likes": 5,
                    "comments": 1,
                    "watch_minutes": 40.0,
                    "narrative_archetype": "Stop/Negative Warning",
                },
                {
                    "video_id": "a2",
                    "title": "Why morning scrolling kills focus!",
                    "format": "short",
                    "lang": "en",
                    "duration_sec": 38,
                    "views": 0,
                    "likes": 0,
                    "comments": 0,
                    "watch_minutes": 0.0,
                    "narrative_archetype": "Stop/Negative Warning",
                },
            ])
            assert summary["channel_stats"]["duplicate_title_uploads"] == 1
            assert len(summary["saturated_titles"]) == 1
            assert summary["archetype_usage"]["Stop/Negative Warning"] == 2

            # Rotation picks least-used archetype
            next_short_arch = engine.recommend_next_archetype("shorts", memory=summary)
            assert next_short_arch in SHORTS_NARRATIVE_ARCHETYPES
            assert next_short_arch != "Stop/Negative Warning"

            next_long_arch = engine.recommend_next_archetype("long", memory=summary)
            assert next_long_arch in LONG_FORM_NARRATIVE_ARCHETYPES

            shorts_ctx = engine.get_growth_prompt_context("shorts")
            assert "VVSA" in shorts_ctx
            assert "58s" in shorts_ctx
            assert "Morning Dopamine Discipline" in shorts_ctx

            long_ctx = engine.get_growth_prompt_context("long")
            assert "30-50 chars" in long_ctx
            assert "NO ALL CAPS" in long_ctx
            assert "Satisfaction > raw watch time" in long_ctx


# ---------------------------------------------------------------------------
# 3. evolution_engine: no Royal Enfield bleed in default journal & notifier route
# ---------------------------------------------------------------------------
def test_evolution_engine_business_agnostic_and_notifier(tmp_path):
    from growth.evolution_engine import EvolutionEngine

    evo = EvolutionEngine(api_key="")
    evo.journal_file = tmp_path / "evolution_journal.json"
    journal = evo.load_journal()

    raw = json.dumps(journal).lower()
    assert "royal enfield" not in raw
    assert "chamunda" not in raw
    assert len(journal["mutated_narrative_archetypes"]) >= 3

    sparks = evo.generate_surprise_sparks(force_refresh=True)
    assert len(sparks) == 3
    sparks_raw = json.dumps(sparks).lower()
    assert "royal enfield" not in sparks_raw
    assert "chamunda" not in sparks_raw

    # Only include automotive spark when explicitly requested in context/topic
    auto_sparks = evo.generate_surprise_sparks(force_refresh=True, topic="Royal Enfield Classic 350 care")
    assert any(s.get("category") == "royal_enfield" for s in auto_sparks)

    insights = evo.get_evolution_insights()
    assert insights["mutated_hook_formulas"]
    assert insights["mutated_narrative_archetypes"]

    # Confirm execute_spark_idea routes notifications via growth.notifier (not raw subprocess notify-send)
    fake_notifier = MagicMock()
    with patch("growth.notifier.notifier", fake_notifier), patch("threading.Thread"):
        res = evo.execute_spark_idea(sparks[0]["id"])
    assert res["status"] == "OK"
    fake_notifier.send.assert_called_once()


# ---------------------------------------------------------------------------
# 4. agent.py helpers: real chapters, #Shorts strip, alignment guard, 58s gate
# ---------------------------------------------------------------------------
def test_agent_chapters_shorts_strip_and_alignment_guard(tmp_path):
    pytest.importorskip("pydantic")
    pytest.importorskip("PIL")
    stubs = _make_missing_dep_stubs()
    with patch.dict(sys.modules, stubs):
        sys.modules.pop("agent", None)
        import agent as agent_mod

        # Valid 16:9 chapter recomputation replacing drifted old timestamps
        old_desc = (
            "Learn how dopamine really controls daily focus.\n\n"
            "Chapters:\n"
            "00:00 Old Intro\n"
            "02:00 Old Wrong Point\n"
            "05:00 Old Outro\n\n"
            "Subscribe for weekly essays."
        )
        scenes = [
            {"heading": "The Dopamine Baseline Trap", "narration": "Most people miss this."},
            {"heading": "Why Trying Harder Backfires", "narration": "Friction destroys willpower."},
            {"heading": "The 20-Minute Reset Protocol", "narration": "Start with boredom."},
        ]
        audios = [
            {"duration": 18.4},
            {"duration": 24.7},
            {"duration": 31.2},
        ]
        updated = agent_mod._recompute_chapters_description(old_desc, audios, scenes)
        assert "00:00 The Dopamine Baseline Trap" in updated
        assert "00:18 Why Trying Harder Backfires" in updated
        assert "00:43 The 20-Minute Reset Protocol" in updated
        assert "Old Wrong Point" not in updated
        assert "Subscribe for weekly essays." in updated

        # Too-short total duration (<30s) or <3 chapters leaves description unchanged
        short_desc = "Quick video summary."
        assert agent_mod._recompute_chapters_description(short_desc, [{"duration": 5}, {"duration": 5}], scenes[:2]) == short_desc

        # Strip #Shorts and hashtags cleanly for 16:9 topic handoff
        assert agent_mod._strip_shorts_hashtags("Stop Scrolling First Thing #Shorts #Mindset") == "Stop Scrolling First Thing"
        assert agent_mod._strip_shorts_hashtags("Stoic Calm Rules #shorts") == "Stoic Calm Rules"

        # Trilingual mismatch guard never raises IndexError
        hi_audios = [{"duration": 5.0}, {"duration": 6.0}, {"duration": 5.0}, {"duration": 7.0}, {"duration": 4.0}]
        imgs = [Path("/tmp/s0.jpg"), Path("/tmp/s1.jpg"), Path("/tmp/s2.jpg")]
        aligned = agent_mod._align_scene_visuals(hi_audios, imgs, lang_code="hi")
        assert len(aligned) == 5
        assert all(a["image_path"] in imgs for a in aligned)

        # Shorts <=58s duration warning gate
        ok_gate = agent_mod._check_shorts_duration_gate([{"duration": 12.0}, {"duration": 18.0}], lang_code="en")
        assert ok_gate["over_limit"] is False
        over_gate = agent_mod._check_shorts_duration_gate([{"duration": 35.0}, {"duration": 28.0}], lang_code="hi")
        assert over_gate["over_limit"] is True
        assert over_gate["total_duration_sec"] == 63.0

        # Music rotation deterministically cycles across multiple tracks
        m1 = tmp_path / "a_track.mp3"
        m2 = tmp_path / "b_track.mp3"
        m3 = tmp_path / "c_track.mp3"
        for m in (m1, m2, m3):
            m.write_bytes(b"mp3")
        with patch.object(agent_mod.config, "MUSIC_DIR", tmp_path):
            picks = {agent_mod._select_background_music(seed_key=f"topic_{i}").name for i in range(12)}
            assert len(picks) >= 2


# ---------------------------------------------------------------------------
# 5. Safe-zone math, ASS escaping/chunking, thumbnail 1280x720 <2MB, ab_tester
# ---------------------------------------------------------------------------
def test_config_safe_zone_and_ab_tester_rules():
    import config
    from generator.ab_tester import build_ab_variants, select_winning_variant

    sz = getattr(config, "SHORTS_SAFE_ZONE", None)
    assert sz is not None
    assert sz["x_min"] == 48 and sz["x_max"] == 888
    assert sz["y_min"] == 288 and sz["y_max"] == 1248
    assert sz["center_x"] == 468

    variants = build_ab_variants("WHY STOICISM CHANGES EVERYTHING #Shorts")
    assert len(variants) == 3
    for v in variants:
        assert "#" not in v["title"]
        assert 1 <= len(v["title"]) <= 58
        # Ensure education/mindset titles avoid ALL CAPS shouting
        upper_words = [w for w in v["title"].split() if len(w) >= 3 and w.isalpha() and w.isupper()]
        assert not upper_words, f"Unexpected ALL CAPS word in variant: {v['title']}"

    variants[2]["ctr"] = 9.8
    assert select_winning_variant(variants)["variant"] == "C"
    with pytest.raises(ValueError):
        select_winning_variant([])


def test_thumbnail_dimensions_and_size_limit(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    from generator.thumbnail_generator import ThumbnailGenerator

    out_path = tmp_path / "thumb_test.jpg"
    tg = ThumbnailGenerator(api_key="")
    with patch.object(tg, "image_gen", None):
        tg.generate_thumbnail(
            headline="UnbreakableFocusDisciplineCheck",
            visual_prompt="Moody ancient marble statue with warm dramatic rim lighting",
            output_path=out_path,
            accent_phrase="STAY CALM",
            lang="en",
            title="Why Calm Minds Beat Chaos",
            variant_style="split_contrast",
        )
    assert out_path.exists()
    assert out_path.stat().st_size < 2 * 1024 * 1024
    with Image.open(out_path) as im:
        assert im.size == (1280, 720)


def test_ass_escaping_and_chunking(tmp_path):
    stubs = _make_missing_dep_stubs()
    with patch.dict(sys.modules, stubs):
        sys.modules.pop("generator.audio_generator", None)
        from generator.audio_generator import (
            sanitize_ass_text,
            chunk_words_for_captions,
            create_word_highlight_ass,
        )

        cleaned = sanitize_ass_text(r"Hello {world}\test 🔥 now")
        assert "{" not in cleaned and "}" not in cleaned
        assert "\\" not in cleaned
        assert "🔥" not in cleaned

        words = [
            {"word": "Stop", "offset_s": 0.0, "duration_s": 0.3},
            {"word": "scrolling.", "offset_s": 0.3, "duration_s": 0.4},
            {"word": "Your", "offset_s": 0.8, "duration_s": 0.2},
            {"word": "brain", "offset_s": 1.0, "duration_s": 0.3},
            {"word": "needs", "offset_s": 1.3, "duration_s": 0.3},
            {"word": "rest", "offset_s": 1.6, "duration_s": 0.3},
        ]
        chunks = chunk_words_for_captions(words, max_words=3, lang="en")
        assert len(chunks) >= 2
        assert all(1 <= len(c) <= 3 for c in chunks)

        ass_out = tmp_path / "captions.ass"
        create_word_highlight_ass(
            text="Stop scrolling. Your brain needs rest",
            duration=2.0,
            output_ass=ass_out,
            lang="en",
            word_boundaries=words,
            orientation="portrait",
        )
        content = ass_out.read_text(encoding="utf-8")
        assert "Dialogue:" in content
        assert ",48,192," in content


# ---------------------------------------------------------------------------
# 6. script_generator fallback signature & Unicode HI/GU skills linting
# ---------------------------------------------------------------------------
def test_script_generator_fallback_signature():
    pytest.importorskip("pydantic")
    stubs = _make_missing_dep_stubs()
    with patch.dict(sys.modules, stubs):
        sys.modules.pop("generator.script_generator", None)
        from generator.script_generator import ScriptGenerator

        sig = inspect.signature(ScriptGenerator._create_fallback_shorts_script)
        assert "avoid_titles" in sig.parameters


def test_unicode_hindi_gujarati_title_and_faceless_rules():
    title_mod = _load_module_from_path("yt_title_skill", "skills/yt-package/title.py")
    rules_mod = _load_module_from_path("faceless_rules_skill", "skills/faceless-shorts/faceless_rules.py")

    hi_title = "क्यों 90% लोग सुबह थक कर उठते हैं #Shorts"
    gu_title = "કેમ સવારની 1 આદત તમારો આખો દિવસ બગાડે છે #Shorts"

    assert len(title_mod.words(hi_title)) >= 5
    assert len(title_mod.words(gu_title)) >= 5

    # ALL CAPS penalty on English long-form title
    bad_caps_res = title_mod.check("STOP WASTING YOUR ENTIRE LIFE NOW", mode="long")
    good_res = title_mod.check("Why Your Morning Focus Fails (3 Fixes)", mode="long")
    assert any(code == "all-caps" for code, _ in bad_caps_res["issues"])
    assert good_res["score"] >= bad_caps_res["score"]

    # Indic sentence splitting (danda ।) and word extraction
    hi_script = "सुबह उठते ही फोन मत देखिए। यही एक आदत आपका ध्यान तोड़ती है। यही कारण है कि…"
    gu_script = "સવારે ઉઠતા જ ફોન જોશો નહીં. આ 1 આદત તમારું ધ્યાન તોડે છે. કારણ કે…"

    assert len(rules_mod.extract_words(hi_script)) >= 10
    assert len(rules_mod.extract_words(gu_script)) >= 10
    assert len(rules_mod.split_sentences(hi_script)) == 3
    assert rules_mod.has_loop_bridge(hi_script, lang="hi") is True
    assert rules_mod.has_loop_bridge(gu_script, lang="gu") is True
    assert rules_mod.has_loop_bridge("Thanks for watching! Don't forget to subscribe.", lang="en") is False
