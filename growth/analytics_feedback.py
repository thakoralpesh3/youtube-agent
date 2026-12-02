"""YouTube Analytics Feedback Loop: ingests CTR/retention metrics to tune hooks and topics."""

import json
from pathlib import Path
from typing import Dict, Any, List


def record_video_metrics(
    metrics_file: Path,
    video_id: str,
    title: str,
    topic: str,
    views: int,
    ctr_percent: float,
    avg_retention_percent: float,
) -> Dict[str, Any]:
    """Records video performance metrics and recomputes top-performing topics."""
    data: Dict[str, Any] = {"videos": [], "top_topics": []}
    if metrics_file.exists():
        try:
            data = json.loads(metrics_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    videos: List[Dict[str, Any]] = [v for v in data.get("videos", []) if v.get("video_id") != video_id]
    score = round((ctr_percent * 0.4) + (avg_retention_percent * 0.6), 2)
    videos.append({
        "video_id": video_id,
        "title": title,
        "topic": topic,
        "views": views,
        "ctr_percent": ctr_percent,
        "avg_retention_percent": avg_retention_percent,
        "performance_score": score,
    })
    videos.sort(key=lambda v: v["performance_score"], reverse=True)

    data["videos"] = videos
    data["top_topics"] = [v["topic"] for v in videos[:5]]
    metrics_file.parent.mkdir(parents=True, exist_ok=True)
    metrics_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data
