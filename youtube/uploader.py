import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
except ImportError:  # pragma: no cover - allows pure-python helpers/tests in slim envs
    build = None
    MediaFileUpload = None

    class HttpError(Exception):
        def __init__(self, resp=None, content=b"", *args, **kwargs):
            self.resp = resp
            self.content = content
            super().__init__(*args, **kwargs)

import config
from growth.network_guard import NETWORK_EXCEPTIONS, NetworkGuard
from youtube.auth import YouTubeAuth

logger = logging.getLogger(__name__)

# Official YouTube Data API v3 upload-page limits
YOUTUBE_MAX_TITLE_CHARS = 100
YOUTUBE_MAX_DESCRIPTION_BYTES = 5000
YOUTUBE_MAX_TAGS_TOTAL_CHARS = 500
YOUTUBE_MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024  # 2 MB
LANGUAGE_DISPLAY_NAMES = {
    "en": "English",
    "hi": "Hindi",
    "gu": "Gujarati",
}
VALID_LICENSES = {"youtube", "creativeCommon"}


def normalize_language_code(lang: Optional[str]) -> str:
    """Normalizes language tags like 'en-US'/'hi-IN' or names to clean ISO-639-1 codes."""
    raw = (lang or "").strip().lower()
    if not raw:
        return str(getattr(config, "YOUTUBE_DEFAULT_LANGUAGE", "en")).lower()
    if raw.startswith("hi") or raw == "hindi":
        return "hi"
    if raw.startswith("gu") or raw == "gujarati":
        return "gu"
    if raw.startswith("en") or raw == "english":
        return "en"
    return raw.split("-")[0]


def sanitize_title(title: str, max_chars: int = YOUTUBE_MAX_TITLE_CHARS) -> str:
    """Strips angle brackets, collapses whitespace, and word-safely clamps to YouTube's 100-char limit."""
    clean = re.sub(r"[<>]", "", title or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        clean = "Daily Growth"
    if len(clean) <= max_chars:
        return clean
    clipped = clean[:max_chars].rstrip()
    last_space = clipped.rfind(" ")
    if last_space >= int(max_chars * 0.65):
        clipped = clipped[:last_space].rstrip(" ,;:-")
    return clipped or clean[:max_chars]


def sanitize_description(description: str, max_bytes: int = YOUTUBE_MAX_DESCRIPTION_BYTES) -> str:
    """Strips forbidden angle brackets and clamps strictly to YouTube's 5000 UTF-8 byte limit."""
    clean = re.sub(r"[<>]", "", description or "").strip()
    encoded = clean.encode("utf-8")
    if len(encoded) <= max_bytes:
        return clean
    # Truncate cleanly on a UTF-8 character boundary without splitting Indic glyphs
    truncated = encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()
    last_nl = truncated.rfind("\n")
    if last_nl >= int(len(truncated) * 0.75):
        truncated = truncated[:last_nl].rstrip()
    return truncated


def _tag_quota_cost(tag: str, is_first: bool) -> int:
    """Computes YouTube's tag length cost (multi-word tags count +2 quotes, plus comma separator)."""
    cost = len(tag) + (2 if " " in tag else 0)
    return cost if is_first else cost + 1


def sanitize_tags(
    tags: Optional[List[str]],
    max_total_chars: int = YOUTUBE_MAX_TAGS_TOTAL_CHARS,
) -> List[str]:
    """Cleans, deduplicates, and packs tags within YouTube's exact 500-character total budget."""
    if not tags:
        return []
    result: List[str] = []
    seen = set()
    used_chars = 0
    for raw_tag in tags:
        clean = re.sub(r"[<>]", "", str(raw_tag or "")).strip().lstrip("#").strip()
        clean = re.sub(r"\s+", " ", clean)
        if not clean or len(clean) > 100:
            continue
        key = clean.lower()
        if key in seen:
            continue
        cost = _tag_quota_cost(clean, is_first=(len(result) == 0))
        if used_chars + cost > max_total_chars:
            continue
        seen.add(key)
        result.append(clean)
        used_chars += cost
    return result


def normalize_recording_date(recording_date: Optional[str] = None) -> str:
    """Returns a valid RFC 3339 UTC timestamp string for YouTube recordingDetails.recordingDate."""
    if recording_date:
        raw = str(recording_date).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
            return f"{raw}T00:00:00.000Z"
        if re.match(r"^\d{4}-\d{2}-\d{2}T", raw):
            return raw if (raw.endswith("Z") or "+" in raw[10:]) else f"{raw}Z"
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00.000Z")


def normalize_publish_at(publish_at: Optional[str], privacy_status: str) -> Optional[str]:
    """Validates status.publishAt (YouTube only accepts publishAt when privacyStatus == 'private')."""
    if not publish_at or privacy_status != "private":
        if publish_at and privacy_status != "private":
            logger.warning(
                f"Ignoring publishAt='{publish_at}' because YouTube requires privacyStatus='private' for scheduled uploads."
            )
        return None
    raw = str(publish_at).strip()
    if not raw:
        return None
    return raw if (raw.endswith("Z") or "+" in raw[10:]) else f"{raw}Z"


def resolve_default_playlist_name(lang: str = "en", is_short: bool = True) -> str:
    """Resolves the target playlist name for Shorts (by language) or 16:9 Masterclasses."""
    names = getattr(config, "YOUTUBE_PLAYLIST_NAMES", None) or {}
    norm_lang = normalize_language_code(lang)
    if not is_short:
        return names.get("long", "Daily Growth — Mindset & Science Masterclasses")
    if norm_lang == "hi":
        return names.get("shorts_hi", "Daily Growth — Hindi Shorts")
    if norm_lang == "gu":
        return names.get("shorts_gu", "Daily Growth — Gujarati Shorts")
    return names.get("shorts_en", "Daily Growth — English Shorts")


def build_video_insert_body(
    *,
    title: str,
    description: str,
    tags: Optional[List[str]] = None,
    category_id: str = "27",
    privacy_status: Optional[str] = None,
    default_language: Optional[str] = None,
    default_audio_language: Optional[str] = None,
    made_for_kids: Optional[bool] = None,
    contains_synthetic_media: Optional[bool] = None,
    has_paid_product_placement: Optional[bool] = None,
    license_type: Optional[str] = None,
    embeddable: Optional[bool] = None,
    public_stats_viewable: Optional[bool] = None,
    publish_at: Optional[str] = None,
    recording_date: Optional[str] = None,
    location_description: Optional[str] = None,
    localizations: Optional[Dict[str, Dict[str, str]]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Builds the complete YouTube Data API v3 `(part, body)` payload covering all writable
    fields from the YouTube Studio Video Upload page.
    """
    eff_privacy = (privacy_status or getattr(config, "YOUTUBE_PRIVACY_STATUS", "unlisted")).strip().lower()
    if eff_privacy not in {"public", "unlisted", "private"}:
        eff_privacy = "unlisted"

    eff_lang = normalize_language_code(default_language)
    eff_audio_lang = normalize_language_code(default_audio_language or eff_lang)
    eff_license = (license_type or getattr(config, "YOUTUBE_LICENSE", "youtube")).strip()
    if eff_license not in VALID_LICENSES:
        eff_license = "youtube"

    eff_made_for_kids = (
        bool(getattr(config, "YOUTUBE_MADE_FOR_KIDS", False))
        if made_for_kids is None
        else bool(made_for_kids)
    )
    eff_synthetic = (
        bool(getattr(config, "YOUTUBE_CONTAINS_SYNTHETIC_MEDIA", False))
        if contains_synthetic_media is None
        else bool(contains_synthetic_media)
    )
    eff_paid_promo = (
        bool(getattr(config, "YOUTUBE_HAS_PAID_PRODUCT_PLACEMENT", False))
        if has_paid_product_placement is None
        else bool(has_paid_product_placement)
    )
    eff_embeddable = (
        bool(getattr(config, "YOUTUBE_EMBEDDABLE", True))
        if embeddable is None
        else bool(embeddable)
    )
    eff_public_stats = (
        bool(getattr(config, "YOUTUBE_PUBLIC_STATS_VIEWABLE", True))
        if public_stats_viewable is None
        else bool(public_stats_viewable)
    )
    eff_publish_at = normalize_publish_at(publish_at, eff_privacy)
    eff_location = (location_description or getattr(config, "YOUTUBE_RECORDING_LOCATION", "")).strip()

    clean_title = sanitize_title(title)
    clean_desc = sanitize_description(description)
    clean_tags = sanitize_tags(tags)

    snippet: Dict[str, Any] = {
        "title": clean_title,
        "description": clean_desc,
        "tags": clean_tags,
        "categoryId": str(category_id or getattr(config, "DEFAULT_CATEGORY_ID", "27")),
        "defaultLanguage": eff_lang,
        "defaultAudioLanguage": eff_audio_lang,
    }

    status: Dict[str, Any] = {
        "privacyStatus": eff_privacy,
        "license": eff_license,
        "embeddable": eff_embeddable,
        "publicStatsViewable": eff_public_stats,
        "selfDeclaredMadeForKids": eff_made_for_kids,
        "containsSyntheticMedia": eff_synthetic,
    }
    if eff_publish_at:
        status["publishAt"] = eff_publish_at

    recording_details: Dict[str, Any] = {
        "recordingDate": normalize_recording_date(recording_date),
    }
    if eff_location:
        recording_details["locationDescription"] = eff_location

    paid_details: Dict[str, Any] = {
        "hasPaidProductPlacement": eff_paid_promo,
    }

    body: Dict[str, Any] = {
        "snippet": snippet,
        "status": status,
        "recordingDetails": recording_details,
        "paidProductPlacementDetails": paid_details,
    }
    parts = ["snippet", "status", "recordingDetails", "paidProductPlacementDetails"]

    # Optional multi-language localized titles/descriptions
    if localizations and isinstance(localizations, dict):
        clean_locs: Dict[str, Dict[str, str]] = {}
        for loc_lang, loc_data in localizations.items():
            if not isinstance(loc_data, dict):
                continue
            code = normalize_language_code(loc_lang)
            loc_title = sanitize_title(loc_data.get("title", "")) if loc_data.get("title") else ""
            loc_desc = sanitize_description(loc_data.get("description", "")) if loc_data.get("description") else ""
            if loc_title:
                clean_locs[code] = {"title": loc_title, "description": loc_desc or clean_desc}
        if clean_locs:
            body["localizations"] = clean_locs
            parts.append("localizations")

    return ",".join(parts), body


class YouTubeUploader:
    def __init__(self, auth: Optional[YouTubeAuth] = None):
        self.auth = auth or YouTubeAuth()
        self._service = None
        self._playlist_cache: Dict[str, str] = {}

    @property
    def service(self):
        if self._service is None:
            if build is None:
                raise ImportError("google-api-python-client is required for YouTube API uploads.")
            creds = self.auth.get_credentials()
            self._service = build("youtube", "v3", credentials=creds)
        return self._service

    def _infer_is_short(self, title: str, tags: List[str], is_short: Optional[bool]) -> bool:
        if is_short is not None:
            return bool(is_short)
        lower_title = (title or "").lower()
        lower_tags = {t.lower() for t in (tags or [])}
        return ("#shorts" in lower_title) or ("shorts" in lower_tags)

    def _execute_resumable_insert(
        self,
        *,
        part_str: str,
        body: Dict[str, Any],
        video_path: Path,
        notify_subscribers: bool,
        retry_on_error_cb,
    ) -> dict:
        if MediaFileUpload is None:
            raise ImportError("google-api-python-client is required for YouTube API uploads.")

        media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            resumable=True,
            chunksize=1024 * 1024 * 5,  # 5MB chunks
        )
        request = self.service.videos().insert(
            part=part_str,
            body=body,
            media_body=media,
            notifySubscribers=bool(notify_subscribers),
        )

        response = None
        retry = 0
        max_retries = 10
        while response is None:
            try:
                status, response = request.next_chunk()
                if status:
                    progress = int(status.progress() * 100)
                    logger.info(f"Upload progress: {progress}%")
            except NETWORK_EXCEPTIONS as net_err:
                logger.warning(f"⚠️ Network disconnected during upload ({net_err}). Pausing and waiting for reconnection...")
                NetworkGuard.wait_for_network()
                logger.info("🌐 Network restored. Resuming YouTube upload chunk...")
                time.sleep(2)
            except HttpError as e:
                if getattr(e, "resp", None) is not None and e.resp.status in [500, 502, 503, 504] and retry < max_retries:
                    retry += 1
                    wait_time = 2 ** retry
                    logger.warning(f"YouTube server error ({e.resp.status}). Retrying in {wait_time}s...")
                    time.sleep(wait_time)
                else:
                    return retry_on_error_cb(e)
        return response

    def upload_video(
        self,
        video_path: Path,
        title: str,
        description: str,
        tags: Optional[List[str]] = None,
        category_id: str = "27",
        privacy_status: Optional[str] = None,
        pinned_comment: Optional[str] = None,
        thumbnail_path: Optional[Path] = None,
        *,
        default_language: Optional[str] = None,
        default_audio_language: Optional[str] = None,
        made_for_kids: Optional[bool] = None,
        contains_synthetic_media: Optional[bool] = None,
        has_paid_product_placement: Optional[bool] = None,
        license_type: Optional[str] = None,
        embeddable: Optional[bool] = None,
        public_stats_viewable: Optional[bool] = None,
        publish_at: Optional[str] = None,
        recording_date: Optional[str] = None,
        location_description: Optional[str] = None,
        localizations: Optional[Dict[str, Dict[str, str]]] = None,
        notify_subscribers: Optional[bool] = None,
        srt_path: Optional[Path] = None,
        caption_name: Optional[str] = None,
        playlist_name: Optional[str] = None,
        playlist_id: Optional[str] = None,
        is_short: Optional[bool] = None,
    ) -> dict:
        """
        Uploads an MP4 video to YouTube filling all writable YouTube Studio upload-page
        details: title, description, tags, category, languages, audience, altered/synthetic
        content disclosure, paid promotion declaration, license, embedding, like-count
        visibility, recording date/location, schedule (`publishAt`), localizations, custom
        thumbnail, SRT subtitle track, playlist assignment, and top-level engagement comment.
        """
        video_path = Path(video_path)
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")

        eff_privacy = (privacy_status or getattr(config, "YOUTUBE_PRIVACY_STATUS", "unlisted")).strip().lower()
        eff_notify = (
            bool(getattr(config, "YOUTUBE_NOTIFY_SUBSCRIBERS", True))
            if notify_subscribers is None
            else bool(notify_subscribers)
        )

        part_str, body = build_video_insert_body(
            title=title,
            description=description,
            tags=tags,
            category_id=category_id,
            privacy_status=eff_privacy,
            default_language=default_language,
            default_audio_language=default_audio_language,
            made_for_kids=made_for_kids,
            contains_synthetic_media=contains_synthetic_media,
            has_paid_product_placement=has_paid_product_placement,
            license_type=license_type,
            embeddable=embeddable,
            public_stats_viewable=public_stats_viewable,
            publish_at=publish_at,
            recording_date=recording_date,
            location_description=location_description,
            localizations=localizations,
        )

        clean_title = body["snippet"]["title"]
        clean_desc = body["snippet"]["description"]
        clean_tags = body["snippet"]["tags"]
        eff_lang = body["snippet"]["defaultLanguage"]
        eff_is_short = self._infer_is_short(clean_title, clean_tags, is_short)

        logger.info(
            f"Starting full-detail upload for: '{clean_title}' "
            f"(Privacy: {body['status']['privacyStatus']}, Lang: {eff_lang}, "
            f"Tags: {len(clean_tags)}, Synthetic: {body['status']['containsSyntheticMedia']}, "
            f"PaidPromo: {body['paidProductPlacementDetails']['hasPaidProductPlacement']})"
        )

        def _handle_http_error(e: Exception):
            err_lower = str(e).lower()
            # Graceful fallback if an optional newer part is rejected by an older API endpoint/account
            if any(tok in err_lower for tok in ("unexpectedpart", "paidproductplacementdetails", "containssyntheticmedia")):
                logger.warning(f"YouTube API rejected an optional metadata part ({e}). Retrying with core snippet,status,recordingDetails...")
                fallback_body = {
                    "snippet": body["snippet"],
                    "status": {k: v for k, v in body["status"].items() if k != "containsSyntheticMedia"},
                    "recordingDetails": body["recordingDetails"],
                }
                fallback_parts = "snippet,status,recordingDetails"
                return self._execute_resumable_insert(
                    part_str=fallback_parts,
                    body=fallback_body,
                    video_path=video_path,
                    notify_subscribers=eff_notify,
                    retry_on_error_cb=_heal_or_raise,
                )
            return _heal_or_raise(e)

        def _heal_or_raise(e: Exception):
            logger.error(f"YouTube upload error: {e}")
            from youtube.upload_healer import YouTubeUploadHealer

            healer = YouTubeUploadHealer(uploader=self)

            def retry_cb(r_path, r_meta):
                return self.upload_video(
                    video_path=r_path,
                    title=r_meta.get("title", clean_title),
                    description=r_meta.get("description", clean_desc),
                    tags=r_meta.get("tags", clean_tags),
                    category_id=category_id,
                    privacy_status=eff_privacy,
                    pinned_comment=pinned_comment,
                    thumbnail_path=thumbnail_path,
                    default_language=eff_lang,
                    default_audio_language=body["snippet"]["defaultAudioLanguage"],
                    made_for_kids=body["status"]["selfDeclaredMadeForKids"],
                    contains_synthetic_media=body["status"]["containsSyntheticMedia"],
                    has_paid_product_placement=body["paidProductPlacementDetails"]["hasPaidProductPlacement"],
                    license_type=body["status"]["license"],
                    embeddable=body["status"]["embeddable"],
                    public_stats_viewable=body["status"]["publicStatsViewable"],
                    publish_at=body["status"].get("publishAt"),
                    recording_date=body["recordingDetails"]["recordingDate"],
                    location_description=body["recordingDetails"].get("locationDescription"),
                    localizations=body.get("localizations"),
                    notify_subscribers=eff_notify,
                    srt_path=srt_path,
                    caption_name=caption_name,
                    playlist_name=playlist_name,
                    playlist_id=playlist_id,
                    is_short=eff_is_short,
                )

            corrected_res = healer.attempt_auto_correction(
                error=e,
                video_path=video_path,
                metadata={
                    "title": clean_title,
                    "description": clean_desc,
                    "tags": clean_tags,
                    "is_short": eff_is_short,
                },
                retry_callback=retry_cb,
            )
            if corrected_res:
                return corrected_res
            raise e

        response = self._execute_resumable_insert(
            part_str=part_str,
            body=body,
            video_path=video_path,
            notify_subscribers=eff_notify,
            retry_on_error_cb=_handle_http_error,
        )

        # If _handle_http_error already delegated through retry_cb and returned our result dict
        if isinstance(response, dict) and "video_url" in response and "filled_details" in response:
            return response

        video_id = response.get("id")
        video_url = f"https://youtu.be/{video_id}"
        logger.info(f"Successfully uploaded video to YouTube! URL: {video_url}")

        # 1. Attach custom thumbnail (if provided)
        thumbnail_attached = False
        if thumbnail_path and video_id:
            thumbnail_attached = self.set_thumbnail(video_id, Path(thumbnail_path))

        # 2. Upload SRT subtitles/captions track (if provided & enabled)
        caption_id = None
        if srt_path and video_id and bool(getattr(config, "YOUTUBE_UPLOAD_CAPTIONS", True)):
            caption_id = self.upload_captions(
                video_id=video_id,
                srt_path=Path(srt_path),
                language=body["snippet"]["defaultAudioLanguage"],
                name=caption_name,
            )

        # 3. Assign video to playlist (find or create)
        assigned_playlist_id = None
        target_playlist_name = playlist_name
        if not playlist_id and not target_playlist_name and bool(getattr(config, "YOUTUBE_AUTO_PLAYLIST", True)):
            target_playlist_name = resolve_default_playlist_name(eff_lang, is_short=eff_is_short)
        if video_id and (playlist_id or target_playlist_name):
            assigned_playlist_id = self.add_video_to_playlist(
                video_id=video_id,
                playlist_id=playlist_id,
                playlist_name=target_playlist_name,
            )

        # 4. Post top-level discussion comment (API v3 does not expose pin toggle)
        comment_id = None
        if pinned_comment and video_id:
            try:
                comment_id = self.post_comment(video_id, pinned_comment)
            except Exception as e:
                logger.warning(f"Could not post top-level comment: {e}")

        filled_details = {
            "title": clean_title,
            "description_bytes": len(clean_desc.encode("utf-8")),
            "tags_count": len(clean_tags),
            "category_id": body["snippet"]["categoryId"],
            "default_language": eff_lang,
            "default_audio_language": body["snippet"]["defaultAudioLanguage"],
            "privacy_status": body["status"]["privacyStatus"],
            "publish_at": body["status"].get("publishAt"),
            "made_for_kids": body["status"]["selfDeclaredMadeForKids"],
            "contains_synthetic_media": body["status"]["containsSyntheticMedia"],
            "has_paid_product_placement": body["paidProductPlacementDetails"]["hasPaidProductPlacement"],
            "license": body["status"]["license"],
            "embeddable": body["status"]["embeddable"],
            "public_stats_viewable": body["status"]["publicStatsViewable"],
            "recording_date": body["recordingDetails"]["recordingDate"],
            "location_description": body["recordingDetails"].get("locationDescription", ""),
            "localizations": sorted(body.get("localizations", {}).keys()),
            "notify_subscribers": eff_notify,
            "thumbnail_attached": thumbnail_attached,
            "caption_uploaded": bool(caption_id),
            "caption_id": caption_id,
            "playlist_id": assigned_playlist_id,
            "playlist_name": target_playlist_name or "",
            "comment_posted": bool(comment_id),
            "comment_id": comment_id,
            "studio_manual_only": [
                "Pin top-level comment",
                "End screens & info cards",
                "Shorts related-video link",
            ],
        }

        return {
            "video_id": video_id,
            "video_url": video_url,
            "title": clean_title,
            "privacy_status": body["status"]["privacyStatus"],
            "thumbnail_attached": thumbnail_attached,
            "caption_uploaded": bool(caption_id),
            "playlist_id": assigned_playlist_id,
            "comment_posted": bool(comment_id),
            "filled_details": filled_details,
        }

    def set_thumbnail(self, video_id: str, thumbnail_path: Path) -> bool:
        """
        Attaches a custom thumbnail (<2 MB JPEG/PNG) to an uploaded YouTube video via Data API v3.
        """
        thumb = Path(thumbnail_path) if thumbnail_path else None
        if not thumb or not thumb.exists():
            logger.warning(f"Thumbnail path does not exist: {thumbnail_path}")
            return False

        size_bytes = thumb.stat().st_size
        if size_bytes > YOUTUBE_MAX_THUMBNAIL_BYTES:
            logger.warning(
                f"⚠️ Thumbnail exceeds YouTube 2 MB limit ({size_bytes / (1024 * 1024):.2f} MB): {thumb.name}"
            )
            return False

        if MediaFileUpload is None:
            logger.warning("google-api-python-client missing; cannot attach thumbnail.")
            return False

        mimetype = "image/jpeg" if thumb.suffix.lower() in [".jpg", ".jpeg"] else "image/png"
        for attempt in range(2):
            try:
                logger.info(f"🖼️ Setting custom thumbnail for video {video_id}: {thumb.name}")
                media = MediaFileUpload(str(thumb), mimetype=mimetype, resumable=False)
                self.service.thumbnails().set(videoId=video_id, media_body=media).execute()
                logger.info(f"✨ Custom thumbnail successfully set for video {video_id}!")
                return True
            except Exception as e:
                if attempt == 0:
                    time.sleep(2)
                    continue
                logger.warning(f"⚠️ Could not set custom thumbnail for video {video_id}: {e}")
                return False
        return False

    def upload_captions(
        self,
        video_id: str,
        srt_path: Path,
        language: str = "en",
        name: Optional[str] = None,
        is_draft: bool = False,
    ) -> Optional[str]:
        """Uploads an SRT subtitle track via captions.insert (fills Studio Subtitles section)."""
        srt = Path(srt_path) if srt_path else None
        if not srt or not srt.exists() or srt.stat().st_size == 0:
            logger.debug(f"Caption file missing or empty: {srt_path}")
            return None
        if MediaFileUpload is None:
            logger.warning("google-api-python-client missing; cannot upload captions.")
            return None

        lang_code = normalize_language_code(language)
        track_name = name or LANGUAGE_DISPLAY_NAMES.get(lang_code, lang_code.upper())
        try:
            logger.info(f"💬 Uploading {track_name} ({lang_code}) captions for {video_id}: {srt.name}")
            media = MediaFileUpload(str(srt), mimetype="application/x-subrip", resumable=False)
            res = (
                self.service.captions()
                .insert(
                    part="snippet",
                    body={
                        "snippet": {
                            "videoId": video_id,
                            "language": lang_code,
                            "name": track_name,
                            "isDraft": bool(is_draft),
                        }
                    },
                    media_body=media,
                )
                .execute()
            )
            cid = res.get("id")
            logger.info(f"✨ Captions uploaded for {video_id} (caption ID: {cid})")
            return cid
        except Exception as e:
            logger.warning(f"⚠️ Could not upload captions for {video_id}: {e}")
            return None

    def get_or_create_playlist(
        self,
        playlist_name: str,
        description: str = "",
        privacy_status: str = "public",
    ) -> Optional[str]:
        """Finds an existing channel playlist by title (cached) or creates one."""
        clean_name = sanitize_title(playlist_name, max_chars=150)
        cache_key = clean_name.lower()
        if cache_key in self._playlist_cache:
            return self._playlist_cache[cache_key]

        try:
            page_token = None
            while True:
                res = (
                    self.service.playlists()
                    .list(part="snippet", mine=True, maxResults=50, pageToken=page_token)
                    .execute()
                )
                for item in res.get("items", []):
                    title = (item.get("snippet", {}).get("title") or "").strip()
                    pid = item.get("id")
                    if title and pid:
                        self._playlist_cache[title.lower()] = pid
                if cache_key in self._playlist_cache:
                    return self._playlist_cache[cache_key]
                page_token = res.get("nextPageToken")
                if not page_token:
                    break

            created = (
                self.service.playlists()
                .insert(
                    part="snippet,status",
                    body={
                        "snippet": {
                            "title": clean_name,
                            "description": sanitize_description(
                                description or f"{clean_name} — curated educational videos and insights."
                            ),
                        },
                        "status": {"privacyStatus": privacy_status},
                    },
                )
                .execute()
            )
            pid = created.get("id")
            if pid:
                self._playlist_cache[cache_key] = pid
                logger.info(f"📂 Created YouTube playlist '{clean_name}' (ID: {pid})")
            return pid
        except Exception as e:
            logger.warning(f"⚠️ Could not find/create playlist '{clean_name}': {e}")
            return None

    def add_video_to_playlist(
        self,
        video_id: str,
        playlist_id: Optional[str] = None,
        playlist_name: Optional[str] = None,
    ) -> Optional[str]:
        """Adds an uploaded video to the specified playlist (or resolves/creates by name)."""
        target_id = playlist_id
        if not target_id and playlist_name:
            target_id = self.get_or_create_playlist(playlist_name)
        if not target_id:
            return None
        try:
            self.service.playlistItems().insert(
                part="snippet",
                body={
                    "snippet": {
                        "playlistId": target_id,
                        "resourceId": {
                            "kind": "youtube#video",
                            "videoId": video_id,
                        },
                    }
                },
            ).execute()
            logger.info(f"📂 Added video {video_id} to playlist {target_id}")
            return target_id
        except Exception as e:
            err_s = str(e)
            if "alreadyexists" in err_s.lower() or "409" in err_s:
                logger.info(f"📂 Video {video_id} is already in playlist {target_id}")
                return target_id
            logger.warning(f"⚠️ Could not add video {video_id} to playlist {target_id}: {e}")
            return None

    def post_comment(self, video_id: str, comment_text: str) -> Optional[str]:
        """
        Posts a top-level comment on the newly uploaded video and returns the comment thread ID.
        Note: YouTube Data API v3 does not expose a pin-comment endpoint.
        """
        logger.info(f"Posting comment to video {video_id}...")
        res = (
            self.service.commentThreads()
            .insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": video_id,
                        "topLevelComment": {
                            "snippet": {
                                "textOriginal": comment_text,
                            }
                        },
                    }
                },
            )
            .execute()
        )
        return res.get("id") if isinstance(res, dict) else None
