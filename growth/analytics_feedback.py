"""YouTube Analytics Feedback Loop: ingests CTR/retention/VVSA/APV metrics to tune hooks, archetypes, and topics."""

import datetime
import json
from pathlib import Path
from typing import Dict, Any, List, Optional


def _compute_performance_score(
    ctr_percent: float,
    avg_retention_percent: float,
    vvsa_percent: Optional[float] = None,
    apv_percent: Optional[float] = None,
    content_format: str = "shorts",
) -> float:
    """
    Computes composite performance score.
    - When neither vvsa_percent nor apv_percent is supplied, preserves the legacy
      40% CTR / 60% retention weighting for full backward compatibility.
    - When 2026 Shorts/long-form satisfaction signals (VVSA / APV) are supplied,
      weights them appropriately for the content format.
    """
    ctr = float(ctr_percent or 0.0)
    ret = float(avg_retention_percent or 0.0)

    if vvsa_percent is None and apv_percent is None:
        return round((ctr * 0.4) + (ret * 0.6), 2)

    fmt = str(content_format or "shorts").lower().strip()
    if fmt in ("short", "shorts"):
        vvsa = float(vvsa_percent) if vvsa_percent is not None else ret
        apv = float(apv_percent) if apv_percent is not None else ret
        if vvsa_percent is not None:
            return round((vvsa * 0.40) + (apv * 0.45) + (ctr * 0.15), 2)
        return round((apv * 0.65) + (ctr * 0.35), 2)

    # Long-form: retention/APV drives satisfaction-weighted watch time alongside honest CTR
    long_ret = float(apv_percent) if apv_percent is not None else ret
    return round((ctr * 0.35) + (long_ret * 0.65), 2)


def _compute_top_archetypes(videos: List[Dict[str, Any]], limit: int = 3) -> List[str]:
    """Ranks non-empty hook/narrative archetypes by mean performance score descending."""
    buckets: Dict[str, List[float]] = {}
    for v in videos:
        arch = str(v.get("archetype") or "").strip()
        if arch:
            buckets.setdefault(arch, []).append(float(v.get("performance_score", 0.0)))
    ranked = sorted(
        buckets.items(),
        key=lambda kv: (sum(kv[1]) / max(len(kv[1]), 1), len(kv[1])),
        reverse=True,
    )
    return [arch for arch, _ in ranked[:limit]]


def _dedupe_top_topics(videos: List[Dict[str, Any]], limit: int = 5) -> List[str]:
    """Extracts unique top-performing topics preserving rank order."""
    seen = set()
    topics: List[str] = []
    for v in videos:
        topic = str(v.get("topic") or "").strip()
        key = topic.lower()
        if topic and key not in seen:
            seen.add(key)
            topics.append(topic)
        if len(topics) >= limit:
            break
    return topics


def record_video_metrics(
    metrics_file: Path,
    video_id: str,
    title: str,
    topic: str,
    views: int,
    ctr_percent: float,
    avg_retention_percent: float,
    *,
    vvsa_percent: Optional[float] = None,
    apv_percent: Optional[float] = None,
    engaged_views: Optional[int] = None,
    content_format: str = "shorts",
    archetype: Optional[str] = None,
) -> Dict[str, Any]:
    """Records video performance metrics and recomputes top-performing topics and archetypes."""
    data: Dict[str, Any] = {"videos": [], "top_topics": [], "top_archetypes": []}
    if metrics_file.exists():
        try:
            loaded = json.loads(metrics_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            pass

    videos: List[Dict[str, Any]] = [
        v for v in data.get("videos", []) if v.get("video_id") != video_id
    ]
    score = _compute_performance_score(
        ctr_percent=ctr_percent,
        avg_retention_percent=avg_retention_percent,
        vvsa_percent=vvsa_percent,
        apv_percent=apv_percent,
        content_format=content_format,
    )

    entry: Dict[str, Any] = {
        "video_id": video_id,
        "title": title,
        "topic": topic,
        "views": views,
        "ctr_percent": ctr_percent,
        "avg_retention_percent": avg_retention_percent,
        "performance_score": score,
        "content_format": content_format,
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    if vvsa_percent is not None:
        entry["vvsa_percent"] = float(vvsa_percent)
    if apv_percent is not None:
        entry["apv_percent"] = float(apv_percent)
    if engaged_views is not None:
        entry["engaged_views"] = int(engaged_views)
    if archetype:
        entry["archetype"] = str(archetype).strip()

    videos.append(entry)
    videos.sort(key=lambda v: float(v.get("performance_score", 0.0)), reverse=True)

    data["videos"] = videos
    data["top_topics"] = _dedupe_top_topics(videos, limit=5)
    data["top_archetypes"] = _compute_top_archetypes(videos, limit=3)

    metrics_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = metrics_file.with_suffix(".tmp")
    tmp_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_file.replace(metrics_file)
    return data


def get_top_archetypes(metrics_file: Path, limit: int = 3) -> List[str]:
    """Returns the highest-scoring hook/narrative archetypes recorded so far."""
    if not metrics_file or not metrics_file.exists():
        return []
    try:
        data = json.loads(metrics_file.read_text(encoding="utf-8"))
        videos = data.get("videos", []) if isinstance(data, dict) else []
        return _compute_top_archetypes(videos, limit=limit)
    except Exception:
        return []


def load_feedback_summary(metrics_file: Path) -> Dict[str, Any]:
    """Loads an aggregate summary of recorded analytics feedback without crashing on empty/missing files."""
    empty: Dict[str, Any] = {
        "total_recorded": 0,
        "videos": [],
        "top_topics": [],
        "top_archetypes": [],
        "avg_ctr_percent": 0.0,
        "avg_retention_percent": 0.0,
        "avg_vvsa_percent": None,
        "avg_apv_percent": None,
        "total_engaged_views": 0,
    }
    if not metrics_file or not metrics_file.exists():
        return empty
    try:
        data = json.loads(metrics_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty
    except Exception:
        return empty

    videos = data.get("videos", [])
    if not isinstance(videos, list) or not videos:
        return empty

    ctrs = [float(v["ctr_percent"]) for v in videos if v.get("ctr_percent") is not None]
    rets = [float(v["avg_retention_percent"]) for v in videos if v.get("avg_retention_percent") is not None]
    vvsas = [float(v["vvsa_percent"]) for v in videos if v.get("vvsa_percent") is not None]
    apvs = [float(v["apv_percent"]) for v in videos if v.get("apv_percent") is not None]
    engaged_total = sum(int(v.get("engaged_views") or 0) for v in videos)

    return {
        "total_recorded": len(videos),
        "videos": videos,
        "top_topics": _dedupe_top_topics(videos, limit=5),
        "top_archetypes": _compute_top_archetypes(videos, limit=3),
        "avg_ctr_percent": round(sum(ctrs) / len(ctrs), 2) if ctrs else 0.0,
        "avg_retention_percent": round(sum(rets) / len(rets), 2) if rets else 0.0,
        "avg_vvsa_percent": round(sum(vvsas) / len(vvsas), 2) if vvsas else None,
        "avg_apv_percent": round(sum(apvs) / len(apvs), 2) if apvs else None,
        "total_engaged_views": engaged_total,
    }

