"""User settings and style profile, stored in data/settings.json."""
import json

from db import DATA_DIR

SETTINGS_PATH = DATA_DIR / "settings.json"

DEFAULTS = {
    "ollama_host": "http://localhost:11434",
    "vision_model": "qwen2.5vl:7b",
    "text_model": "qwen3:8b",
    "num_ctx": 16384,
    "auto_tag": True,
    "use_gpu": True,
    "profile": (
        "Style: old money / quiet classic. Navy, grey, camel, olive, cream, brown leather. "
        "Natural fabrics (wool, flannel, oxford cloth, cashmere, suede). No loud logos.\n"
        "Budget for new purchases: brands priced at or below Barbour "
        "(e.g. J.Crew, Spier & Mackay, Charles Tyrwhitt, Brooks Brothers on sale, Meermin, Allen Edmonds on sale).\n"
        "Fit: jackets often run big on me (Barbour is big even in XS). Sleeves usually run too long, "
        "so prefer brands that sell by sleeve length, or plan on tailoring.\n"
        "Climate: Maryland (cold winters, hot humid summers).\n"
        "Work: senior/lead data scientist; office dress is usually business casual."
    ),
}


def load_settings():
    s = dict(DEFAULTS)
    if SETTINGS_PATH.exists():
        try:
            s.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig")))
        except json.JSONDecodeError:
            pass
    return s


def save_settings(s):
    DATA_DIR.mkdir(exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(s, indent=2), encoding="utf-8")
