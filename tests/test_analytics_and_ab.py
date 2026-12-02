import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from growth.analytics_feedback import record_video_metrics
from generator.ab_tester import build_ab_variants, select_winning_variant


def test_record_video_metrics(tmp_path):
    mfile = tmp_path / "metrics.json"
    record_video_metrics(mfile, "v1", "Stoic Morning", "Stoicism", 1200, 6.5, 72.0)
    res = record_video_metrics(mfile, "v2", "Focus Sprint", "Deep Work", 2500, 8.0, 80.0)
    assert res["top_topics"][0] == "Deep Work"
    assert len(res["videos"]) == 2


def test_ab_variants_and_winner():
    variants = build_ab_variants("Morning Discipline")
    assert len(variants) == 3
    variants[1]["ctr"] = 9.2
    variants[0]["ctr"] = 5.1
    winner = select_winning_variant(variants)
    assert winner["variant"] == "B"
