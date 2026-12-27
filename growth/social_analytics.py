import datetime
import json
import logging
import os
import re
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from google import genai
from google.genai import types

import config
from growth.model_resolver import call_gemini_resilient
from syndication.api_uploader import DirectSocialApiUploader
from syndication.social_auth import SocialAuth

logger = logging.getLogger(__name__)

# Generic spam tags to deprioritize in 2026 Instagram/Facebook SEO
_GENERIC_SPAM_TAGS = {
    "#explore", "#explorepage", "#reels", "#reelsinstagram", "#reelsindia",
    "#instagood", "#instagram", "#fyp", "#viral", "#viralreels", "#trending",
    "#trendingreels", "#shorts", "#youtubeshorts", "#follow", "#like",
}


def _resolve_brand_mode(explicit_mode: Optional[str] = None) -> str:
    """Resolves SOCIAL_BRAND_MODE ('chamunda' | 'growth'). Defaults to 'chamunda' in 'auto' for backward compat."""
    raw = (explicit_mode or getattr(config, "SOCIAL_BRAND_MODE", None) or os.getenv("SOCIAL_BRAND_MODE", "auto")).strip().lower()
    if raw == "growth":
        return "growth"
    return "chamunda"


def _compute_post_score(post: Dict[str, Any]) -> float:
    """
    2026 Meta/Instagram composite ranking score.
    Prioritizes DM sends/public shares, saves, watch time/completion, and 3s hold/skip rate
    alongside views, likes, comments, replays, 1-min holds, and story replies.
    """
    views = float(post.get("views", 0) or post.get("plays", 0) or post.get("video_views", 0) or 0)
    likes = float(post.get("likes", 0) or 0)
    comments = float(post.get("comments", 0) or 0)
    shares = float(post.get("shares", 0) or 0)
    saved = float(post.get("saved", 0) or 0)
    reach = float(post.get("reach", 0) or 0)
    replays = float(post.get("replays", 0) or 0)
    one_min_views = float(post.get("one_min_views", 0) or 0)
    story_replies = float(post.get("story_replies", 0) or 0)
    avg_watch = float(post.get("avg_watch_time_sec", 0.0) or 0.0)
    completion = float(post.get("completion_rate", 0.0) or 0.0)
    skip_3s = float(post.get("skip_rate_3s", 0.0) or 0.0)

    comp_pct = completion * 100.0 if 0.0 < completion <= 1.0 else completion
    skip_pct = skip_3s * 100.0 if 0.0 < skip_3s <= 1.0 else skip_3s

    score = (
        views * 1.0
        + likes * 10.0
        + comments * 15.0
        + shares * 40.0
        + saved * 30.0
        + replays * 8.0
        + one_min_views * 4.0
        + story_replies * 25.0
        + avg_watch * 12.0
        + comp_pct * 5.0
    )

    if reach > 0:
        sends_per_reach = shares / reach
        saves_per_reach = saved / reach
        likes_per_reach = likes / reach
        score += (sends_per_reach * 2000.0) + (saves_per_reach * 1500.0) + (likes_per_reach * 400.0)

    if skip_pct > 0:
        if skip_pct < 45.0:
            score += 150.0
        elif skip_pct > 65.0:
            score *= 0.85

    return round(score, 2)


def _normalize_post_metrics(post: Dict[str, Any]) -> Dict[str, Any]:
    """Ensures optional 2026 ranking fields are present with safe numeric defaults."""
    plays = int(post.get("plays", 0) or post.get("video_views", 0) or post.get("views", 0) or 0)
    views = int(post.get("views", 0) or plays)
    reach = int(post.get("reach", 0) or 0)
    shares = int(post.get("shares", 0) or 0)
    saved = int(post.get("saved", 0) or 0)
    likes = int(post.get("likes", 0) or 0)
    comments = int(post.get("comments", 0) or 0)
    impressions = int(post.get("impressions", 0) or 0)
    replays = int(post.get("replays", 0) or 0)
    one_min_views = int(post.get("one_min_views", 0) or 0)
    story_replies = int(post.get("story_replies", 0) or 0)
    avg_watch = round(float(post.get("avg_watch_time_sec", 0.0) or 0.0), 2)
    completion = round(float(post.get("completion_rate", 0.0) or 0.0), 4)
    skip_3s = round(float(post.get("skip_rate_3s", 0.0) or 0.0), 4)

    normalized = dict(post)
    normalized.update({
        "views": views,
        "plays": plays,
        "video_views": int(post.get("video_views", 0) or plays),
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "saved": saved,
        "reach": reach,
        "impressions": impressions,
        "avg_watch_time_sec": avg_watch,
        "completion_rate": completion,
        "skip_rate_3s": skip_3s,
        "one_min_views": one_min_views,
        "replays": replays,
        "story_replies": story_replies,
        "sends_per_reach": round(shares / reach, 4) if reach > 0 else 0.0,
        "saves_per_reach": round(saved / reach, 4) if reach > 0 else 0.0,
        "likes_per_reach": round(likes / reach, 4) if reach > 0 else 0.0,
    })
    normalized["ranking_score"] = _compute_post_score(normalized)
    return normalized


class SocialGrowthEngine:
    """
    Autonomous Social Media Analytics & Content Evolution Engine (Instagram, Facebook, WhatsApp).
    Fetches live Reels/Feed/Carousel/Page engagement telemetry and local publishing history,
    identifies what drives DM sends, saves, reach, watch completion & 3s hold, and evolves
    prompts, captions, visuals, and <=5 hashtags for either Chamunda Automobile or Growth Mindset mode.
    """

    def __init__(self, api_key: Optional[str] = None, brand_mode: Optional[str] = None):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.brand_mode = _resolve_brand_mode(brand_mode)
        self.memory_file = config.OUTPUT_DIR / "social_growth.json"
        self.client = (
            genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(
                    timeout=20000.0,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
            if self.api_key
            else None
        )

    def load_social_memory(self) -> Dict[str, Any]:
        """Loads accumulated social growth intelligence or clean domain defaults."""
        if self.memory_file.exists():
            try:
                data = json.loads(self.memory_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception as e:
                logger.warning(f"Failed to read social growth memory: {e}")

        if self.brand_mode == "growth":
            return {
                "brand_mode": "growth",
                "total_posts_analyzed": 0,
                "analytics_sources": [],
                "winning_content_angles": [
                    "Actionable Stoic & discipline protocols backed by dopamine/neuroscience in 30-45 seconds",
                    "High-retention nature/wildlife metaphors translated into daily self-control habits",
                    "4:5 saveable carousel checklists for morning reset, focus, and evidence-based fitness",
                ],
                "winning_hook_formulas": [
                    "Frame-0 visual + bold 1-line tension hook in first 1.5s to keep 3s skip rate under 45%",
                    "Start with a relatable daily struggle ('kal se' procrastination, scroll fatigue) before the protocol",
                ],
                "top_hashtags": [
                    "#Discipline", "#Stoicism", "#GrowthMindset", "#DopamineReset", "#DailyHabits",
                ],
                "caption_rules": [
                    "Lead line 1 with a keyword-rich hook inside the first 125 chars (before Facebook 'See more').",
                    "Instagram max 5 targeted hashtags (Dec 18, 2025 cap); Facebook 0-3 clean topic tags; zero generic spam.",
                    "Close with a DM-share, Save, or reflective open question (never engagement-bait like 'Comment YES').",
                ],
                "visual_and_pacing_rules": [
                    "Keep key headline/text inside universal Meta 9:16 safe box (y:288..1248, 3:4 & 4:5 crop safe).",
                    "Use 1.5-3s visual pattern interrupts in the first 10s and burn in sound-off readable kinetic captions.",
                    "Include Meta 'AI info' disclosure (Dec 2, 2026 rule) whenever photorealistic AI visuals or realistic AI audio are used.",
                ],
                "avoid_patterns": [
                    "Avoid #Shorts leakage, TikTok/YouTube watermarks, or raw external links in FB/IG captions.",
                    "Avoid engagement-bait CTAs ('Like if you agree', 'Tag a friend') and >5 hashtags.",
                ],
                "recommended_daily_angles": [
                    "The 5-Minute Boredom Reset — How Low-Dopamine Mornings Rebuild Focus",
                    "Marcus Aurelius on Anger: The 3-Second Delay That Stops Regret",
                    "Why Sleeping 7 Hours Still Feels Tired (Adenosine & Morning Light Protocol)",
                ],
                "social_growth_score": 100,
            }

        return {
            "brand_mode": "chamunda",
            "total_posts_analyzed": 0,
            "analytics_sources": [],
            "winning_content_angles": [
                "Practical Royal Enfield service & mechanical care in Kalol (e.g., oil viscosity, one-way clutch, tappet tuning)",
                "Devotional Indian cultural blessings blended cleanly with Royal Enfield highway pride",
                "Specific model showcase (Classic 350, Bullet 350, Himalayan 450, 650 Twins) solving rider pain points",
            ],
            "winning_hook_formulas": [
                "Open immediately with a specific rider pain point or workshop insight in the first 1.5-2s (target skip rate <45%)",
                "Pair regional Gujarati/Hindi warmth with concrete Royal Enfield model or service details",
            ],
            "top_hashtags": [
                "#RoyalEnfield", "#ChamundaAutomobile", "#Classic350", "#Bullet350", "#Kalol",
            ],
            "caption_rules": [
                "Put a punchy 1-line hook or service tip in the first 125 chars before the contact block.",
                "Use max 5 targeted hashtags on Instagram (0-3 clean tags on Facebook); keep phone/location clean.",
                "Use a DM-share or Save CTA ('Send this to a Royal Enfield rider') instead of engagement-bait.",
            ],
            "visual_and_pacing_rules": [
                "Prefer Reels with 3-4 distinct dynamic visual cuts (2-4s each) inside Meta 9:16 safe zones.",
                "Always feature sharp mechanical details, genuine spare parts, or festive decorated motorcycles.",
                "Apply Meta 'AI info' disclosure (Dec 2, 2026 rule) whenever photorealistic AI visuals or realistic AI audio are used.",
            ],
            "avoid_patterns": [
                "Avoid posting static feed photos, #Shorts tags, or blank-caption clips with zero searchable keywords.",
                "Avoid repeating identical weekday greeting templates verbatim or exceeding 5 IG hashtags.",
            ],
            "recommended_daily_angles": [
                "Classic 350 & Bullet 350 Tappet & Engine Oil Secret — Why Kalol Heat Requires Timely Viscosity Change",
                "Royal Enfield One-Way Bearing & Chain Sprocket Inspection Before Highway Touring",
                "Himalayan 450 & Meteor 350 Genuine Spare Parts vs Local Duplicate Warning",
            ],
            "social_growth_score": 100,
        }

    def _fetch_instagram_metrics(self, max_items: int = 20) -> Dict[str, Any]:
        """Queries Instagram profile and recent Reels/Feed/Carousel media via DirectSocialApiUploader."""
        result: Dict[str, Any] = {"connected": False, "account": {}, "posts": []}
        try:
            uploader = DirectSocialApiUploader()
            cl = uploader.get_instagram_client()
            if not cl or not getattr(cl, "user_id", None):
                return result

            uid = cl.user_id
            info = cl.user_info(uid)
            followers = int(getattr(info, "follower_count", 0) or 0)
            media_count = int(getattr(info, "media_count", 0) or 0)

            result["connected"] = True
            result["account"] = {
                "username": getattr(info, "username", ""),
                "followers": followers,
                "media_count": media_count,
                "is_business": bool(getattr(info, "is_business", False)),
            }

            try:
                medias = cl.user_medias_v1(uid, amount=max_items)
            except Exception:
                medias = cl.user_medias(uid, amount=max_items)

            posts = []
            for m in medias:
                caption = (getattr(m, "caption_text", "") or "").strip()
                plays = int(getattr(m, "play_count", 0) or 0)
                views = int(getattr(m, "view_count", 0) or plays or 0)
                likes = int(getattr(m, "like_count", 0) or 0)
                comments = int(getattr(m, "comment_count", 0) or 0)
                shares = int(
                    getattr(m, "reshare_count", 0)
                    or getattr(m, "share_count", 0)
                    or getattr(m, "shares", 0)
                    or 0
                )
                saved = int(
                    getattr(m, "save_count", 0)
                    or getattr(m, "saved_count", 0)
                    or getattr(m, "saved", 0)
                    or 0
                )
                reach = int(getattr(m, "reach_count", 0) or getattr(m, "reach", 0) or 0)
                impressions = int(getattr(m, "impressions_count", 0) or getattr(m, "impressions", 0) or 0)
                replays = int(getattr(m, "replays_count", 0) or getattr(m, "replays", 0) or 0)
                one_min_views = int(getattr(m, "one_min_views", 0) or 0)
                story_replies = int(getattr(m, "story_replies", 0) or 0)
                avg_watch = float(getattr(m, "avg_watch_time_sec", 0.0) or 0.0)
                completion = float(getattr(m, "completion_rate", 0.0) or 0.0)
                skip_3s = float(getattr(m, "skip_rate_3s", 0.0) or 0.0)

                dur = round(float(getattr(m, "video_duration", 0.0) or 0.0), 1)
                media_type = int(getattr(m, "media_type", 1) or 1)
                default_prod = "clips" if media_type == 2 else ("carousel_container" if media_type == 8 else "feed")
                prod = str(getattr(m, "product_type", "") or default_prod)
                hashtags = re.findall(r"#\w+", caption.lower())
                denom = max(reach, views, followers, 1)
                taken_at = getattr(m, "taken_at", None)
                posts.append(_normalize_post_metrics({
                    "platform": "instagram",
                    "id": str(getattr(m, "pk", "")),
                    "product_type": prod,
                    "media_type": media_type,
                    "duration_sec": dur,
                    "views": views,
                    "plays": plays or views,
                    "video_views": views,
                    "likes": likes,
                    "comments": comments,
                    "shares": shares,
                    "saved": saved,
                    "reach": reach,
                    "impressions": impressions,
                    "avg_watch_time_sec": avg_watch,
                    "completion_rate": completion,
                    "skip_rate_3s": skip_3s,
                    "one_min_views": one_min_views,
                    "replays": replays,
                    "story_replies": story_replies,
                    "engagement_rate": round(((likes + comments + shares + saved) / denom) * 100, 2),
                    "caption_snippet": caption.replace("\n", " ")[:120],
                    "has_caption": bool(caption),
                    "hashtags": hashtags[:12],
                    "posted_at": taken_at.strftime("%Y-%m-%d %H:%M") if taken_at else "",
                }))

            result["posts"] = posts
        except Exception as e:
            logger.debug(f"Instagram analytics fetch notice: {e}")

        return result

    def _fetch_facebook_metrics(self, limit: int = 15) -> Dict[str, Any]:
        """Queries Facebook Page posts engagement if Meta Graph API token is configured."""
        result: Dict[str, Any] = {"connected": False, "posts": []}
        try:
            creds = SocialAuth().get_meta_credentials()
            token = creds.get("fb_page_token")
            page_id = creds.get("fb_page_id")
            if not token or not page_id:
                return result

            url = f"https://graph.facebook.com/v21.0/{page_id}/posts"
            params = {
                "fields": (
                    "id,message,created_time,shares,likes.summary(true),comments.summary(true),"
                    "insights.metric(post_impressions_unique,post_video_views,post_video_avg_time_watched)"
                ),
                "limit": limit,
                "access_token": token,
            }
            resp = requests.get(url, params=params, timeout=10)
            if resp.status_code != 200:
                # Fallback to baseline fields if insights permission is absent on page token
                params["fields"] = "id,message,created_time,shares,likes.summary(true),comments.summary(true)"
                resp = requests.get(url, params=params, timeout=10)
            if resp.status_code != 200:
                return result

            result["connected"] = True
            for item in resp.json().get("data", []):
                msg = (item.get("message") or "").strip()
                likes = int(item.get("likes", {}).get("summary", {}).get("total_count", 0))
                comments = int(item.get("comments", {}).get("summary", {}).get("total_count", 0))
                shares = int(item.get("shares", {}).get("count", 0) if isinstance(item.get("shares"), dict) else 0)

                reach = 0
                video_views = 0
                avg_watch_sec = 0.0
                insights_data = item.get("insights", {}).get("data", []) if isinstance(item.get("insights"), dict) else []
                for metric in insights_data:
                    m_name = metric.get("name", "")
                    values = metric.get("values") or []
                    val = values[0].get("value", 0) if values and isinstance(values[0], dict) else 0
                    if m_name == "post_impressions_unique":
                        reach = int(val or 0)
                    elif m_name == "post_video_views":
                        video_views = int(val or 0)
                    elif m_name == "post_video_avg_time_watched":
                        # Graph API returns average watch time in milliseconds
                        raw_watch = float(val or 0.0)
                        avg_watch_sec = round(raw_watch / 1000.0, 2) if raw_watch > 1000 else round(raw_watch, 2)

                result["posts"].append(_normalize_post_metrics({
                    "platform": "facebook",
                    "id": item.get("id", ""),
                    "product_type": "page_post",
                    "views": video_views,
                    "video_views": video_views,
                    "plays": video_views,
                    "reach": reach,
                    "likes": likes,
                    "comments": comments,
                    "shares": shares,
                    "avg_watch_time_sec": avg_watch_sec,
                    "caption_snippet": msg.replace("\n", " ")[:120],
                    "has_caption": bool(msg),
                    "hashtags": re.findall(r"#\w+", msg.lower())[:12],
                    "posted_at": str(item.get("created_time", ""))[:16],
                }))
        except Exception as e:
            logger.debug(f"Facebook analytics fetch notice: {e}")

        return result

    def _collect_local_social_telemetry(self) -> Dict[str, Any]:
        """Aggregates delivery reliability and recent campaigns across local social logs."""
        delivery = {"total_attempts": 0, "published": 0, "pending_queue": 0, "by_platform": {}}

        hist_file = config.OUTPUT_DIR / "social_history.json"
        if hist_file.exists():
            try:
                events = json.loads(hist_file.read_text(encoding="utf-8"))
                if isinstance(events, list):
                    for ev in events:
                        plat = str(ev.get("platform", "unknown")).lower()
                        st = str(ev.get("status", "")).upper()
                        bucket = delivery["by_platform"].setdefault(plat, {"published": 0, "other": 0})
                        delivery["total_attempts"] += 1
                        if st in ("PUBLISHED", "SUCCESS"):
                            delivery["published"] += 1
                            bucket["published"] += 1
                        else:
                            bucket["other"] += 1
            except Exception:
                pass

        queue_file = config.OUTPUT_DIR / "pending_social" / "queue.json"
        if queue_file.exists():
            try:
                q_items = json.loads(queue_file.read_text(encoding="utf-8"))
                delivery["pending_queue"] = sum(
                    1 for it in q_items if it.get("status") == "PENDING" and it.get("pending_platforms")
                )
            except Exception:
                pass

        recent_campaigns = []
        fest_hist = config.OUTPUT_DIR / "festival_history.json"
        if fest_hist.exists():
            try:
                f_data = json.loads(fest_hist.read_text(encoding="utf-8"))
                if isinstance(f_data, dict):
                    vals = sorted(f_data.values(), key=lambda x: x.get("date", ""), reverse=True)
                    recent_campaigns = [
                        {"date": x.get("date", ""), "name": x.get("festival", "")}
                        for x in vals[:12]
                    ]
            except Exception:
                pass

        return {"delivery": delivery, "recent_campaigns": recent_campaigns}

    def _summarize_social(
        self,
        ig_data: Optional[Dict[str, Any]],
        fb_data: Optional[Dict[str, Any]],
        local_data: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Computes objective social performance KPIs, winning hashtags, Reel vs Feed vs Carousel
        contrast, and 2026 ranking signals (sends/shares per reach, saves, watch time, skip rate).
        """
        ig_data = ig_data or {}
        fb_data = fb_data or {}
        local_data = local_data or {}
        ig_posts = [_normalize_post_metrics(p) for p in ig_data.get("posts", [])]
        fb_posts = [_normalize_post_metrics(p) for p in fb_data.get("posts", [])]
        all_posts = ig_posts + fb_posts

        reels = [p for p in ig_posts if p.get("product_type") == "clips" or p.get("media_type") == 2]
        carousels = [
            p for p in ig_posts
            if p.get("media_type") == 8 or p.get("product_type") == "carousel_container"
        ]
        # Feed includes both single-photo posts (media_type == 1) and carousels (media_type == 8)
        feeds = [
            p for p in ig_posts
            if (p.get("product_type") in ("feed", "carousel_container") or p.get("media_type") in (1, 8))
            and p.get("product_type") != "clips"
            and p.get("media_type") != 2
        ]

        reel_views = sum(p.get("views", 0) for p in reels)
        reel_likes = sum(p.get("likes", 0) for p in reels)
        feed_likes = sum(p.get("likes", 0) for p in feeds)
        carousel_likes = sum(p.get("likes", 0) for p in carousels)

        # IG-only totals (BUG FIX: never add FB posts into instagram_stats!)
        ig_total_views = sum(p.get("views", 0) for p in ig_posts)
        ig_total_likes = sum(p.get("likes", 0) for p in ig_posts)
        ig_total_shares = sum(p.get("shares", 0) for p in ig_posts)
        ig_total_saved = sum(p.get("saved", 0) for p in ig_posts)
        ig_total_reach = sum(p.get("reach", 0) for p in ig_posts)

        reach_posts = [p for p in ig_posts if p.get("reach", 0) > 0]
        watch_posts = [p for p in ig_posts if p.get("avg_watch_time_sec", 0.0) > 0]
        comp_posts = [p for p in ig_posts if p.get("completion_rate", 0.0) > 0]
        skip_posts = [p for p in ig_posts if p.get("skip_rate_3s", 0.0) > 0]

        scored = sorted(all_posts, key=lambda p: p.get("ranking_score", 0.0), reverse=True)
        top_posts = scored[:8]

        # Adaptive underperformer gate relative to account median when enough samples exist
        if len(scored) >= 4:
            median_score = statistics.median(p.get("ranking_score", 0.0) for p in scored)
            underperformers = [
                p for p in reversed(scored)
                if p.get("ranking_score", 0.0) < median_score * 0.5
            ][:6]
        else:
            underperformers = [
                p for p in reversed(scored)
                if p.get("views", 0) < 300
                and p.get("likes", 0) < 20
                and p.get("shares", 0) == 0
                and p.get("saved", 0) == 0
            ][:6]

        # Extract hashtags that actually correlated with top posts (filter generic spam tags)
        tag_counter: Counter = Counter()
        for p in scored[: max(1, len(scored) // 2)]:
            for t in p.get("hashtags", []):
                tl = t.lower()
                if tl not in _GENERIC_SPAM_TAGS:
                    tag_counter[tl] += 1
        top_hashtags = [t for t, _ in tag_counter.most_common(12)]

        # Facebook-only totals
        fb_total_views = sum(p.get("views", 0) for p in fb_posts)
        fb_total_likes = sum(p.get("likes", 0) for p in fb_posts)
        fb_total_shares = sum(p.get("shares", 0) for p in fb_posts)
        fb_total_comments = sum(p.get("comments", 0) for p in fb_posts)
        fb_total_reach = sum(p.get("reach", 0) for p in fb_posts)
        fb_watch_posts = [p for p in fb_posts if p.get("avg_watch_time_sec", 0.0) > 0]
        fb_comp_posts = [p for p in fb_posts if p.get("completion_rate", 0.0) > 0]

        # Compute objective score across connected accounts (rewards shares & saves!)
        ig_acc = ig_data.get("account", {})
        followers = ig_acc.get("followers", 0)
        all_views = ig_total_views + fb_total_views
        all_likes = ig_total_likes + fb_total_likes
        all_shares = ig_total_shares + fb_total_shares
        all_saved = ig_total_saved + sum(p.get("saved", 0) for p in fb_posts)
        score = min(
            999,
            100 + (followers // 10) + (all_views // 100) + all_likes + (all_shares * 5) + (all_saved * 4),
        )

        return {
            "instagram_stats": {
                **ig_acc,
                "recent_reels_count": len(reels),
                "recent_reels_avg_views": round(reel_views / max(len(reels), 1), 1),
                "recent_reels_avg_likes": round(reel_likes / max(len(reels), 1), 1),
                "recent_feed_photos_count": len(feeds),
                "recent_feed_avg_likes": round(feed_likes / max(len(feeds), 1), 1),
                "recent_carousel_count": len(carousels),
                "recent_carousel_avg_likes": round(carousel_likes / max(len(carousels), 1), 1),
                "total_recent_views": ig_total_views,
                "total_recent_likes": ig_total_likes,
                "total_recent_shares": ig_total_shares,
                "total_recent_saved": ig_total_saved,
                "total_recent_reach": ig_total_reach,
                "avg_sends_per_reach": (
                    round(sum(p["sends_per_reach"] for p in reach_posts) / len(reach_posts), 4)
                    if reach_posts else 0.0
                ),
                "avg_saves_per_reach": (
                    round(sum(p["saves_per_reach"] for p in reach_posts) / len(reach_posts), 4)
                    if reach_posts else 0.0
                ),
                "avg_likes_per_reach": (
                    round(sum(p["likes_per_reach"] for p in reach_posts) / len(reach_posts), 4)
                    if reach_posts else 0.0
                ),
                "avg_watch_time_sec": (
                    round(sum(p["avg_watch_time_sec"] for p in watch_posts) / len(watch_posts), 2)
                    if watch_posts else 0.0
                ),
                "avg_completion_rate": (
                    round(sum(p["completion_rate"] for p in comp_posts) / len(comp_posts), 4)
                    if comp_posts else 0.0
                ),
                "avg_skip_rate_3s": (
                    round(sum(p["skip_rate_3s"] for p in skip_posts) / len(skip_posts), 4)
                    if skip_posts else 0.0
                ),
            },
            "facebook_posts_count": len(fb_posts),
            "facebook_stats": {
                "posts_count": len(fb_posts),
                "total_views": fb_total_views,
                "total_likes": fb_total_likes,
                "total_shares": fb_total_shares,
                "total_comments": fb_total_comments,
                "total_reach": fb_total_reach,
                "avg_watch_time_sec": (
                    round(sum(p["avg_watch_time_sec"] for p in fb_watch_posts) / len(fb_watch_posts), 2)
                    if fb_watch_posts else 0.0
                ),
                "avg_completion_rate": (
                    round(sum(p["completion_rate"] for p in fb_comp_posts) / len(fb_comp_posts), 4)
                    if fb_comp_posts else 0.0
                ),
            },
            "delivery": local_data.get("delivery", {}),
            "recent_campaigns": local_data.get("recent_campaigns", []),
            "top_posts": top_posts,
            "underperformers": underperformers,
            "top_hashtags": top_hashtags,
            "social_growth_score": score,
        }

    def evolve_social_strategy(self, force: bool = False, cache_hours: float = 4.0) -> Dict[str, Any]:
        """
        Fetches live Instagram/Facebook/local metrics, uses Gemini to extract winning
        2026 ranking signals (sends-per-reach, saves, watch completion, skip rate <45%),
        and saves output/social_growth.json.
        """
        memory = self.load_social_memory()
        last_ts = float(memory.get("last_analyzed_ts", 0) or 0)
        if (
            not force
            and last_ts > 0
            and (time.time() - last_ts) < cache_hours * 3600
            and memory.get("instagram_stats")
        ):
            logger.debug("Using fresh cached social growth strategy (<4h old).")
            return memory

        ig_data = self._fetch_instagram_metrics()
        fb_data = self._fetch_facebook_metrics()
        local_data = self._collect_local_social_telemetry()

        sources = []
        if ig_data.get("connected"):
            sources.append("instagram_api")
        if fb_data.get("connected"):
            sources.append("facebook_graph_api")
        sources.append("local_telemetry")

        all_posts = (ig_data.get("posts") or []) + (fb_data.get("posts") or [])
        if not all_posts:
            logger.info("Using baseline social growth strategy (no live posts retrieved yet).")
            memory["analytics_sources"] = sources
            memory["delivery"] = local_data.get("delivery", {})
            return memory

        digest = self._summarize_social(ig_data, fb_data, local_data)
        ig_stats = digest["instagram_stats"]
        logger.info(
            f"📱 [Social Growth] Analyzed {len(all_posts)} social post(s) "
            f"(IG @{ig_stats.get('username', 'N/A')}: {ig_stats.get('followers', 0)} followers, "
            f"Reels avg {ig_stats.get('recent_reels_avg_views', 0)} views / {ig_stats.get('recent_reels_avg_likes', 0)} likes)..."
        )

        evolved: Optional[dict] = None
        if self.client:
            if self.brand_mode == "growth":
                persona = (
                    "a 2026 Social Media Growth & Reels Strategist for a Growth Mindset, Stoicism, "
                    "Discipline, Dopamine-Neuroscience & Fitness Science creator (EN/HI/GU crossover)"
                )
                niche_hint = (
                    "Stoic micro-stories, dopamine/habit protocols, nature metaphors, and saveable 4:5 carousels"
                )
                angle_label = "Growth Mindset / Stoicism / Science"
            else:
                persona = (
                    "a 2026 Social Media Growth & Reels Strategist for 'Chamunda Automobile Parts & Services' "
                    "(Kalol, Gujarat — Royal Enfield Specialist Only)"
                )
                niche_hint = (
                    "specific RE mechanical/service topics (Kalol service, spare parts, exhaust/thump, bearing/maintenance) "
                    "+ high-emotion festival/devotional Reels"
                )
                angle_label = "Chamunda Automobile / Royal Enfield"

            prompt = f"""
You are {persona}.
Analyze real social account performance metrics using 2026 Meta/Instagram ranking signals:

INSTAGRAM STATS:
{json.dumps(ig_stats, indent=2)}

FACEBOOK STATS:
{json.dumps(digest["facebook_stats"], indent=2)}

TOP PERFORMING POSTS (Ranked by DM Sends/Shares, Saves, Watch Time, Completion & Reach):
{json.dumps(digest["top_posts"], indent=2, ensure_ascii=False)}

LOWER PERFORMING POSTS (Relative to account median):
{json.dumps(digest["underperformers"], indent=2, ensure_ascii=False)}

TOP HASHTAGS FROM WINNERS:
{json.dumps(digest["top_hashtags"], indent=2)}

RECENT LOCAL CAMPAIGNS ALREADY POSTED:
{json.dumps(digest["recent_campaigns"][:8], indent=2)}

2026 PLATFORM CONSTRAINTS (MUST FOLLOW):
- Instagram official cap (Dec 18, 2025): MAXIMUM 5 targeted hashtags per post/Reel (NO generic spam like #explore, #reels, #instagood, #fyp).
- Facebook: 0 to 3 clean topic tags, hook inside first 125 chars, external links in Comment 1 only.
- Primary discovery signals: sends-per-reach (DM shares), saves, watch time/completion, and 3s hold (target skip_rate_3s < 45%).
- CTAs: prioritize DM-share, Save, and reflective open questions; NO engagement-bait ('Comment YES', 'Like if you agree', 'Tag a friend').
- Meta AI-disclosure rule (effective Dec 2, 2026): realistic AI photos, videos, or realistic-sounding audio MUST carry the 'AI info' disclosure label to remain eligible for recommendations.

Focus on what wins: {niche_hint} outperform captionless or static posts!

Respond ONLY with valid JSON matching this schema:
{{
  "winning_content_angles": ["3 concrete winning content angles for {angle_label}"],
  "winning_hook_formulas": ["3 opening 0-3s voiceover/visual hooks to achieve skip rate <45%"],
  "top_hashtags": ["3 to 5 hyper-relevant niche hashtags (IG official max 5; FB 0-3 clean tags; zero generic spam)"],
  "caption_rules": ["3 specific caption rules (line 1 hook <=125 chars, DM-share/save/reflective CTA, AI-disclosure compliance)"],
  "visual_and_pacing_rules": ["3 rules for higher sends-per-reach, watch time, completion & Meta safe zones"],
  "avoid_patterns": ["3 underperforming or penalized patterns to stop repeating"],
  "recommended_daily_angles": ["5 fresh non-duplicate daily topic ideas distinct from recent campaigns"]
}}
"""
            try:
                res, used_model = call_gemini_resilient(
                    client=self.client,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.4,
                    ),
                    tier="hydrogen",
                    task_name="Social Growth Strategy Evolution",
                )
                parsed = json.loads(res.text)
                if isinstance(parsed, dict) and parsed.get("winning_content_angles"):
                    evolved = parsed
                    logger.info(f"🚀 Social Growth Memory updated via {used_model}!")
            except Exception as e:
                logger.info(f"ℹ️ Social Gemini synthesis fallback ({e}); persisting live stats directly.")

        raw_tags = (evolved or {}).get("top_hashtags") or digest["top_hashtags"] or memory.get("top_hashtags", [])
        merged_tags = [t for t in raw_tags if str(t).lower() not in _GENERIC_SPAM_TAGS][:5] or list(raw_tags)[:5]

        updated = {
            **memory,
            **(evolved or {}),
            "brand_mode": self.brand_mode,
            "total_posts_analyzed": len(all_posts),
            "analytics_sources": sources,
            "instagram_stats": ig_stats,
            "facebook_stats": digest["facebook_stats"],
            "top_posts": digest["top_posts"][:6],
            "top_hashtags": merged_tags,
            "delivery": digest["delivery"],
            "recent_campaigns": digest["recent_campaigns"],
            "social_growth_score": digest["social_growth_score"],
            "last_analyzed_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "last_analyzed_ts": time.time(),
        }

        try:
            self.memory_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.memory_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(updated, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.memory_file)
        except Exception as e:
            logger.warning(f"Failed to persist social growth memory: {e}")

        return updated

    def get_social_prompt_context(self) -> str:
        """Formats live learned Social insights for injection into festival/daily creators."""
        mem = self.load_social_memory()
        ig = mem.get("instagram_stats", {})
        angles = "\n".join([f"  • {a}" for a in mem.get("winning_content_angles", [])[:3]])
        hooks = "\n".join([f"  • {h}" for h in mem.get("winning_hook_formulas", [])[:3]])
        rules = "\n".join([f"  • {r}" for r in mem.get("visual_and_pacing_rules", [])[:3]])
        avoid = "\n".join([f"  ✗ {a}" for a in mem.get("avoid_patterns", [])[:3]])
        wins = "\n".join(
            [
                f"  ★ {p.get('views', 0)} views, {p.get('likes', 0)} likes, {p.get('shares', 0)} shares, {p.get('saved', 0)} saves: \"{p.get('caption_snippet', '')[:65]}\""
                for p in mem.get("top_posts", [])[:3]
            ]
        )

        if ig:
            stats_line = (
                f"IG Followers={ig.get('followers', 0)}, Reels Avg={ig.get('recent_reels_avg_views', 0)} views / "
                f"{ig.get('recent_reels_avg_likes', 0)} likes"
            )
            if ig.get("avg_sends_per_reach", 0) > 0:
                stats_line += f", Sends/Reach={ig['avg_sends_per_reach']:.2%}"
            if ig.get("avg_skip_rate_3s", 0) > 0:
                stats_line += f", Skip3s={ig['avg_skip_rate_3s']:.1f}%"
        else:
            mode_label = (
                "Growth Mindset / Stoicism" if self.brand_mode == "growth" else "Chamunda Royal Enfield"
            )
            stats_line = f"Using {mode_label} domain growth defaults"

        parts = [f"LIVE SOCIAL ANALYTICS INTELLIGENCE ({stats_line}):"]
        if wins:
            parts.append(f"Top Performing Posts:\n{wins}")
        if angles:
            parts.append(f"Winning Angles:\n{angles}")
        if hooks:
            parts.append(f"Winning Hooks:\n{hooks}")
        if rules:
            parts.append(f"Visual & Retention Rules:\n{rules}")
        if avoid:
            parts.append(f"Patterns to Avoid:\n{avoid}")
        return "\n\n".join(parts)

