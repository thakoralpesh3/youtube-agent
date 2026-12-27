#!/usr/bin/env python3
"""
autoshort_pipeline.py - Autonomous CLI runner for creating high-retention faceless Shorts.

Usage:
    python3 autoshort_pipeline.py --topic "The Dopamine Reset Protocol"
    python3 autoshort_pipeline.py --topic "Stoic Mindset" --lang hi --dry-run
    python3 autoshort_pipeline.py --topic "Stoic Mindset" --trilingual
    python3 autoshort_pipeline.py --dry-run
"""

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

# Setup root path to import core agent modules
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))

# Switch to .venv python if running directly with system python
if sys.prefix == sys.base_prefix:
    _venv_py = REPO_ROOT / ".venv" / "bin" / "python3"
    if _venv_py.exists():
        os.execv(str(_venv_py), [str(_venv_py)] + sys.argv)

import config
from rich.console import Console
from rich.panel import Panel

console = Console()


def _run_localized_single_short(agent, lang_code: str, topic: str, dry_run: bool, platform: str) -> dict:
    """Runs a single-language Hindi or Gujarati Short without modifying agent.run()."""
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = config.OUTPUT_DIR / f"run_{lang_code}_{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    package = agent.script_gen.generate_trilingual_script(specific_topic=topic or None)
    lang_pkg = package.hindi if lang_code == "hi" else package.gujarati

    pkg_file = run_dir / "package.json"
    pkg_file.write_text(json.dumps(package.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")

    scenes_dict = [s.model_dump() for s in lang_pkg.scenes]
    audios = agent.audio_gen.generate_scene_audios(
        scenes_dict,
        run_dir,
        lang=lang_code,
        subfolder=f"audio_{lang_code}",
        orientation="portrait",
    )

    visual_scenes = [s.model_dump() for s in package.english.scenes]
    image_paths = agent.image_gen.generate_all_scenes(visual_scenes, run_dir)
    for i, sc in enumerate(audios):
        if image_paths:
            sc["image_path"] = image_paths[min(i, len(image_paths) - 1)]

    music_files = list(config.MUSIC_DIR.glob("*.mp3")) + list(config.MUSIC_DIR.glob("*.wav"))
    bg_music = music_files[0] if music_files else None

    out_video = run_dir / f"final_short_{lang_code}.mp4"
    agent.video_assembler.assemble_video(
        scene_data=audios,
        output_video_path=out_video,
        background_music_path=bg_music,
        lang=lang_code,
    )

    upload_result = {"status": "DRY_RUN", "video_path": str(out_video.resolve())}
    if not dry_run and platform in ("youtube", "all") and agent.uploader.auth.is_token_valid():
        pinned = getattr(lang_pkg, "pinned_comment", None)
        upload_kwargs = {
            "video_path": out_video,
            "title": lang_pkg.title,
            "description": f"{lang_pkg.description}\n\n{lang_pkg.hashtags}",
            "tags": lang_pkg.tags,
            "category_id": config.DEFAULT_CATEGORY_ID,
            "default_language": lang_code,
            "default_audio_language": lang_code,
            "made_for_kids": bool(getattr(config, "YOUTUBE_MADE_FOR_KIDS", False)),
            "contains_synthetic_media": bool(getattr(config, "YOUTUBE_CONTAINS_SYNTHETIC_MEDIA", False)),
            "has_paid_product_placement": bool(getattr(config, "YOUTUBE_HAS_PAID_PRODUCT_PLACEMENT", False)),
            "license_type": str(getattr(config, "YOUTUBE_LICENSE", "youtube")),
            "embeddable": bool(getattr(config, "YOUTUBE_EMBEDDABLE", True)),
            "public_stats_viewable": bool(getattr(config, "YOUTUBE_PUBLIC_STATS_VIEWABLE", True)),
            "is_short": True,
        }
        if pinned:
            upload_kwargs["pinned_comment"] = pinned
        try:
            from agent import _build_combined_srt
            srt_file = _build_combined_srt(audios, run_dir / f"captions_{lang_code}.srt")
            if srt_file:
                upload_kwargs["srt_path"] = srt_file
        except Exception:
            pass
        upload_result = agent.uploader.upload_video(**upload_kwargs)

    summary = {
        "timestamp": timestamp,
        "language": lang_code,
        "topic": package.topic,
        "title": lang_pkg.title,
        "video_path": str(out_video.resolve()),
        "youtube": {lang_code: upload_result},
        "status": upload_result.get("status", "SUCCESS"),
        "dry_run": dry_run,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def run_pipeline():
    parser = argparse.ArgumentParser(description="AutoShort Autonomous Video Creation Pipeline")
    parser.add_argument("--topic", type=str, default="", help="Custom topic or theme")
    parser.add_argument("--lang", type=str, choices=["en", "hi", "gu"], default="en", help="Language for single short")
    parser.add_argument("--trilingual", action="store_true", help="Generate 3 synchronized shorts in EN, HI, GU")
    parser.add_argument("--dry-run", action="store_true", help="Generate media locally without live publishing")
    parser.add_argument("--platform", type=str, choices=["youtube", "social", "all"], default="youtube", help="Target publishing platform")
    parser.add_argument("--content-type", type=str, choices=["shorts", "both", "videos"], default="shorts", help="Type of content to generate")
    args = parser.parse_args()

    console.print(Panel.fit(
        "[bold cyan]⚡ AUTOSHORT AUTONOMOUS PIPELINE[/bold cyan]\n"
        f"[dim]Topic: {args.topic or 'Autonomous Selection'} | Mode: {'Trilingual (EN, HI, GU)' if args.trilingual else args.lang.upper()} | Platform: {args.platform}[/dim]",
        border_style="cyan"
    ))

    from agent import YouTubeAgent
    agent = YouTubeAgent()

    if args.trilingual:
        console.print("\n[bold yellow]🚀 Initiating Trilingual Faceless Shorts Pipeline (EN, HI, GU)...[/bold yellow]")
        result = agent.run_trilingual(
            topic=args.topic if args.topic else None,
            dry_run=args.dry_run,
            target_platform=args.platform,
            content_type=args.content_type,
            force=True,
            resume=True
        )
    elif args.lang in ("hi", "gu"):
        console.print(f"\n[bold yellow]🚀 Initiating Localized Faceless Short Pipeline ({args.lang.upper()})...[/bold yellow]")
        result = _run_localized_single_short(
            agent=agent,
            lang_code=args.lang,
            topic=args.topic,
            dry_run=args.dry_run,
            platform=args.platform,
        )
    else:
        console.print(f"\n[bold yellow]🚀 Initiating Faceless Short Pipeline ({args.lang.upper()})...[/bold yellow]")
        result = agent.run(
            topic=args.topic if args.topic else None,
            dry_run=args.dry_run,
            content_type="shorts",
            resume=True
        )

    console.print("\n" + "=" * 65)
    status = result.get("status", "SUCCESS") if isinstance(result, dict) else "COMPLETE"
    console.print(f"🎉 [bold green]AUTOSHORT EXECUTION COMPLETE![/bold green] Status: [bold cyan]{status}[/bold cyan]")
    console.print("=" * 65)


if __name__ == "__main__":
    run_pipeline()
