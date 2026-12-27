import html
import json
import logging
import mimetypes
import os
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Any, Callable
import requests

import config
from syndication.browser_uploader import BrowserUploader
from syndication.social_auth import SocialAuth
from syndication.daily_limiter import limiter
from syndication.platform_adapter import adapt_caption

logger = logging.getLogger(__name__)

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}
_MIME_FALLBACKS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".m4v": "video/x-m4v",
    ".webm": "video/webm",
}
_SUCCESS_STATUSES = {"PUBLISHED", "SENT_TO_WHATSAPP", "UPLOADED", "SUCCESS", "POSTED"}


def _guess_mime_type(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    if ext in _MIME_FALLBACKS:
        return _MIME_FALLBACKS[ext]
    guessed, _ = mimetypes.guess_type(str(file_path))
    return guessed or "application/octet-stream"


def _normalize_hashtags_arg(raw_tags: Any) -> Optional[List[str]]:
    if raw_tags is None:
        return None
    if isinstance(raw_tags, list):
        return [str(t) for t in raw_tags if t]
    if isinstance(raw_tags, str):
        return [p for p in raw_tags.split() if p.strip()]
    return None


def _extract_ai_flags(lang_pkg: Dict[str, Any], package_data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "is_photorealistic_ai": bool(
            lang_pkg.get("is_photorealistic_ai", package_data.get("is_photorealistic_ai", False))
        ),
        "has_realistic_ai_audio": bool(
            lang_pkg.get("has_realistic_ai_audio", package_data.get("has_realistic_ai_audio", False))
        ),
        "include_ai_disclosure": bool(
            lang_pkg.get("include_ai_disclosure", package_data.get("include_ai_disclosure", False))
        ),
        "is_festival": bool(lang_pkg.get("is_festival", package_data.get("is_festival", False))),
        "keep_contact": lang_pkg.get("keep_contact") or package_data.get("keep_contact"),
        "brand_mode": lang_pkg.get("brand_mode") or package_data.get("brand_mode"),
    }


def _did_platform_succeed(platform_results: Dict[str, Any]) -> bool:
    for res in (platform_results or {}).values():
        if isinstance(res, dict) and str(res.get("status", "")).upper() in _SUCCESS_STATUSES:
            return True
    return False


class StoryPublisher:
    """
    Step-by-Step Multi-Platform Publisher for:
    1. Instagram (Stories & Reels)
    2. Facebook (Stories & Reels)
    3. WhatsApp (Status / Stories)

    Uses platform_adapter.adapt_caption() so YouTube artifacts (#Shorts, raw URLs,
    excessive hashtags, engagement bait) never leak across platforms.
    Remembers credentials and sessions permanently - asks only ONCE.
    """

    def __init__(self):
        self.stories_dir = config.OUTPUT_DIR / "stories"
        self.ig_dir = self.stories_dir / "instagram"
        self.fb_dir = self.stories_dir / "facebook"
        self.wa_dir = self.stories_dir / "whatsapp"

        for d in [self.stories_dir, self.ig_dir, self.fb_dir, self.wa_dir]:
            d.mkdir(parents=True, exist_ok=True)

        self.auth = SocialAuth()
        self.browser_uploader = BrowserUploader()
        self.graph_api_version = getattr(config, "META_GRAPH_API_VERSION", "v21.0")

        # Load remembered credentials from SocialAuth / env
        creds = self.auth.get_meta_credentials()
        self.meta_access_token = creds["meta_access_token"]
        self.ig_account_id = creds["ig_account_id"]
        self.fb_page_id = creds["fb_page_id"]
        self.wa_token = creds["wa_token"]
        self.wa_phone_id = creds["wa_phone_id"]
        self.wa_target_phone = creds["wa_target_phone"]

    def _adapt_for_platform(
        self,
        platform: str,
        lang_code: str,
        lang_pkg: Dict[str, Any],
        package_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Builds platform-adapted caption, hashtag list, first_comment, and AI disclosure meta."""
        raw_title = str(lang_pkg.get("title", "Daily Growth"))
        raw_desc = str(lang_pkg.get("description", ""))
        raw_tags = _normalize_hashtags_arg(lang_pkg.get("hashtags"))
        flags = _extract_ai_flags(lang_pkg, package_data)

        return adapt_caption(
            raw_text=raw_desc,
            platform=platform,
            lang=lang_code,
            title=raw_title,
            hashtags=raw_tags,
            is_festival=flags["is_festival"],
            include_ai_disclosure=flags["include_ai_disclosure"],
            is_photorealistic_ai=flags["is_photorealistic_ai"],
            has_realistic_ai_audio=flags["has_realistic_ai_audio"],
            keep_contact=flags["keep_contact"],
            brand_mode=flags["brand_mode"],
        )

    def _save_meta_json(self, target_path: Path, adapted: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> None:
        payload = {
            "caption": adapted.get("caption", ""),
            "hashtags": adapted.get("hashtags", []),
            "first_comment": adapted.get("first_comment", ""),
            "ai_disclosure_required": bool(adapted.get("ai_disclosure_required", False)),
            "ai_disclosure_note": adapted.get("ai_disclosure_note", ""),
            "warnings": adapted.get("warnings", []),
            "removed_artifacts": adapted.get("removed_artifacts", []),
            "hook_chars": adapted.get("hook_chars", 0),
        }
        if extra:
            payload.update(extra)
        try:
            target_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.debug(f"Could not write publish metadata {target_path.name}: {e}")

    def _attach_adapted_meta(self, result: Dict[str, Any], adapted: Dict[str, Any]) -> Dict[str, Any]:
        result.setdefault("caption", adapted.get("caption", ""))
        result.setdefault("hashtags", adapted.get("hashtags", []))
        result.setdefault("first_comment", adapted.get("first_comment", ""))
        result.setdefault("ai_disclosure_required", bool(adapted.get("ai_disclosure_required", False)))
        result.setdefault("ai_disclosure_note", adapted.get("ai_disclosure_note", ""))
        result.setdefault("warnings", adapted.get("warnings", []))
        result.setdefault("removed_artifacts", adapted.get("removed_artifacts", []))
        result.setdefault("hook_chars", adapted.get("hook_chars", 0))
        return result

    # --------------------------------------------------------------------------
    # 1. INSTAGRAM SEQUENTIAL UPLOADER
    # --------------------------------------------------------------------------
    def upload_instagram_sequential(
        self,
        videos: Dict[str, Path],
        package_data: Dict[str, Any],
        dry_run: bool = False,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Uploads videos sequentially to Instagram (English -> Hindi -> Gujarati).
        """
        results = {}
        lang_order = [("en", "English", "🇺🇸"), ("hi", "Hindi", "🇮🇳"), ("gu", "Gujarati", "🇮🇳")]

        logger.info("📸 [Step 5.2] Sequential Instagram Upload (English -> Hindi -> Gujarati)...")

        for idx, (lang_code, lang_name, flag) in enumerate(lang_order, 1):
            vid_path = videos.get(lang_code)
            if not vid_path or not vid_path.exists():
                continue

            lang_pkg = package_data.get(lang_code, {})
            is_image = vid_path.suffix.lower() in _IMAGE_EXTS
            target_platform = "instagram_stories" if is_image else "instagram_reels"
            adapted = self._adapt_for_platform(target_platform, lang_code, lang_pkg, package_data)
            caption = adapted["caption"]
            hook_preview = caption.split("\n", 1)[0]

            # Save local Instagram package + adaptation metadata
            ig_file = self.ig_dir / f"instagram_{lang_code}_{vid_path.name}"
            shutil.copyfile(vid_path, ig_file)
            (self.ig_dir / f"instagram_{lang_code}_caption.txt").write_text(caption, encoding="utf-8")
            self._save_meta_json(self.ig_dir / f"instagram_{lang_code}_meta.json", adapted, {"platform": target_platform})

            if progress_callback:
                progress_callback(f"[{idx}/3] Uploading {flag} {lang_name} to Instagram...")

            logger.info(f"📸 [{idx}/3] Uploading {flag} {lang_name} to Instagram: '{hook_preview}'...")

            if dry_run:
                res: Dict[str, Any] = {"status": "DRY_RUN", "file": str(ig_file.resolve())}
            elif self.meta_access_token and self.ig_account_id:
                res = self._post_to_instagram_graph_api(
                    ig_file,
                    caption,
                    image_url=lang_pkg.get("image_url") or package_data.get("image_url"),
                )
                logger.info(f"🎉 [INSTAGRAM {lang_name.upper()}] Status: {res.get('status')}")
                if idx < len(lang_order):
                    time.sleep(4)
            else:
                logger.info(f"🌐 [Instagram] Attempting automated browser upload for {flag} {lang_name}...")
                res = self.browser_uploader.post_instagram_reel(ig_file, caption)
                logger.info(f"🎉 [INSTAGRAM {lang_name.upper()}] Browser Status: {res.get('status')}")

            results[lang_code] = self._attach_adapted_meta(res, adapted)

        return results

    def _poll_ig_container_status(
        self,
        container_id: str,
        *,
        max_attempts: int = 10,
        poll_interval: float = 2.0,
        timeout_sec: float = 30.0,
    ) -> Dict[str, Any]:
        """Bounded polling for Instagram Graph API container processing completion."""
        status_url = f"https://graph.facebook.com/{self.graph_api_version}/{container_id}"
        deadline = time.monotonic() + timeout_sec
        last_status = "UNKNOWN"

        for attempt in range(1, max_attempts + 1):
            try:
                resp = requests.get(
                    status_url,
                    params={"fields": "status_code,status", "access_token": self.meta_access_token},
                    timeout=15,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    last_status = str(data.get("status_code", "UNKNOWN")).upper()
                    if last_status == "FINISHED":
                        return {"ready": True, "status_code": last_status, "attempts": attempt}
                    if last_status in ("ERROR", "EXPIRED"):
                        return {
                            "ready": False,
                            "status_code": last_status,
                            "attempts": attempt,
                            "error": data.get("status") or f"Container {last_status}",
                        }
                else:
                    last_status = f"HTTP_{resp.status_code}"
            except Exception as e:
                logger.debug(f"IG container poll attempt {attempt} notice: {e}")

            if attempt < max_attempts and time.monotonic() < deadline:
                sleep_for = min(poll_interval, max(0.0, deadline - time.monotonic()))
                if sleep_for > 0:
                    time.sleep(sleep_for)
            else:
                break

        return {"ready": False, "status_code": last_status, "attempts": max_attempts, "timed_out": True}

    def _post_to_instagram_graph_api(
        self,
        video_path: Path,
        caption: str,
        *,
        image_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Publishes photo (IMAGE) or video (REELS) to Instagram via Meta Graph API v21.0."""
        try:
            is_image = video_path.suffix.lower() in _IMAGE_EXTS
            init_url = f"https://graph.facebook.com/{self.graph_api_version}/{self.ig_account_id}/media"

            if is_image:
                if not image_url:
                    logger.warning(
                        f"Instagram Graph API IMAGE upload for {video_path.name} requires a public image_url."
                    )
                    return {
                        "status": "SAVED_LOCALLY",
                        "media_type": "IMAGE",
                        "reason": "IG Graph API requires a public image_url for IMAGE uploads",
                    }
                params = {
                    "media_type": "IMAGE",
                    "image_url": image_url,
                    "caption": caption,
                    "access_token": self.meta_access_token,
                }
                init_res = requests.post(init_url, params=params, timeout=15)
                if init_res.status_code != 200:
                    return {"status": "FAILED", "media_type": "IMAGE", "error": init_res.text}
                container_id = init_res.json().get("id")
                if not container_id:
                    return {"status": "FAILED", "media_type": "IMAGE", "error": "Missing container id"}
            else:
                params = {
                    "media_type": "REELS",
                    "caption": caption,
                    "access_token": self.meta_access_token,
                    "upload_type": "resumable",
                }
                init_res = requests.post(init_url, params=params, timeout=15)
                if init_res.status_code != 200:
                    return {"status": "FAILED", "media_type": "REELS", "error": init_res.text}

                init_json = init_res.json()
                container_id = init_json.get("id")
                upload_url = init_json.get("uri")
                if not container_id:
                    return {"status": "FAILED", "media_type": "REELS", "error": "Missing container id"}

                if upload_url:
                    with open(video_path, "rb") as f:
                        headers = {
                            "Authorization": f"OAuth {self.meta_access_token}",
                            "offset": "0",
                            "file_size": str(video_path.stat().st_size),
                        }
                        up_res = requests.post(upload_url, data=f, headers=headers, timeout=60)
                        if up_res.status_code not in (200, 201):
                            return {
                                "status": "FAILED",
                                "media_type": "REELS",
                                "container_id": container_id,
                                "error": f"Binary upload failed ({up_res.status_code}): {up_res.text}",
                            }

            # Bounded status polling before media_publish
            poll = self._poll_ig_container_status(container_id)
            if not poll.get("ready"):
                if poll.get("status_code") in ("ERROR", "EXPIRED"):
                    return {
                        "status": "FAILED",
                        "media_type": "IMAGE" if is_image else "REELS",
                        "container_id": container_id,
                        "status_code": poll.get("status_code"),
                        "error": poll.get("error", "Container processing failed"),
                    }
                return {
                    "status": "CONTAINER_CREATED",
                    "media_type": "IMAGE" if is_image else "REELS",
                    "container_id": container_id,
                    "status_code": poll.get("status_code"),
                    "details": "Container did not reach FINISHED before polling timeout",
                }

            pub_url = f"https://graph.facebook.com/{self.graph_api_version}/{self.ig_account_id}/media_publish"
            pub_res = requests.post(
                pub_url,
                params={"creation_id": container_id, "access_token": self.meta_access_token},
                timeout=15,
            )

            if pub_res.status_code == 200:
                media_id = pub_res.json().get("id")
                return {
                    "status": "PUBLISHED",
                    "media_type": "IMAGE" if is_image else "REELS",
                    "media_id": media_id,
                    "url": f"https://instagram.com/p/{media_id}",
                }
            return {
                "status": "CONTAINER_CREATED",
                "media_type": "IMAGE" if is_image else "REELS",
                "container_id": container_id,
                "details": pub_res.text,
            }

        except Exception as e:
            logger.warning(f"Instagram Graph API upload notice: {e}")
            return {"status": "SAVED_LOCALLY", "reason": str(e)}

    # --------------------------------------------------------------------------
    # 2. FACEBOOK SEQUENTIAL UPLOADER
    # --------------------------------------------------------------------------
    def upload_facebook_sequential(
        self,
        videos: Dict[str, Path],
        package_data: Dict[str, Any],
        dry_run: bool = False,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Uploads videos sequentially to Facebook Page / Stories (English -> Hindi -> Gujarati).
        """
        results = {}
        lang_order = [("en", "English", "🇺🇸"), ("hi", "Hindi", "🇮🇳"), ("gu", "Gujarati", "🇮🇳")]

        logger.info("📘 [Step 5.3] Sequential Facebook Upload (English -> Hindi -> Gujarati)...")

        for idx, (lang_code, lang_name, flag) in enumerate(lang_order, 1):
            vid_path = videos.get(lang_code)
            if not vid_path or not vid_path.exists():
                continue

            lang_pkg = package_data.get(lang_code, {})
            is_image = vid_path.suffix.lower() in _IMAGE_EXTS
            target_platform = "facebook_feed" if is_image else "facebook_reels"
            adapted = self._adapt_for_platform(target_platform, lang_code, lang_pkg, package_data)
            caption = adapted["caption"]
            hook_title = caption.split("\n", 1)[0][:125]

            # Save local Facebook package + adaptation metadata
            fb_file = self.fb_dir / f"facebook_{lang_code}_{vid_path.name}"
            shutil.copyfile(vid_path, fb_file)
            (self.fb_dir / f"facebook_{lang_code}_caption.txt").write_text(caption, encoding="utf-8")
            self._save_meta_json(self.fb_dir / f"facebook_{lang_code}_meta.json", adapted, {"platform": target_platform})

            if progress_callback:
                progress_callback(f"[{idx}/3] Uploading {flag} {lang_name} to Facebook...")

            logger.info(f"📘 [{idx}/3] Uploading {flag} {lang_name} to Facebook: '{hook_title}'...")

            if dry_run:
                res: Dict[str, Any] = {"status": "DRY_RUN", "file": str(fb_file.resolve())}
            elif self.meta_access_token and self.fb_page_id:
                res = self._post_to_facebook_graph_api(fb_file, hook_title, caption)
                logger.info(f"🎉 [FACEBOOK {lang_name.upper()}] Status: {res.get('status')}")
                if idx < len(lang_order):
                    time.sleep(4)
            else:
                logger.info(f"🌐 [Facebook] Attempting automated browser story upload for {flag} {lang_name}...")
                res = self.browser_uploader.post_facebook_story(fb_file, caption)
                logger.info(f"🎉 [FACEBOOK {lang_name.upper()}] Browser Status: {res.get('status')}")

            results[lang_code] = self._attach_adapted_meta(res, adapted)

        return results

    def _post_to_facebook_graph_api(self, video_path: Path, title: str, description: str) -> Dict[str, Any]:
        """Directly uploads video/photo to Facebook Page using Graph API v21.0."""
        try:
            is_image = video_path.suffix.lower() in _IMAGE_EXTS
            edge = "photos" if is_image else "videos"
            url = f"https://graph.facebook.com/{self.graph_api_version}/{self.fb_page_id}/{edge}"
            with open(video_path, "rb") as f:
                files = {"source": f}
                if is_image:
                    data = {"caption": description, "access_token": self.meta_access_token}
                else:
                    data = {
                        "title": title,
                        "description": description,
                        "access_token": self.meta_access_token,
                    }
                res = requests.post(url, data=data, files=files, timeout=60)
                if res.status_code == 200:
                    vid_id = res.json().get("id")
                    return {"status": "PUBLISHED", "video_id": vid_id, "url": f"https://facebook.com/{vid_id}"}
                return {"status": "FAILED", "error": res.text}
        except Exception as e:
            logger.warning(f"Facebook Graph API upload notice: {e}")
            return {"status": "SAVED_LOCALLY", "reason": str(e)}

    # --------------------------------------------------------------------------
    # 3. WHATSAPP STORY / STATUS SEQUENTIAL UPLOADER
    # --------------------------------------------------------------------------
    def _probe_video_duration(self, media_path: Path) -> Optional[float]:
        """Returns duration in seconds via ffprobe, or None if unavailable."""
        ffprobe_bin = shutil.which("ffprobe")
        if not ffprobe_bin:
            return None
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(media_path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return float(proc.stdout.strip())
        except Exception as e:
            logger.debug(f"ffprobe duration check skipped for {media_path.name}: {e}")
        return None

    def _prepare_wa_status_media(
        self,
        source_path: Path,
        dest_path: Path,
        *,
        max_duration_sec: int = 30,
        max_mb: float = 15.0,
    ) -> Dict[str, Any]:
        """
        Ensures WhatsApp Status video fits India mobile habit (<=30s, <=15MB).
        Gracefully no-ops (keeps plain copy) if ffmpeg/ffprobe are absent.
        """
        shutil.copyfile(source_path, dest_path)
        size_mb = dest_path.stat().st_size / (1024 * 1024)
        meta: Dict[str, Any] = {
            "trimmed": False,
            "duration_sec": None,
            "size_mb": round(size_mb, 2),
            "warnings": [],
        }

        if source_path.suffix.lower() not in _VIDEO_EXTS:
            return meta

        duration = self._probe_video_duration(source_path)
        meta["duration_sec"] = round(duration, 2) if duration is not None else None

        needs_trim = duration is not None and duration > max_duration_sec
        needs_compress = size_mb > max_mb
        if not needs_trim and not needs_compress:
            return meta

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            if needs_trim:
                meta["warnings"].append(f"wa_duration_exceeds_{max_duration_sec}s_ffmpeg_unavailable")
            if needs_compress:
                meta["warnings"].append(f"wa_size_exceeds_{int(max_mb)}mb_ffmpeg_unavailable")
            return meta

        tmp_out = dest_path.with_suffix(".wa_tmp.mp4")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(source_path),
            "-t",
            str(max_duration_sec),
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "26" if needs_compress else "23",
            "-vf",
            "scale='min(720,iw)':-2" if needs_compress else "scale='min(1080,iw)':-2",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-movflags",
            "+faststart",
            str(tmp_out),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 0:
                tmp_out.replace(dest_path)
                meta["trimmed"] = True
                meta["size_mb"] = round(dest_path.stat().st_size / (1024 * 1024), 2)
                new_dur = self._probe_video_duration(dest_path)
                if new_dur is not None:
                    meta["duration_sec"] = round(new_dur, 2)
            else:
                logger.warning(f"WA FFmpeg trim failed (exit {proc.returncode}); keeping original copy.")
                meta["warnings"].append("wa_ffmpeg_trim_failed")
                if tmp_out.exists():
                    tmp_out.unlink()
        except Exception as e:
            logger.warning(f"WA FFmpeg trim error ({e}); keeping original copy.")
            meta["warnings"].append("wa_ffmpeg_trim_error")
            if tmp_out.exists():
                tmp_out.unlink()

        return meta

    def _upload_whatsapp_media_cloud(self, media_path: Path, caption: str) -> Dict[str, Any]:
        """
        Attempts real WhatsApp Cloud API media upload + media message dispatch.
        Never sends a local filesystem path as a text message pretending media was sent.
        """
        mime_type = _guess_mime_type(media_path)
        is_image = mime_type.startswith("image/")
        msg_type = "image" if is_image else "video"
        media_url = f"https://graph.facebook.com/{self.graph_api_version}/{self.wa_phone_id}/media"
        msg_url = f"https://graph.facebook.com/{self.graph_api_version}/{self.wa_phone_id}/messages"
        auth_headers = {"Authorization": f"Bearer {self.wa_token}"}

        try:
            with open(media_path, "rb") as f:
                up_res = requests.post(
                    media_url,
                    headers=auth_headers,
                    data={"messaging_product": "whatsapp", "type": mime_type},
                    files={"file": (media_path.name, f, mime_type)},
                    timeout=60,
                )
            if up_res.status_code != 200:
                return {
                    "status": "UPLOAD_FAILED",
                    "error": f"Media upload failed ({up_res.status_code}): {up_res.text}",
                }

            media_id = up_res.json().get("id")
            if not media_id:
                return {"status": "UPLOAD_FAILED", "error": "WhatsApp media upload returned no media id"}

            payload = {
                "messaging_product": "whatsapp",
                "to": self.wa_target_phone,
                "type": msg_type,
                msg_type: {"id": media_id, "caption": caption},
            }
            w_res = requests.post(
                msg_url,
                headers={**auth_headers, "Content-Type": "application/json"},
                json=payload,
                timeout=20,
            )
            if w_res.status_code == 200:
                return {
                    "status": "SENT_TO_WHATSAPP",
                    "media_id": media_id,
                    "media_type": msg_type,
                    "mime_type": mime_type,
                }
            return {
                "status": "SEND_FAILED",
                "media_id": media_id,
                "error": f"Message dispatch failed ({w_res.status_code}): {w_res.text}",
            }
        except Exception as e:
            logger.warning(f"WhatsApp Cloud media upload notice: {e}")
            return {"status": "UPLOAD_FAILED", "reason": str(e)}

    def upload_whatsapp_sequential(
        self,
        videos: Dict[str, Path],
        package_data: Dict[str, Any],
        dry_run: bool = False,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Uploads and prepares videos for WhatsApp Status / Stories (English -> Hindi -> Gujarati).
        Applies WA Status 30s / <=15MB trim helper when ffmpeg is available, generates 1-Click
        Status share launchers, and uploads real media via WhatsApp Cloud API if configured.
        """
        results = {}
        lang_order = [("en", "English", "🇺🇸"), ("hi", "Hindi", "🇮🇳"), ("gu", "Gujarati", "🇮🇳")]

        logger.info("💬 [Step 5.4] Sequential WhatsApp Status Preparation & Dispatch...")

        for idx, (lang_code, lang_name, flag) in enumerate(lang_order, 1):
            vid_path = videos.get(lang_code)
            if not vid_path or not vid_path.exists():
                continue

            lang_pkg = package_data.get(lang_code, {})
            adapted = self._adapt_for_platform("whatsapp_status", lang_code, lang_pkg, package_data)
            caption = adapted["caption"]
            display_title = html.escape(caption.split("\n", 1)[0] or "Daily Growth")

            # Prepare local WhatsApp Status media (trim/compress to <=30s / <=15MB if ffmpeg available)
            wa_file = self.wa_dir / f"whatsapp_status_{lang_code}_{vid_path.name}"
            media_prep = self._prepare_wa_status_media(vid_path, wa_file, max_duration_sec=30, max_mb=15.0)
            if media_prep.get("warnings"):
                adapted["warnings"] = list(dict.fromkeys(adapted.get("warnings", []) + media_prep["warnings"]))

            (self.wa_dir / f"whatsapp_{lang_code}_caption.txt").write_text(caption, encoding="utf-8")
            self._save_meta_json(
                self.wa_dir / f"whatsapp_{lang_code}_meta.json",
                adapted,
                {"platform": "whatsapp_status", "media_prep": media_prep},
            )

            # 1-Click WhatsApp Status Web URL
            encoded_caption = urllib.parse.quote(caption)
            share_url = f"https://api.whatsapp.com/send?text={encoded_caption}"

            # Generate interactive HTML status launcher
            html_launcher = self.wa_dir / f"post_status_{lang_code}.html"
            html_content = f"""<!DOCTYPE html>
<html>
<head>
    <title>Post {lang_name} WhatsApp Status</title>
    <meta charset="utf-8">
    <style>
        body {{ font-family: system-ui, sans-serif; background: #0b141a; color: #e9edef; padding: 30px; text-align: center; }}
        .card {{ background: #111b21; max-width: 500px; margin: 0 auto; padding: 25px; border-radius: 12px; border: 1px solid #202c33; }}
        .btn {{ display: inline-block; background: #00a884; color: #fff; text-decoration: none; padding: 14px 28px; border-radius: 8px; font-weight: bold; margin-top: 20px; }}
        .btn:hover {{ background: #008f6f; }}
        video {{ width: 100%; max-height: 400px; border-radius: 8px; margin: 15px 0; }}
    </style>
</head>
<body>
    <div class="card">
        <h2>{flag} {lang_name} WhatsApp Story</h2>
        <p><strong>{display_title}</strong></p>
        <video controls src="{wa_file.name}"></video>
        <p><a href="{share_url}" target="_blank" class="btn">🚀 Share to WhatsApp Status</a></p>
    </div>
</body>
</html>"""
            html_launcher.write_text(html_content, encoding="utf-8")

            if progress_callback:
                progress_callback(f"[{idx}/3] Prepared {flag} {lang_name} WhatsApp Status...")

            logger.info(f"💬 [{idx}/3] WhatsApp Status {flag} {lang_name} ready: {html_launcher.name}")

            if dry_run:
                res: Dict[str, Any] = {
                    "status": "DRY_RUN",
                    "file": str(wa_file.resolve()),
                    "media_prep": media_prep,
                }
            elif self.wa_token and self.wa_phone_id and self.wa_target_phone:
                cloud_res = self._upload_whatsapp_media_cloud(wa_file, caption)
                if cloud_res.get("status") == "SENT_TO_WHATSAPP":
                    res = {
                        **cloud_res,
                        "file": str(wa_file.resolve()),
                        "launcher_html": str(html_launcher.resolve()),
                        "share_url": share_url,
                        "media_prep": media_prep,
                    }
                else:
                    logger.warning(
                        f"WhatsApp Cloud media dispatch did not complete ({cloud_res.get('status')}); "
                        "falling back to HTML share launcher / browser status without sending a fake text path."
                    )
                    res = {
                        "status": "READY_FOR_STATUS",
                        "cloud_error": cloud_res.get("error") or cloud_res.get("reason"),
                        "file": str(wa_file.resolve()),
                        "launcher_html": str(html_launcher.resolve()),
                        "share_url": share_url,
                        "media_prep": media_prep,
                    }
            else:
                logger.info(f"🌐 [WhatsApp] Attempting automated WhatsApp Status upload for {flag} {lang_name}...")
                res = self.browser_uploader.post_whatsapp_status(wa_file, caption)
                res["launcher_html"] = str(html_launcher.resolve())
                res["share_url"] = share_url
                res["media_prep"] = media_prep
                logger.info(f"🎉 [WHATSAPP {lang_name.upper()}] Browser Status: {res.get('status')}")

            results[lang_code] = self._attach_adapted_meta(res, adapted)

        return results

    # --------------------------------------------------------------------------
    # FULL STEP-BY-STEP ORCHESTRATOR
    # --------------------------------------------------------------------------
    def publish_all_platforms_step_by_step(
        self,
        videos: Dict[str, Path],
        package_data: Dict[str, Any],
        dry_run: bool = False,
        progress_callback: Optional[Callable[[str], None]] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Executes sequential publishing across Instagram, Facebook, and WhatsApp.
        Only records a daily limiter post when at least one upload actually succeeded.
        """
        if not dry_run and not force and not limiter.can_post_today():
            logger.info("⏸️ [Story Publisher] Daily social post limit reached. Skipping social syndication until tomorrow.")
            return {
                "status": "SKIPPED_DAILY_LIMIT",
                "instagram": {},
                "facebook": {},
                "whatsapp": {},
            }

        ig_results = self.upload_instagram_sequential(
            videos=videos,
            package_data=package_data,
            dry_run=dry_run,
            progress_callback=progress_callback,
        )

        fb_results = self.upload_facebook_sequential(
            videos=videos,
            package_data=package_data,
            dry_run=dry_run,
            progress_callback=progress_callback,
        )

        wa_results = self.upload_whatsapp_sequential(
            videos=videos,
            package_data=package_data,
            dry_run=dry_run,
            progress_callback=progress_callback,
        )

        succeeded_platforms: List[str] = []
        if _did_platform_succeed(ig_results):
            succeeded_platforms.append("instagram")
        if _did_platform_succeed(fb_results):
            succeeded_platforms.append("facebook")
        if _did_platform_succeed(wa_results):
            succeeded_platforms.append("whatsapp")

        any_ai_disclosure_required = any(
            bool(r.get("ai_disclosure_required"))
            for grp in (ig_results, fb_results, wa_results)
            for r in grp.values()
            if isinstance(r, dict)
        )
        first_comments = {
            plat: {lang: r.get("first_comment", "") for lang, r in grp.items() if isinstance(r, dict) and r.get("first_comment")}
            for plat, grp in (("instagram", ig_results), ("facebook", fb_results), ("whatsapp", wa_results))
        }

        if not dry_run and succeeded_platforms:
            try:
                limiter.record_post(
                    source="trilingual_daily_pipeline",
                    media_names=[v.name for v in videos.values() if v and v.exists()],
                    platforms=succeeded_platforms,
                )
            except Exception as e:
                logger.debug(f"Limiter record notice: {e}")
        elif not dry_run and not succeeded_platforms:
            logger.info("ℹ️ [Story Publisher] No uploads succeeded across IG/FB/WA; daily limiter NOT incremented.")

        return {
            "instagram": ig_results,
            "facebook": fb_results,
            "whatsapp": wa_results,
            "summary": {
                "succeeded_platforms": succeeded_platforms,
                "ai_disclosure_required": any_ai_disclosure_required,
                "first_comments": first_comments,
            },
        }
