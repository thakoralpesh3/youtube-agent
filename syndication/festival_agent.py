"""
Autonomous Festival Social Agent for "Chamunda Automobile Parts & Services".
Specializes in Royal Enfield Only.

Orchestrates:
1. Autonomous festival detection for the current day.
2. Generating branded festive image (poster) and video (Reel/Story).
3. Auto-uploading to Instagram, Facebook, and WhatsApp Stories/Status.
4. Archiving and marking state to prevent duplicate daily runs.
"""

import datetime
import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import config
from syndication.browser_uploader import BrowserUploader
from syndication.festival_creator import ChamundaFestivalCreator, build_story_poll_prompt
from syndication.festival_detector import FestivalDetector, FestivalInfo
from syndication.story_watcher import StoryWatcher
from syndication.daily_limiter import limiter, is_social_upload_window

logger = logging.getLogger("festival_agent")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


def _resolve_social_brand_mode(brand_mode: Optional[str] = None) -> str:
    raw = str(brand_mode or getattr(config, "SOCIAL_BRAND_MODE", "auto") or "auto").strip().lower()
    if raw in ("growth", "mindset", "stoic", "stoicism", "youtube", "creator", "discipline"):
        return "growth"
    return "chamunda"


class FestivalSocialAgent:
    """
    Autonomous Social Agent supporting both Chamunda Automobile (Royal Enfield Only)
    and Growth Mindset / Discipline modes.
    Orchestrates festival detection (plus 2-3 day lead-time awareness), poster/video
    generation, interactive Story poll suggestions, AI disclosure metadata, and
    deduplicated IG/FB/WA publishing.
    """

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None, brand_mode: Optional[str] = None):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.model_name = model_name or config.GEMINI_MODEL
        self.brand_mode = _resolve_social_brand_mode(brand_mode)
        self.detector = FestivalDetector(api_key=self.api_key, model_name=self.model_name)
        self.creator = ChamundaFestivalCreator(api_key=self.api_key, model_name=self.model_name, brand_mode=self.brand_mode)
        self.story_dir = config.BASE_DIR / "Story"
        self.story_dir.mkdir(parents=True, exist_ok=True)
        self.story_watcher = StoryWatcher(story_dir=self.story_dir)
        self.browser_uploader = BrowserUploader()

    def process_story_folder(self, dry_run: bool = False) -> List[Dict[str, Any]]:
        """
        Processes any custom content dropped by the user into the 'Story/' folder.
        Uploads each item to Instagram, Facebook, and WhatsApp Stories/Status,
        running alongside or independently of generated festival content.
        """
        pending_media = self.story_watcher.get_pending_media()
        if not pending_media:
            logger.info("📂 [Story Folder Check] No pending custom story media found in Story/.")
            return []

        logger.info("=" * 65)
        logger.info(f"📂 [Story Folder Upload] Found {len(pending_media)} custom item(s) in Story/ to publish alongside generated content!")
        logger.info("=" * 65)

        results = []
        for media_file in pending_media:
            logger.info(f"🚀 [Story Folder -> Social AI] Processing custom story: {media_file.name}")
            if not dry_run:
                try:
                    success = self.story_watcher.process_file(media_file)
                    results.append({"file": media_file.name, "status": "PUBLISHED" if success else "STORED_FOR_RETRY"})
                except Exception as e:
                    logger.warning(f"⚠️ Error uploading {media_file.name}: {e}")
                    results.append({"file": media_file.name, "status": "ERROR", "error": str(e)})
            else:
                logger.info(f"🧪 [Dry-Run] Would upload {media_file.name} to Instagram, Facebook, and WhatsApp.")
                results.append({"file": media_file.name, "status": "DRY_RUN"})

        return results

    def process_post_folder(self, dry_run: bool = False, force: bool = False) -> List[Dict[str, Any]]:
        """
        Uploads content from 'Story/Post/' to Instagram, Facebook, and WhatsApp.
        STRICT POLICY: NEVER delete or move content from the Post folder.
        """
        if dry_run:
            media = self.story_watcher.get_post_media()
            logger.info(f"🧪 [Dry-Run] Would upload {len(media)} item(s) from Story/Post/ (never deleted).")
            return [{"file": m.name, "status": "DRY_RUN"} for m in media]
        return self.story_watcher.upload_from_post_folder(force=force)

    def run_festival_campaign(
        self,
        target_festival: Optional[FestivalInfo] = None,
        dry_run: bool = False,
        lang: str = "hi",
        force_upload: bool = False,
    ) -> Dict[str, Any]:
        """
        Executes complete festival campaign:
        1. ALWAYS uploads any manual user-dropped content in Story/ and Story/Post/
           even if daily generated post limit has been reached.
        2. Checks daily generated post limit before creating new AI content.
        3. Identifies festival (plus logs 2-3 day upcoming lead-time festivals).
        4. Generates safe-zone poster, mastered video, hook-first caption, Story Poll spec,
           and Meta Dec 2, 2026 AI disclosure metadata.
        5. Deploys to Instagram, Facebook, and WhatsApp without double-posting to IG.
        """
        today = datetime.date.today()
        today_str = today.strftime("%Y-%m-%d")

        # 1. ALWAYS process manual user-dropped Story/ and Story/Post/ media FIRST
        # (do NOT gate manual drops behind can_post_generated_today())
        story_uploads = self.process_story_folder(dry_run=dry_run)
        post_folder_uploads = self.process_post_folder(dry_run=dry_run, force=force_upload)

        # Check strict daily limit for AI-generated content
        if not force_upload and not limiter.can_post_generated_today():
            logger.info(f"⏸️ [Festival Agent] Daily generated content already posted today ({today_str}). Skipping duplicate creation.")
            return {
                "status": "COMPLETED" if (story_uploads or post_folder_uploads) else "SKIPPED",
                "reason": "Daily generated post limit reached",
                "date": today_str,
                "story_folder_uploads": story_uploads,
                "post_folder_uploads": post_folder_uploads,
            }

        # 0. Refresh social analytics silently (respects 4h cache) so generation adapts dynamically
        try:
            from growth.social_analytics import SocialGrowthEngine
            SocialGrowthEngine().evolve_social_strategy(force=False)
        except Exception as sg_err:
            logger.debug(f"Social analytics pre-check notice: {sg_err}")

        # Log lead-time upcoming festivals (2-3 day IG Reel/Carousel advance window)
        try:
            upcoming_lead = self.detector.is_upcoming_festival(days_ahead=3, start_date=today)
            for item in upcoming_lead:
                logger.info(f"📅 [Lead-Time Alert] {item['lead_time_note']} ({item['date_str']})")
        except Exception as lt_err:
            logger.debug(f"Lead-time festival check notice: {lt_err}")

        # 2. Identify Festival
        festival = target_festival or self.detector.get_festival_for_date(today)
        if not festival or not festival.is_festival:
            logger.info(f"📅 [Festival Agent] No festival detected for today ({today_str}). Background check complete.")
            return {
                "status": "COMPLETED" if (story_uploads or post_folder_uploads) else "SKIPPED",
                "reason": "No festival today",
                "date": today_str,
                "story_folder_uploads": story_uploads,
                "post_folder_uploads": post_folder_uploads,
            }

        logger.info("=" * 65)
        logger.info(f"🎉 [FESTIVAL DETECTED] {festival.festival_name} on {festival.date_str} (mode={self.brand_mode})")
        logger.info("=" * 65)

        # 3. Check if already posted today
        if not force_upload and self.detector.is_campaign_posted(today_str, festival.festival_name):
            logger.info(f"⏩ [Festival Agent] Campaign for '{festival.festival_name}' was already published today. Skipping duplicate.")
            return {
                "status": "ALREADY_POSTED",
                "festival": festival.festival_name,
                "date": today_str,
                "story_folder_uploads": story_uploads,
                "post_folder_uploads": post_folder_uploads,
            }

        # Check if an interrupted campaign checkpoint exists for today
        checkpoint_file = config.OUTPUT_DIR / "festival_checkpoint.json"
        poster_path = None
        video_path = None
        caption = None

        if checkpoint_file.exists():
            try:
                import json
                cp = json.loads(checkpoint_file.read_text(encoding="utf-8"))
                if cp.get("date") == today_str and cp.get("festival") == festival.festival_name:
                    p_candidate = Path(cp.get("poster_path", ""))
                    v_candidate = Path(cp.get("video_path", ""))
                    if p_candidate.exists() and v_candidate.exists():
                        logger.info(f"⚡ Checkpoint found: Reusing existing festive poster and video for {festival.festival_name}!")
                        poster_path = p_candidate
                        video_path = v_candidate
                        caption = cp.get("caption")
            except Exception:
                pass

        # Build interactive Story Poll suggestion & Meta Dec 2, 2026 AI disclosure metadata
        story_poll = build_story_poll_prompt(festival, lang=lang, brand_mode=self.brand_mode)
        ai_disclosure = {
            "ai_disclosure_required": True,
            "is_photorealistic_ai": True,
            "has_realistic_ai_audio": False,
            "policy_note": "Meta Dec 2, 2026: apply 'AI info' disclosure label for photorealistic AI visuals.",
        }
        logger.info(
            f"📊 [Story Poll Suggestion] {story_poll['question']} | "
            f"Options: {' / '.join(story_poll['options'])}"
        )
        logger.info(f"ℹ️ [AI Disclosure] {ai_disclosure['policy_note']}")

        if not poster_path or not video_path:
            # 3. Generate Festive Poster (Image)
            logger.info(f"📸 Generating branded festive poster for {festival.festival_name}...")
            poster_path = self.creator.generate_poster(festival, lang=lang, brand_mode=self.brand_mode)

            # 4. Generate Festive Video (Reel/Story)
            logger.info(f"🎥 Generating branded festive video for {festival.festival_name}...")
            video_path = self.creator.generate_video(festival, poster_path, lang=lang, brand_mode=self.brand_mode)

            # 5. Generate Multi-Platform Caption
            caption = self.creator.generate_caption(festival, lang=lang, platform="instagram", brand_mode=self.brand_mode)

            # Checkpoint progress to disk for fault-tolerant recovery
            try:
                import json
                checkpoint_file.write_text(json.dumps({
                    "date": today_str,
                    "festival": festival.festival_name,
                    "poster_path": str(poster_path.resolve()),
                    "video_path": str(video_path.resolve()),
                    "caption": caption,
                    "story_poll": story_poll,
                    "ai_disclosure": ai_disclosure,
                }, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

        # Save caption files
        poster_caption_file = poster_path.with_suffix(".txt")
        video_caption_file = video_path.with_suffix(".txt")
        poster_caption_file.write_text(caption, encoding="utf-8")
        video_caption_file.write_text(caption, encoding="utf-8")

        upload_results: Dict[str, Any] = {}

        if not dry_run:
            # 7. Publish to Social Media (Instagram, Facebook, WhatsApp)
            logger.info("🚀 [Auto-Publish] Initiating multi-platform story publishing...")

            vid_ok = False
            post_ok = False

            # Upload video to Story / Status (force=True to allow both video & greeting card in festival package)
            try:
                if video_path and video_path.exists():
                    vid_ok = self.story_watcher.process_file(
                        video_path,
                        custom_caption=caption,
                        force=True,
                        brand_mode=self.brand_mode,
                    )
                    upload_results["video"] = "PUBLISHED" if vid_ok else "STORED_FOR_RETRY"

                    # Prevent DOUBLE Instagram posting:
                    # Only try post_instagram_reel_direct() if process_file() did NOT already succeed on IG!
                    watcher_res = getattr(self.story_watcher, "last_upload_results", {}) or {}
                    vid_plat_res = watcher_res.get(video_path.name, {})
                    ig_plat_status = str((vid_plat_res.get("instagram") or {}).get("status", "")).upper()
                    ig_already_published = (ig_plat_status == "PUBLISHED") or (bool(vid_ok) and not vid_plat_res)

                    if ig_already_published:
                        upload_results["instagram_reel"] = "SKIPPED_ALREADY_PUBLISHED"
                        logger.info(f"⏩ [Double-Post Guard] Skipping direct IG Reel upload for {video_path.name} (already published via process_file).")
                    else:
                        try:
                            reel_res = self.story_watcher.api_uploader.post_instagram_reel_direct(video_path, caption)
                            upload_results["instagram_reel"] = reel_res.get("status", "SKIPPED")
                            if reel_res.get("url"):
                                upload_results["instagram_reel_url"] = reel_res["url"]
                            if reel_res.get("status") == "PUBLISHED":
                                vid_ok = True
                        except Exception as reel_err:
                            logger.debug(f"Instagram Reel direct publish notice: {reel_err}")
                            upload_results["instagram_reel"] = "SKIPPED"

                    if not vid_ok and video_path.exists():
                        self.story_watcher.queue_manager.enqueue_failed(
                            media_path=video_path,
                            caption=caption,
                            target_platforms=["instagram", "facebook", "whatsapp"],
                            failed_platforms={"general": "Upload incomplete"},
                            metadata={
                                "source": "festival_video",
                                "festival": festival.festival_name,
                                "ai_disclosure": ai_disclosure,
                                "story_poll": story_poll,
                            },
                        )
            except Exception as e:
                logger.warning(f"Video upload notice: {e}")
                upload_results["video"] = f"STORED_FOR_RETRY: {e}"
                if video_path and video_path.exists():
                    self.story_watcher.queue_manager.enqueue_failed(
                        media_path=video_path,
                        caption=caption,
                        target_platforms=["instagram", "facebook", "whatsapp"],
                        failed_platforms={"general": str(e)},
                        metadata={"source": "festival_video", "festival": festival.festival_name},
                    )

            # Upload poster image to Story / Feed (force=True to allow both video & greeting card in festival package)
            try:
                if poster_path and poster_path.exists():
                    post_ok = self.story_watcher.process_file(
                        poster_path,
                        custom_caption=caption,
                        force=True,
                        brand_mode=self.brand_mode,
                    )
                    upload_results["poster"] = "PUBLISHED" if post_ok else "STORED_FOR_RETRY"
                    if not post_ok and poster_path.exists():
                        self.story_watcher.queue_manager.enqueue_failed(
                            media_path=poster_path,
                            caption=caption,
                            target_platforms=["instagram", "facebook", "whatsapp"],
                            failed_platforms={"general": "Upload incomplete"},
                            metadata={
                                "source": "festival_poster",
                                "festival": festival.festival_name,
                                "ai_disclosure": ai_disclosure,
                                "story_poll": story_poll,
                            },
                        )
            except Exception as e:
                logger.warning(f"Poster upload notice: {e}")
                upload_results["poster"] = f"STORED_FOR_RETRY: {e}"
                if poster_path and poster_path.exists():
                    self.story_watcher.queue_manager.enqueue_failed(
                        media_path=poster_path,
                        caption=caption,
                        target_platforms=["instagram", "facebook", "whatsapp"],
                        failed_platforms={"general": str(e)},
                        metadata={"source": "festival_poster", "festival": festival.festival_name},
                    )

            if vid_ok or post_ok:
                # 8. Mark Campaign as Posted in History only if at least one succeeded
                self.detector.mark_campaign_posted(
                    date_str=today_str,
                    festival_name=festival.festival_name,
                    media_paths=[str(poster_path), str(video_path)],
                )

                # Record in daily limiter
                try:
                    limiter.record_post(
                        source="festival_agent",
                        media_names=[poster_path.name, video_path.name],
                        platforms=["instagram", "facebook", "whatsapp"],
                        details={"festival": festival.festival_name, "brand_mode": self.brand_mode},
                    )
                except Exception as e:
                    logger.debug(f"Limiter record notice: {e}")

                # 9. Send Linux Desktop Notification
                try:
                    from growth.notifier import notifier
                    notifier.notify_social_success(
                        festival.festival_name,
                        ["whatsapp", "instagram", "facebook"]
                    )
                except Exception:
                    pass
            else:
                logger.warning(f"⚠️ Neither video nor poster could be published for {festival.festival_name}.")
                try:
                    from growth.notifier import notifier
                    notifier.notify_social_queued(
                        festival.festival_name,
                        ["whatsapp", "instagram", "facebook"],
                        "Saved to retry queue"
                    )
                    notifier.notify_agent_failure(
                        agent_name="Social Media Agent",
                        failure_step="Daily Story & Status Publishing",
                        error_message=f"Neither video nor poster could be published live to Instagram, Facebook, or WhatsApp for {festival.festival_name}.",
                        details={"festival": festival.festival_name, "poster": str(poster_path.name), "video": str(video_path.name)},
                    )
                except Exception:
                    pass

        else:
            logger.info("🧪 [Dry-Run] Media generated successfully. Skipping live upload step.")
            upload_results = {"mode": "dry_run", "status": "GENERATED"}

        logger.info("=" * 65)
        logger.info(f"✨ [CAMPAIGN COMPLETE] {festival.festival_name} processed (mode={self.brand_mode})!")
        logger.info("=" * 65)

        return {
            "status": "COMPLETED",
            "festival": festival.festival_name,
            "brand_mode": self.brand_mode,
            "poster": str(poster_path),
            "video": str(video_path),
            "uploads": upload_results,
            "caption": caption,
            "story_poll": story_poll,
            "ai_disclosure": ai_disclosure,
            "story_folder_uploads": story_uploads,
            "post_folder_uploads": post_folder_uploads,
        }

    def _get_daily_re_showcase_info(self, today: datetime.date) -> FestivalInfo:
        """Produces daily Royal Enfield showcase & maintenance theme enriched with social analytics."""
        day_name = today.strftime("%A")
        date_str = today.strftime("%Y-%m-%d")
        daily_themes = {
            "Monday": ("Mahadev Blessings & Machine Power", "Lord Shiva blessing the Royal Enfield machine, unshakeable strength on every ride"),
            "Tuesday": ("Hanuman Ji Strength & Safety Shield", "Bajrangbali blessing riders with courage, road discipline, and zero breakdown confidence"),
            "Wednesday": ("Genuine Spare Parts & Performance Care", "Chamunda Automobile genuine Royal Enfield spare parts, authentic filters, and factory precision"),
            "Thursday": ("Guru & Highway Touring Wisdom", "Long-haul highway cruising mastery, engine temperature care, and open-road discipline"),
            "Friday": ("Classic 350 & Bullet 350 Heritage Glory", "Timeless heavy flywheel thump, gold hand-painted pinstripes, and authentic Royal Enfield pride"),
            "Saturday": ("Weekend Expedition & Mountain Machine Care", "Himalayan 450 expedition spirit, suspension tuning, and high-altitude touring readiness"),
            "Sunday": ("Weekend Rider Brotherhood & Community Pride", "Riding brotherhood, group tour safety, and complete Sunday machine inspection"),
        }
        theme_title, theme_desc = daily_themes.get(day_name, ("Royal Enfield Daily Ride & Genuine Care", "Daily Royal Enfield maintenance and pure riding passion"))

        # Enrich non-festival angle dynamically from SocialGrowthEngine analytics
        try:
            from growth.social_analytics import SocialGrowthEngine

            mem = SocialGrowthEngine().load_social_memory()
            angles = mem.get("recommended_daily_angles") or []
            if isinstance(angles, list) and angles:
                angle = str(angles[today.toordinal() % len(angles)]).strip()
                if angle and "error" not in angle.lower():
                    theme_title = f"{theme_title} ({angle[:48]})"
                    theme_desc = f"{theme_desc}. Featured audience angle: {angle}"
        except Exception:
            pass

        return FestivalInfo(
            is_festival=True,
            festival_name=f"Chamunda Royal Enfield {day_name} Special",
            date_str=date_str,
            significance=theme_desc,
            motorcycle_theme=theme_title,
            greeting_headline=f"Royal Enfield {day_name} Special - Chamunda Automobile",
            blessing_message_hi="चामुंडा ऑटोमोबाइल कलोल - रॉयल एनफील्ड के साथ आपकी हर यात्रा सुरक्षित, सशक्त और गौरवमयी रहे।",
            blessing_message_gu="ચામુંડા ઓટોમોબાઇલ કલોલ - રોયલ એન્ફિલ્ડ સાથે તમારી દરેક સવારી મંગલમય, સુરક્ષિત અને અડીખમ રહે.",
            blessing_message_en="Ride pure, ride proud with Chamunda Automobile Parts & Services (Royal Enfield Only). Safe journeys always!",
            share_cta="Save this check before your next ride and share it with a Royal Enfield friend.",
        )

    def _get_daily_growth_theme_info(self, today: datetime.date) -> FestivalInfo:
        """Produces daily Growth Mindset / Stoicism / Science & Discipline theme for growth brand mode."""
        day_name = today.strftime("%A")
        date_str = today.strftime("%Y-%m-%d")
        growth_themes = {
            "Monday": ("Dopamine Reset & Deep Focus", "Protect the first 60 minutes of your week from passive scrolling.", "Your week is won in the first silent hour of Monday."),
            "Tuesday": ("Stoic Calm Under Pressure", "Respond deliberately instead of reacting impulsively.", "Between stimulus and reaction lies your quiet power."),
            "Wednesday": ("Fitness & Circadian Science", "Morning sunlight, hydration, and steady movement compound energy.", "Energy is built through rhythm, not caffeine spikes."),
            "Thursday": ("Nature Metaphor: The Deep Oak", "Strong roots survive storms that break shallow ambition.", "Build hidden consistency long before applause arrives."),
            "Friday": ("Discipline Beats Motivation", "Systems carry you on days motivation disappears.", "A small promise kept today beats a big plan delayed."),
            "Saturday": ("Rest, Recovery & Mental Clarity", "Recovery is part of performance, not weakness.", "Slow mornings sharpen judgment for the week ahead."),
            "Sunday": ("Weekly Reset & Intentionality", "Audit one habit to drop and one habit to protect next week.", "Five quiet minutes of planning saves five scattered days."),
        }
        title, desc, hook = growth_themes.get(day_name, ("Daily Discipline Reset", "One calm habit practiced daily transforms everything.", "Small daily reps compound faster than bursts of willpower."))

        try:
            from growth.social_analytics import SocialGrowthEngine

            mem = SocialGrowthEngine().load_social_memory()
            angles = mem.get("recommended_daily_angles") or []
            if isinstance(angles, list) and angles:
                angle = str(angles[today.toordinal() % len(angles)]).strip()
                if angle and "error" not in angle.lower():
                    desc = f"{desc} Featured angle: {angle}"
        except Exception:
            pass

        return FestivalInfo(
            is_festival=True,
            festival_name=f"{day_name} Mindset Reset",
            date_str=date_str,
            significance=desc,
            motorcycle_theme=title,
            greeting_headline=title,
            blessing_message_hi="आज की एक शांत और पक्की आदत आने वाले कल की नींव है। अनुशासन बनाए रखें।",
            blessing_message_gu="આજની એક શાંત અને મક્કમ આદત આવતીકાલનો મજબૂત પાયો છે. શિસ્ત જાળવો.",
            blessing_message_en=desc,
            hook_angle=hook,
            mindset_tie_in=desc,
            share_cta="Save this reminder for tomorrow morning and share it with someone building quiet discipline.",
            poll_question="Morning reset done today?",
        )

    def _get_daily_theme_info(self, today: datetime.date) -> FestivalInfo:
        """Selects daily theme info according to configured brand_mode."""
        if self.brand_mode == "growth":
            return self._get_daily_growth_theme_info(today)
        return self._get_daily_re_showcase_info(today)

    def run_daily_social_cycle(self, force: bool = False) -> Dict[str, Any]:
        """
        Executes the single daily social publishing cycle:
        1. Checks strict daily rate limiter and sharp 11:30 PM window.
        2. On festival days: generates and posts festival poster, video, poll & AI disclosure.
        3. On non-festival days: generates daily showcase/mindset theme campaign.
        4. Uploads waiting Story/ and Story/Post/ media (never deletes Post folder content).
        5. Retries any stored pending queue items if available.
        """
        today = datetime.date.today()
        today_str = today.strftime("%Y-%m-%d")

        if not force:
            if not is_social_upload_window():
                logger.info(
                    f"⏳ [Daily Social Agent] Social story uploads are strictly scheduled for sharp 11:30 PM (23:30). "
                    f"Standing by for {today_str}."
                )
                return {"status": "SCHEDULED", "reason": "Awaiting sharp 11:30 PM upload window", "date": today_str}
            if not limiter.can_post_generated_today():
                logger.info(f"⏸️ [Daily Social Agent] Daily generated content already published today ({today_str}). Skipping duplicate creation.")
                return {"status": "SKIPPED", "reason": "Daily generated limit reached", "date": today_str}

        logger.info("=" * 65)
        logger.info(f"📱 [Daily Social Agent] Running Daily Social Publishing Workflow for {today_str} (mode={self.brand_mode})...")
        logger.info("=" * 65)

        # 1. Festival Check (Highest priority on festival days)
        festival = self.detector.get_festival_for_date(today)
        if festival and festival.is_festival:
            if force or not self.detector.is_campaign_posted(today_str, festival.festival_name):
                logger.info(f"🌟 [Daily Social Agent] Today is {festival.festival_name}! Launching festival campaign...")
                return self.run_festival_campaign(target_festival=festival, dry_run=False, force_upload=force)
            else:
                logger.info(f"⏩ [Daily Social Agent] Festival campaign for '{festival.festival_name}' already posted today.")
        else:
            daily_theme = self._get_daily_theme_info(today)
            if force or not self.detector.is_campaign_posted(today_str, daily_theme.festival_name):
                logger.info(f"🌟 [Daily Social Agent] Launching daily campaign ({daily_theme.festival_name})...")
                return self.run_festival_campaign(target_festival=daily_theme, dry_run=False, force_upload=force)
            else:
                logger.info(f"⏩ [Daily Social Agent] Daily campaign for '{daily_theme.festival_name}' already posted today.")

        # 2. Check Custom Drops in Story/ folder
        if self.story_watcher.get_pending_media():
            logger.info("📂 [Daily Social Agent] Processing custom media dropped in Story/...")
            res = self.process_story_folder(dry_run=False)
            if res:
                return {"status": "COMPLETED", "source": "story_folder", "results": res}

        # 3. Check Business Post in Story/Post/ folder
        if self.story_watcher.get_post_media():
            logger.info("📂 [Daily Social Agent] Publishing post media from Story/Post/...")
            res = self.process_post_folder(dry_run=False, force=force)
            if res:
                return {"status": "COMPLETED", "source": "post_folder", "results": res}

        # 4. Sweep and publish all leftover stories across Instagram, Facebook, and WhatsApp
        try:
            from syndication.social_queue import SocialQueueManager
            qm = SocialQueueManager()
            leftover_res = qm.sweep_and_publish_all_leftover_stories(max_items=10)
            if leftover_res.get("published_count", 0) > 0:
                logger.info(f"✨ [Daily Social Agent] Leftover sweep published {leftover_res['published_count']} story items.")
                return {"status": "COMPLETED", "source": "leftover_sweep", "results": leftover_res}
        except Exception as e:
            logger.debug(f"Leftover sweep notice: {e}")

        logger.info("✨ [Daily Social Agent] Social workflow check complete.")
        return {"status": "IDLE", "reason": "No pending actions", "date": today_str}

    def check_and_run_background(self, force: bool = False) -> None:
        """
        Non-blocking invocation for scheduler / background pulse.
        Executes daily social publishing in a daemon thread.
        Strictly respects 1-post-per-day rate limiting.
        """
        if not force and not limiter.can_post_today():
            logger.debug("⏸️ [Festival Background Agent] Daily social post limit reached (1/1). Skipping background pulse.")
            return

        def _task():
            try:
                self.run_daily_social_cycle(force=force)
            except Exception as e:
                logger.error(f"Error in background social execution: {e}", exc_info=True)

        thread = threading.Thread(target=_task, daemon=True, name="DailySocialBackgroundAgent")
        thread.start()


# Global helper
_festival_agent = FestivalSocialAgent()


def trigger_festival_check(force: bool = False) -> None:
    _festival_agent.check_and_run_background(force=force)


def run_daily_social_agent(force: bool = False) -> Dict[str, Any]:
    return _festival_agent.run_daily_social_cycle(force=force)

