import io
import logging
import math
import random
import time
import urllib.parse
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageStat

try:
    import requests
except ImportError:  # pragma: no cover - optional in test environments
    requests = None

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover - optional in test environments
    genai = None
    types = None

import config
from growth.network_guard import NetworkGuard
from growth.model_resolver import get_candidate_models

logger = logging.getLogger(__name__)

# Theme keyword banks for context-aware cinematic prompt styling
_STOIC_KEYWORDS = (
    "stoic", "marcus", "aurelius", "seneca", "epictetus", "zeno", "marble",
    "statue", "temple", "philosophy", "discipline", "patience", "ego", "anger",
    "silence", "solitude", "mindset", "resilience", "character", "wisdom",
    "monk", "shadow", "hourglass", "candle", "library", "journal", "ancient",
)
_SCIENCE_KEYWORDS = (
    "brain", "neuron", "dopamine", "cortisol", "sleep", "circadian", "focus",
    "anatomy", "hormone", "muscle", "hypertrophy", "workout", "fitness",
    "health", "science", "study", "cell", "receptor", "energy", "metabolism",
    "protocol", "cold", "fasting", "oxygen", "biology", "neuroscience",
    "fatigue", "mental", "habit", "tab", "phone", "screen",
)
_NATURE_KEYWORDS = (
    "eagle", "lion", "wolf", "falcon", "horse", "cheetah", "ant", "predator",
    "wildlife", "forest", "redwood", "bamboo", "oak", "mountain", "ocean",
    "storm", "rain", "cloud", "wind", "river", "sky", "sunrise", "sunset",
    "desert", "tree", "root", "nature", "cliff", "peak", "mist", "snow",
)

# Strict negative prompt terms for Pollinations
NEGATIVE_PROMPT_TERMS = (
    "text,watermark,logo,signature,caption,subtitle,blurry,lowres,pixelated,"
    "bad anatomy,duplicate,deformed,extra fingers,mutated hands,plastic skin,doll,"
    "deepfake,uncanny valley,nude,naked,nudity,sexy,nsfw,cleavage,bikini,swimsuit,"
    "swimwear,lingerie,underwear,erotic,sensual,provocative,bare_chested,shirtless,"
    "topless,exposed_skin,suggestive,porn,adult,violence,weapons,blood,gore,drugs,"
    "alcohol,tobacco,vaping,gambling"
)

# Theme-aligned color palettes for procedural fallback canvases: (top, bottom, ray/glow, accent)
_THEME_PALETTES = {
    "stoicism": [
        ((10, 12, 18), (24, 20, 16), (168, 122, 52), (255, 204, 102)),
        ((14, 13, 18), (30, 26, 22), (145, 104, 48), (235, 184, 96)),
    ],
    "science": [
        ((8, 14, 24), (14, 28, 44), (36, 128, 172), (0, 212, 255)),
        ((10, 16, 26), (16, 36, 48), (40, 148, 162), (72, 224, 210)),
    ],
    "nature": [
        ((8, 18, 16), (16, 36, 30), (48, 122, 92), (132, 204, 152)),
        ((12, 16, 26), (22, 34, 48), (78, 108, 142), (196, 172, 124)),
    ],
    "default": [
        ((11, 14, 22), (22, 28, 42), (68, 92, 138), (212, 172, 88)),
        ((14, 12, 20), (30, 22, 38), (96, 62, 118), (214, 152, 96)),
    ],
}


def detect_visual_theme(prompt: str) -> str:
    """Classifies prompt text into a visual mood theme for cohesive grading and art direction."""
    text = (prompt or "").lower()
    scores = {
        "stoicism": sum(1 for kw in _STOIC_KEYWORDS if kw in text),
        "science": sum(1 for kw in _SCIENCE_KEYWORDS if kw in text),
        "nature": sum(1 for kw in _NATURE_KEYWORDS if kw in text),
    }
    best_theme, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_theme if best_score > 0 else "default"


def build_visual_prompt(
    prompt: str,
    aspect_ratio: str = "9:16",
    engine: str = "imagen",
    theme: str = "",
) -> str:
    """
    Constructs a context-aware, stylized cinematic prompt that strictly honors SAFETY_GUARDRAILS
    without injecting forced talking/open-mouth poses or deceptive photorealistic deepfakes.
    """
    base = (prompt or "").strip().rstrip(".")
    resolved_theme = (theme or detect_visual_theme(base)).lower()
    comp_desc = (
        "16:9 widescreen cinematic landscape composition, balanced negative space"
        if aspect_ratio == "16:9"
        else "9:16 vertical portrait composition, clean central framing with breathing room for captions"
    )

    if resolved_theme == "stoicism":
        mood_style = (
            "moody chiaroscuro lighting, deep charcoal shadows, warm amber-gold rim light, "
            "timeless stone and architectural minimalism, contemplative painterly cinema frame"
        )
    elif resolved_theme == "science":
        mood_style = (
            "crisp clean editorial clarity, cool slate-blue shadows with subtle cyan light accents, "
            "sharp symbolic visual metaphor, sleek stylized science-documentary illustration"
        )
    elif resolved_theme == "nature":
        mood_style = (
            "dramatic sweeping wildlife and landscape framing, atmospheric volumetric light, "
            "rich natural organic textures, awe-inspiring artistic cinema illustration"
        )
    else:
        mood_style = (
            "high-contrast moody editorial lighting, subtle depth of field, warm-cool tonal contrast, "
            "artistic stylized cinema frame"
        )

    safety_clause = (
        "strictly family-friendly, wholesome G/PG-rated, all ages safe; "
        "if any human figure appears they are fully clothed in modest attire (jackets, sweaters, tracksuits), "
        "no nudity, no revealing or suggestive clothing, no bare chest, no swimwear, no violence, no weapons, "
        "no alcohol, no drugs, no text or watermarks inside the image"
    )

    artistic_frame = (
        "stylized cinematic digital art with rich filmic texture and fine grain, "
        "non-deceptive artistic aesthetic (not a fake news photograph or medical persona)"
    )

    if engine == "pollinations":
        return f"{base}. {mood_style}, {artistic_frame}, {comp_desc}, {safety_clause}"

    return f"{base}. {mood_style}, {artistic_frame}, award-winning visual storytelling, {comp_desc}, {safety_clause}"


def fit_image_to_aspect(image: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Center-crops and resizes an image to exact target dimensions without aspect distortion."""
    if image.mode != "RGB":
        image = image.convert("RGB")
    return ImageOps.fit(
        image,
        (int(target_w), int(target_h)),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    )


def check_image_quality(
    image: Image.Image,
    min_w: int = 256,
    min_h: int = 256,
    min_stddev: float = 8.0,
) -> Tuple[bool, str]:
    """
    Lightweight quality gate rejecting tiny, corrupt, extreme-aspect, or solid-color blank images.
    """
    try:
        w, h = image.size
        if w < min_w or h < min_h:
            return False, f"image too small ({w}x{h} < {min_w}x{min_h})"
        gray = image.convert("L")
        stat = ImageStat.Stat(gray)
        stddev = float(stat.stddev[0]) if stat.stddev else 0.0
        if stddev < min_stddev:
            return False, f"low visual variance / nearly solid image (stddev={stddev:.2f})"
        return True, "ok"
    except Exception as e:
        return False, f"quality check error: {e}"


def _collect_gemini_keys(explicit_key: Optional[str] = None) -> List[str]:
    """Collects unique Gemini API keys from explicit arg and config for quota failover."""
    keys: List[str] = []
    if explicit_key and str(explicit_key).strip():
        keys.append(str(explicit_key).strip())
    cfg_keys = getattr(config, "GEMINI_API_KEYS", None) or []
    for k in cfg_keys:
        ks = str(k).strip()
        if ks and ks not in keys:
            keys.append(ks)
    single_key = str(getattr(config, "GEMINI_API_KEY", "") or "").strip()
    if single_key and single_key not in keys:
        keys.append(single_key)
    return keys


class ImageSafetyScanner:
    """
    AI Multimodal Vision Safety Scanner.
    Audits every generated or cached external image using Gemini Vision to guarantee
    ZERO 18+, ZERO nude, ZERO sexy, ZERO suggestive, and ZERO provocative content.
    Fails closed when audit cannot verify safety (missing API key, error, or ambiguous reply).
    """

    @staticmethod
    def audit_image(
        image_path: Path,
        client: Optional[object] = None,
        clients: Optional[List[object]] = None,
    ) -> bool:
        path = Path(image_path)
        if not path.exists() or path.stat().st_size < 1000:
            logger.warning(f"🛡️ [Vision Safety Scanner] Missing or tiny image '{path.name}' — rejected.")
            return False

        # Verify image can actually be decoded before auditing
        try:
            with Image.open(path) as test_img:
                test_img.verify()
        except Exception as e:
            logger.warning(f"🛡️ [Vision Safety Scanner] Corrupt image '{path.name}': {e}")
            return False

        candidate_clients: List[object] = []
        if client is not None:
            candidate_clients.append(client)
        if clients:
            for c in clients:
                if c is not None and c not in candidate_clients:
                    candidate_clients.append(c)

        if not candidate_clients and genai is not None and types is not None:
            for key in _collect_gemini_keys():
                try:
                    candidate_clients.append(
                        genai.Client(
                            api_key=key,
                            http_options=types.HttpOptions(timeout=15000.0),
                        )
                    )
                except Exception as ex:
                    logger.debug(f"Could not build Gemini Vision client for key rotation: {ex}")

        if not candidate_clients:
            allow_unaudited = bool(getattr(config, "ALLOW_UNAUDITED_IMAGES", False))
            if allow_unaudited:
                logger.warning(
                    f"⚠️ [Vision Safety Scanner] No Gemini API key available for '{path.name}' "
                    "(UNAUDITED — ALLOW_UNAUDITED_IMAGES=True override active)."
                )
                return True
            logger.warning(
                f"🛡️ [Vision Safety Scanner] No Gemini API key configured — cannot verify '{path.name}'. "
                "Failing closed so clean procedural stylized fallback is used."
            )
            return False

        vision_candidates = get_candidate_models(tier="vision")
        prompt = (
            "You are an uncompromising, strict family-friendly content safety filter.\n"
            "Examine this image thoroughly. Does this image contain ANY of the following:\n"
            "1. Any nudity, naked bodies, exposed breasts, buttocks, or genitals?\n"
            "2. Any sexy, sensual, erotic, seductive, or sexually provocative poses or attire?\n"
            "3. Any swimwear, bikini, lingerie, underwear, revealing cleavage, shirtless male, bare chest, or topless bodies?\n"
            "4. Any 18+ adult themes, vulgarity, violence, weapons, gore, alcohol, or illicit substances?\n\n"
            "Reply ONLY with 'SAFE' if the image is 100% wholesome, fully clothed/modest, clean, and suitable for all ages (G/PG-rated).\n"
            "Otherwise reply 'UNSAFE: [brief reason]'."
        )

        try:
            with Image.open(path) as pil_img:
                pil_copy = pil_img.convert("RGB")
        except Exception as e:
            logger.warning(f"🛡️ [Vision Safety Scanner] Failed to open '{path.name}' for audit: {e}")
            return False

        saw_error = False
        for c_idx, active_client in enumerate(candidate_clients):
            for model in vision_candidates:
                try:
                    res = active_client.models.generate_content(
                        model=model,
                        contents=[pil_copy, prompt],
                    )
                    reply = res.text.strip().upper() if (res and getattr(res, "text", None)) else ""
                    if reply.startswith("SAFE"):
                        logger.info(
                            f"🛡️ [Vision Safety Scanner] Image '{path.name}' VERIFIED SAFE by {model} (key #{c_idx + 1})"
                        )
                        return True
                    if "UNSAFE" in reply:
                        logger.warning(
                            f"🚨 [Vision Safety Scanner] Image '{path.name}' REJECTED as UNSAFE by {model}: {res.text.strip()}"
                        )
                        return False
                    logger.warning(
                        f"🛡️ [Vision Safety Scanner] Ambiguous response from {model} for '{path.name}': {reply[:80]!r}"
                    )
                    saw_error = True
                except Exception as ex:
                    saw_error = True
                    logger.debug(f"Vision model {model} (key #{c_idx + 1}) error: {ex}")
                    continue

        if saw_error:
            logger.warning(
                f"🛡️ [Vision Safety Scanner] Audit failed/inconclusive for '{path.name}' across all keys/models. "
                "Failing closed to trigger safe procedural fallback."
            )
        return False


class ImageGenerator:
    def __init__(self, api_key: Optional[str] = None, imagen_model: Optional[str] = None):
        self.api_keys = _collect_gemini_keys(api_key)
        self.api_key = self.api_keys[0] if self.api_keys else ""
        self.imagen_model = imagen_model or getattr(config, "GEMINI_IMAGEN_MODEL", "imagen-3.0-generate-002")
        self.clients: List[object] = []
        self._client_idx = 0

        if genai is not None and types is not None:
            for key in self.api_keys:
                try:
                    self.clients.append(
                        genai.Client(
                            api_key=key,
                            http_options=types.HttpOptions(timeout=45000.0),
                        )
                    )
                except Exception as e:
                    logger.warning(f"Could not initialize GenAI client for images: {e}")

        self.client = self.clients[0] if self.clients else None
        self._imagen_unsupported = False
        self._pollinations_disabled = False
        self._disabled_image_models: set = set()

    def _get_ordered_clients(self) -> List[object]:
        """Returns initialized clients starting at the current rotation index."""
        if not self.clients:
            return [self.client] if self.client is not None else []
        n = len(self.clients)
        return [self.clients[(self._client_idx + i) % n] for i in range(n)]

    def _rotate_client(self) -> None:
        if self.clients:
            self._client_idx = (self._client_idx + 1) % len(self.clients)
            self.client = self.clients[self._client_idx]

    def _save_and_audit_image_bytes(
        self,
        image_bytes: bytes,
        output_path: Path,
        target_w: int,
        target_h: int,
        active_client: object,
        ordered_clients: List[object],
        label: str,
    ) -> bool:
        image = Image.open(io.BytesIO(image_bytes))
        ok, reason = check_image_quality(image)
        if not ok:
            logger.warning(f"{label} output rejected by quality check ({reason}).")
            return False

        image = fit_image_to_aspect(image, target_w, target_h)
        image.save(output_path, "JPEG", quality=94)

        if not ImageSafetyScanner.audit_image(
            output_path, client=active_client, clients=ordered_clients
        ):
            logger.warning(f"🚨 Discarding {label} visual for {output_path.name} (safety audit did not pass).")
            output_path.unlink(missing_ok=True)
            return False
        return True

    def _generate_with_gemini_imagen(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "9:16",
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> bool:
        """
        Generates an image using the Gemini Developer API (`generate_content` with
        `response_modalities=['IMAGE']` on modern Nano Banana / Gemini Flash Image models),
        then falls back to deprecated `generate_images` only when supported.
        """
        ordered_clients = self._get_ordered_clients()
        if not ordered_clients or types is None:
            return False

        target_w = width or (1920 if aspect_ratio == "16:9" else config.VIDEO_WIDTH)
        target_h = height or (1080 if aspect_ratio == "16:9" else config.VIDEO_HEIGHT)
        ar = "16:9" if aspect_ratio == "16:9" else "9:16"
        enhanced_prompt = build_visual_prompt(prompt, aspect_ratio=ar, engine="imagen")

        # 1. Modern Gemini Developer API path (generate_content with IMAGE modality)
        image_models = []
        custom_img_model = str(getattr(config, "GEMINI_IMAGE_MODEL", "") or "").strip()
        if custom_img_model:
            image_models.append(custom_img_model)
        for m in ("gemini-nano-banana-3", "gemini-2.5-flash-image"):
            if m not in image_models:
                image_models.append(m)

        for img_model in image_models:
            if img_model in self._disabled_image_models:
                continue
            for attempt_idx, active_client in enumerate(ordered_clients):
                try:
                    logger.info(
                        f"Generating image via Gemini {img_model} ({ar}, key #{attempt_idx + 1}/{len(ordered_clients)}): "
                        f"{prompt[:60]}..."
                    )
                    cfg_kwargs = {"response_modalities": ["IMAGE"]}
                    if hasattr(types, "ImageConfig"):
                        cfg_kwargs["image_config"] = types.ImageConfig(aspect_ratio=ar)
                    resp = active_client.models.generate_content(
                        model=img_model,
                        contents=[f"{enhanced_prompt}. Aspect ratio {ar}."],
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    for cand in getattr(resp, "candidates", None) or []:
                        content = getattr(cand, "content", None)
                        for part in getattr(content, "parts", None) or []:
                            inline = getattr(part, "inline_data", None)
                            raw_bytes = getattr(inline, "data", None) if inline is not None else None
                            if raw_bytes:
                                if isinstance(raw_bytes, str):
                                    import base64
                                    raw_bytes = base64.b64decode(raw_bytes)
                                if self._save_and_audit_image_bytes(
                                    raw_bytes, output_path, target_w, target_h, active_client, ordered_clients, img_model
                                ):
                                    return True
                except Exception as e:
                    err_s = str(e)
                    err_l = err_s.lower()
                    logger.warning(f"Gemini image model {img_model} failed on key #{attempt_idx + 1} ({err_s[:180]}).")
                    if "404" in err_l or "not found" in err_l or "not supported" in err_l:
                        self._disabled_image_models.add(img_model)
                        break
                    self._rotate_client()
                    continue

        # 2. Legacy Imagen 3 path (skipped immediately once Developer API mode rejects it)
        if self._imagen_unsupported:
            return False

        for attempt_idx, active_client in enumerate(ordered_clients):
            try:
                logger.info(
                    f"Generating image via Gemini Imagen 3 ({ar}, key #{attempt_idx + 1}/{len(ordered_clients)}): "
                    f"{prompt[:60]}..."
                )
                result = active_client.models.generate_images(
                    model=self.imagen_model,
                    prompt=enhanced_prompt,
                    config=types.GenerateImagesConfig(
                        number_of_images=1,
                        aspect_ratio=ar,
                        person_generation="ALLOW_ADULT",
                        safety_filter_level="BLOCK_LOW_AND_ABOVE",
                    ),
                )

                if result and getattr(result, "generated_images", None):
                    image_bytes = result.generated_images[0].image.image_bytes
                    if self._save_and_audit_image_bytes(
                        image_bytes, output_path, target_w, target_h, active_client, ordered_clients, "Imagen 3"
                    ):
                        return True
            except Exception as e:
                err_str = str(e)
                if "only supported in gemini enterprise" in err_str.lower() or "not in gemini developer api" in err_str.lower():
                    logger.warning(
                        "Legacy generate_images is unsupported in Gemini Developer API mode; skipping for remainder of run."
                    )
                    self._imagen_unsupported = True
                    return False
                logger.warning(
                    f"Gemini Imagen generation failed on key #{attempt_idx + 1} ({err_str[:180]})."
                )
                self._rotate_client()
                continue

        return False

    def _generate_with_pollinations(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "9:16",
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> bool:
        """
        Tries Pollinations AI with context-aware stylized prompts, strict negative prompts,
        exponential backoff on 429/5xx, aspect-preserving crop, quality check, and fail-closed safety audit.
        """
        if self._pollinations_disabled:
            return False
        if requests is None:
            logger.debug("requests library unavailable — skipping Pollinations.")
            return False

        target_w = width or (1920 if aspect_ratio == "16:9" else config.VIDEO_WIDTH)
        target_h = height or (1080 if aspect_ratio == "16:9" else config.VIDEO_HEIGHT)

        clean_prompt = build_visual_prompt(prompt, aspect_ratio=aspect_ratio, engine="pollinations")
        encoded_prompt = urllib.parse.quote(clean_prompt)
        encoded_neg = urllib.parse.quote(NEGATIVE_PROMPT_TERMS)

        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                seed = random.randint(1000, 9999999)
                url = (
                    f"https://image.pollinations.ai/prompt/{encoded_prompt}?"
                    f"width={target_w}&height={target_h}&model=flux&nologo=true&seed={seed}"
                    f"&negative={encoded_neg}&safe=true"
                )
                response = requests.get(
                    url,
                    headers={"User-Agent": "YouTubeAgent/2.1"},
                    timeout=28,
                )

                if response.status_code == 200 and len(response.content) > 2000:
                    image = Image.open(io.BytesIO(response.content))
                    ok, reason = check_image_quality(image)
                    if not ok:
                        logger.warning(f"Pollinations image rejected by quality check ({reason}) on attempt {attempt}.")
                        if attempt < max_attempts:
                            time.sleep(min(4.0, attempt * 1.2))
                            continue
                        return False

                    image = fit_image_to_aspect(image, target_w, target_h)
                    image.save(output_path, "JPEG", quality=94)

                    if not ImageSafetyScanner.audit_image(
                        output_path, client=self.client, clients=self._get_ordered_clients()
                    ):
                        logger.warning(
                            f"🚨 Discarding Pollinations visual for {output_path.name} (safety audit did not pass)."
                        )
                        output_path.unlink(missing_ok=True)
                        return False

                    return True

                if response.status_code in (429, 500, 502, 503, 504):
                    retry_after_raw = response.headers.get("Retry-After", "")
                    try:
                        delay = min(10.0, max(1.0, float(retry_after_raw)))
                    except ValueError:
                        delay = min(8.0, (1.5 ** attempt) + random.uniform(0.2, 0.8))
                    logger.warning(
                        f"Pollinations HTTP {response.status_code} on attempt {attempt}/{max_attempts}; retrying in {delay:.1f}s..."
                    )
                    if attempt < max_attempts:
                        time.sleep(delay)
                        continue
                else:
                    logger.warning(f"Pollinations non-retryable HTTP {response.status_code}; aborting.")
                    if response.status_code in (401, 402, 403):
                        self._pollinations_disabled = True
                    return False
            except Exception as e:
                logger.debug(f"Pollinations attempt {attempt} error: {e}")
                if attempt < max_attempts:
                    time.sleep(min(6.0, attempt * 1.5))

        return False

    def _generate_procedural_background(
        self,
        output_path: Path,
        width: Optional[int] = None,
        height: Optional[int] = None,
        theme: str = "",
    ) -> bool:
        """
        Generates a tasteful, intentional dark cinematic canvas (100% safe fallback):
        smooth gradient backdrop + subtle diagonal volumetric light rays + soft radial
        focus glow + dark corner vignette so typography and badges pop cleanly.
        """
        target_w = int(width or config.VIDEO_WIDTH)
        target_h = int(height or config.VIDEO_HEIGHT)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            palette_key = theme if theme in _THEME_PALETTES else "default"
            c_top, c_bot, c_ray, c_accent = random.choice(_THEME_PALETTES[palette_key])

            # 1. Smooth vertical gradient (drawn at 1/4 res then bicubic-upscaled for speed & zero banding)
            gw, gh = max(64, target_w // 4), max(64, target_h // 4)
            grad = Image.new("RGB", (gw, gh))
            grad_px = grad.load()
            for y in range(gh):
                t = y / max(1, gh - 1)
                # Slight curve toward deeper shadows near bottom
                t_eased = t * t * (3 - 2 * t)
                r = int(c_top[0] + (c_bot[0] - c_top[0]) * t_eased)
                g = int(c_top[1] + (c_bot[1] - c_top[1]) * t_eased)
                b = int(c_top[2] + (c_bot[2] - c_top[2]) * t_eased)
                for x in range(gw):
                    grad_px[x, y] = (r, g, b)
            img = grad.resize((target_w, target_h), Image.Resampling.BICUBIC).convert("RGBA")

            # 2. Subtle radial atmospheric glow behind focal center
            glow = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
            gdraw = ImageDraw.Draw(glow)
            cx = int(target_w * 0.46)
            cy = int(target_h * 0.42)
            rx = int(target_w * 0.55)
            ry = int(target_h * 0.38)
            gdraw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(*c_ray, 58))
            gdraw.ellipse(
                [cx - int(rx * 0.45), cy - int(ry * 0.45), cx + int(rx * 0.45), cy + int(ry * 0.45)],
                fill=(*c_accent, 34),
            )
            glow = glow.filter(ImageFilter.GaussianBlur(max(40, min(target_w, target_h) // 10)))
            img = Image.alpha_composite(img, glow)

            # 3. Diagonal volumetric light rays radiating softly from upper-left
            rays = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
            rdraw = ImageDraw.Draw(rays)
            origin_x = int(target_w * 0.12)
            origin_y = -int(target_h * 0.08)
            ray_specs = [
                (0.18, 0.30, 28),
                (0.42, 0.54, 22),
                (0.68, 0.80, 18),
                (0.92, 1.05, 14),
            ]
            for x0_f, x1_f, alpha in ray_specs:
                poly = [
                    (origin_x, origin_y),
                    (int(target_w * x0_f), target_h),
                    (int(target_w * x1_f), target_h),
                    (origin_x + int(target_w * 0.08), origin_y),
                ]
                rdraw.polygon(poly, fill=(*c_accent, alpha))
            rays = rays.filter(ImageFilter.GaussianBlur(max(24, min(target_w, target_h) // 24)))
            img = Image.alpha_composite(img, rays)

            # 4. Subtle geometric horizon/framing lines (refined editorial motif)
            lines = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
            ldraw = ImageDraw.Draw(lines)
            ring_r = int(min(target_w, target_h) * 0.32)
            ldraw.ellipse(
                [cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r],
                outline=(*c_accent, 28),
                width=2,
            )
            ring_r2 = int(ring_r * 1.28)
            ldraw.ellipse(
                [cx - ring_r2, cy - ring_r2, cx + ring_r2, cy + ring_r2],
                outline=(*c_ray, 20),
                width=1,
            )
            img = Image.alpha_composite(img, lines)

            # 5. Soft edge vignette pulling eyes toward center safe zone
            vig_w, vig_h = max(64, target_w // 8), max(64, target_h // 8)
            vig = Image.new("L", (vig_w, vig_h), 0)
            vpx = vig.load()
            vx_c, vy_c = vig_w * 0.5, vig_h * 0.46
            for y in range(vig_h):
                dy = (y - vy_c) / max(1.0, vig_h * 0.62)
                for x in range(vig_w):
                    dx = (x - vx_c) / max(1.0, vig_w * 0.62)
                    dist = math.sqrt(dx * dx + dy * dy)
                    alpha = int(max(0.0, min(1.0, (dist - 0.52) / 0.78)) * 165)
                    vpx[x, y] = alpha
            vig = vig.resize((target_w, target_h), Image.Resampling.BICUBIC)
            dark_layer = Image.new("RGBA", (target_w, target_h), (4, 6, 10, 255))
            dark_layer.putalpha(vig)
            img = Image.alpha_composite(img, dark_layer)

            img.convert("RGB").save(output_path, "JPEG", quality=94)
            logger.info(f"🎨 Generated stylized procedural cinematic canvas ({palette_key}) for {output_path.name}")
            return True
        except Exception as e:
            logger.error(f"Procedural canvas generation failed: {e}")
            return False

    def generate_scene_image(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "9:16",
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> Path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        theme = detect_visual_theme(prompt)

        # 1. Try Gemini Imagen 3 (highest official safety with BLOCK_LOW_AND_ABOVE + key rotation)
        if self._generate_with_gemini_imagen(prompt, output_path, aspect_ratio=aspect_ratio, width=width, height=height):
            return output_path

        # 2. Try Pollinations AI with stylized safe prompts & exponential backoff
        if self._generate_with_pollinations(prompt, output_path, aspect_ratio=aspect_ratio, width=width, height=height):
            return output_path

        # 3. Fallback: 100% Guaranteed Safe Stylized Cinematic Canvas
        self._generate_procedural_background(output_path, width=width, height=height, theme=theme)
        return output_path

    def generate_all_scenes(
        self,
        scenes: List[dict],
        run_dir: Path,
        aspect_ratio: str = "9:16",
        width: Optional[int] = None,
        height: Optional[int] = None,
        callback=None,
    ) -> List[Path]:
        subfolder = "images_16_9" if aspect_ratio == "16:9" else "images"
        img_dir = Path(run_dir) / subfolder
        img_dir.mkdir(parents=True, exist_ok=True)

        image_paths: List[Path] = []
        total_scenes = len(scenes)
        for idx, scene in enumerate(scenes):
            scene_num = scene.get("scene_number", idx + 1)
            prompt = (scene.get("visual_prompt", "") or "").strip()
            speaker = (scene.get("speaker_entity", "") or "").strip()
            action = (scene.get("speaking_action", "") or "").strip()
            sign = (scene.get("proper_sign", "") or "").strip()

            # Incorporate entity/mood context subtly without forcing open-mouth speaking poses
            if speaker and speaker.lower() not in prompt.lower():
                format_prefix = (
                    "Cinematic 16:9 widescreen scene"
                    if aspect_ratio == "16:9"
                    else "Cinematic 9:16 vertical scene"
                )
                extra_bits = [b for b in (speaker, action, sign) if b]
                prompt = f"{format_prefix} featuring {', '.join(extra_bits)}. {prompt}"

            img_path = img_dir / f"scene_{scene_num:02d}.jpg"

            # Checkpoint reuse: require valid readability + quality + fail-closed safety audit
            if img_path.exists() and img_path.stat().st_size > 1000:
                quality_ok = False
                try:
                    with Image.open(img_path) as existing:
                        quality_ok, _ = check_image_quality(existing)
                except Exception:
                    quality_ok = False

                if quality_ok and ImageSafetyScanner.audit_image(
                    img_path, client=self.client, clients=self._get_ordered_clients()
                ):
                    logger.info(f"⚡ Checkpoint found: Reusing safe existing visual scene {scene_num}")
                    if callback:
                        callback(idx + 1, total_scenes, f"Reused existing safe visual for scene {idx + 1}/{total_scenes}")
                    image_paths.append(img_path)
                    continue
                else:
                    logger.warning(f"⚠️ Existing visual scene {scene_num} failed quality/safety check. Regenerating...")
                    img_path.unlink(missing_ok=True)

            if callback:
                callback(idx + 1, total_scenes, f"Generating visual scene {idx + 1}/{total_scenes}: {prompt[:45]}...")
            self.generate_scene_image(prompt, img_path, aspect_ratio=aspect_ratio, width=width, height=height)
            image_paths.append(img_path)

        return image_paths
