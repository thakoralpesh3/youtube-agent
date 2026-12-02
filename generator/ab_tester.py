"""A/B Title & Thumbnail Variant Generator and Winner Selector."""

from typing import Dict, Any, List


def build_ab_variants(base_title: str, hook_style: str = "curiosity") -> List[Dict[str, Any]]:
    """Builds 2-3 title/thumbnail test variants from a base title."""
    clean = base_title.strip()
    return [
        {"variant": "A", "title": clean, "thumbnail_badge": "ORIGINAL", "ctr": 0.0},
        {"variant": "B", "title": f"Why {clean}?" if not clean.endswith("?") else clean, "thumbnail_badge": hook_style.upper(), "ctr": 0.0},
        {"variant": "C", "title": f"The Truth About {clean}", "thumbnail_badge": "BOLD_TEXT", "ctr": 0.0},
    ]


def select_winning_variant(variants: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Returns the variant with the highest observed CTR."""
    if not variants:
        raise ValueError("variants list must not be empty")
    return max(variants, key=lambda v: float(v.get("ctr", 0.0)))
