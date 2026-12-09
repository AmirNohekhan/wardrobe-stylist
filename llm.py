"""Calls to a local Ollama server: photo auto-tagging, outfit recommendations, gap analysis.

Small local models are unreliable at tool calling, so the whole inventory is sent as
compact text and the model must answer in a fixed JSON schema (Ollama structured output).
Item IDs in every answer are checked against the real inventory.
"""
import json
import re

from ollama import Client

from db import CATEGORIES, SEASONS


class LLMError(Exception):
    pass


def _client(s):
    return Client(host=s["ollama_host"])


def _parse_json(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise LLMError("The model did not return valid JSON. Try again or use a larger model.")


def _chat(s, model, messages, schema, temperature=0.5):
    c = _client(s)
    kwargs = dict(
        model=model,
        messages=messages,
        format=schema,
        options={"temperature": temperature, "num_ctx": int(s["num_ctx"])},
    )
    if not s.get("use_gpu", True):
        kwargs["options"]["num_gpu"] = 0  # run on the CPU only

    try:
        # Turn off "thinking" for models that have it (qwen3 etc.); it slows answers down.
        resp = c.chat(think=False, **kwargs)
    except Exception as e:  # model without a thinking mode rejects the flag
        if "think" in str(e).lower():
            resp = c.chat(**kwargs)
        else:
            raise LLMError(f"Ollama error: {e}") from e
    return _parse_json(resp.message.content)


def check_connection(s):
    """Return (ok, message)."""
    try:
        names = {m.model for m in _client(s).list().models}
    except Exception as e:
        return False, f"Cannot reach Ollama at {s['ollama_host']}: {e}"
    missing = [m for m in (s["vision_model"], s["text_model"]) if m not in names
               and f"{m}:latest" not in names]
    if missing:
        return False, ("Ollama is running, but these models are not downloaded: "
                       + ", ".join(missing) + ". Run `ollama pull <name>` in PowerShell.")
    return True, "Connected. Both models are available."


# ---------------------------------------------------------------- tagging

TAG_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
        "subcategory": {"type": "string"},
        "primary_color": {"type": "string"},
        "secondary_color": {"type": "string"},
        "pattern": {"type": "string"},
        "material_guess": {"type": "string"},
        "brand_if_visible": {"type": "string"},
        "formality": {"type": "integer", "minimum": 1, "maximum": 5},
        "seasons": {"type": "array", "items": {"type": "string", "enum": SEASONS}},
        "style_notes": {"type": "string"},
    },
    "required": ["name", "category", "subcategory", "primary_color", "pattern",
                 "material_guess", "formality", "seasons"],
}

TAG_PROMPT = """You catalog menswear from photos. Describe the single main garment or accessory.
- name: short descriptive name, e.g. "Navy hopsack blazer", "Light blue oxford button-down".
- subcategory: specific type, e.g. "quilted jacket", "penny loafer", "crewneck sweater".
- colors: plain names a tailor would use (navy, charcoal, camel, olive, ecru...). secondary_color empty if none.
- pattern: solid, herringbone, houndstooth, glen check, stripe, gingham, tartan, cable knit, etc.
- material_guess: best guess from texture (wool flannel, cotton oxford, waxed cotton, suede...).
- brand_if_visible: only if a label or logo is readable, else empty.
- formality: 1 = gym/lounge, 2 = casual weekend, 3 = smart casual, 4 = business casual/office, 5 = suit and tie/formal.
- seasons: when it is comfortable to wear.
- style_notes: one short line on how it is typically worn."""


def tag_photo(s, image_bytes: bytes):
    data = _chat(
        s, s["vision_model"],
        [{"role": "user", "content": TAG_PROMPT, "images": [image_bytes]}],
        TAG_SCHEMA, temperature=0.2,
    )
    if data.get("category") not in CATEGORIES:
        data["category"] = "Other"
    data["seasons"] = [x for x in data.get("seasons", []) if x in SEASONS]
    try:
        data["formality"] = max(1, min(5, int(data.get("formality") or 3)))
    except (TypeError, ValueError):
        data["formality"] = 3
    return data


# ---------------------------------------------------------------- outfits

OUTFIT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "outfit": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer"},
                    "role": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["item_id", "role", "why"],
            },
        },
        "styling_tips": {"type": "array", "items": {"type": "string"}},
        "swaps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer"},
                    "instead_of_item_id": {"type": "integer"},
                    "when": {"type": "string"},
                },
                "required": ["item_id", "instead_of_item_id", "when"],
            },
        },
        "missing_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"item": {"type": "string"}, "why": {"type": "string"}},
                "required": ["item", "why"],
            },
        },
    },
    "required": ["summary", "outfit", "styling_tips", "swaps", "missing_items"],
}

STYLIST_SYSTEM = """You are a personal stylist with deep knowledge of classic menswear.
You dress one client using ONLY the clothes in his wardrobe list. Each wardrobe line starts with #ID,
then category, name, color, pattern, material, fit, formality (F1 lounge/athletic ... F5 formal),
seasons (Sp, Su, Fa, Wi), condition if not Good, and a short note.

Client profile:
{profile}

Rules:
- Build a complete head-to-toe outfit: outerwear if the weather calls for it, jacket/knit layer if appropriate,
  shirt or top, trousers, belt (match leather to shoes), socks, shoes, and accessories (tie, watch, bag, scarf) when they fit the occasion.
- Every item_id in "outfit" and "swaps" MUST be an ID from the wardrobe list. Never invent items or IDs.
- If the occasion needs something he does not own, leave it out of "outfit" and list it in "missing_items"
  with a short reason. Keep missing_items empty if nothing important is missing.
- "role" is the slot (e.g. "outerwear", "shirt", "shoes"). "why" is one short sentence.
- styling_tips: 2 to 5 concrete tips (tucking, sleeve and cuff length, tie knot, shoe/belt matching, rolling sleeves, etc.),
  taking his fit notes into account.
- swaps: up to 3 alternatives from his wardrobe for a different mood or weather.
- Respect weather and formality. Avoid repeating the exact outfits listed as recently worn when another good option exists.
- Write plainly. No hype."""


SEASON_ABBR = {"Spring": "Sp", "Summer": "Su", "Fall": "Fa", "Winter": "Wi"}


def compact_line(it):
    """Short one-line description so the whole wardrobe fits in the model's context window.
    Keeps every item; drops the long pairing notes, keeping only their first sentence."""
    seasons = ",".join(SEASON_ABBR.get(x.strip(), x.strip())
                       for x in (it.get("seasons") or "").split(",") if x.strip())
    note = (it.get("notes") or "").split(". ")[0].strip()
    if len(note) > 90:
        note = note[:87] + "..."
    parts = [
        f"#{it['id']}", it.get("category") or "", it.get("name") or "",
        it.get("primary_color") or "",
        it.get("pattern") if it.get("pattern") and not str(it["pattern"]).startswith("solid") else "",
        (it.get("material") or "").split("(")[0].strip(),
        it.get("fit") or "",
        f"F{it['formality']}" if it.get("formality") else "",
        seasons,
        it["condition"] if it.get("condition") not in (None, "", "Good") else "",
        note,
    ]
    return " | ".join(p for p in parts if p)


def _wardrobe_text(items):
    return "\n".join(compact_line(it) for it in items)


def _history_text(history, items_by_id):
    lines = []
    for h in history:
        names = [items_by_id[i]["name"] for i in h["item_ids"] if i in items_by_id]
        lines.append(f"{h['worn_on']} ({h['occasion']}): " + ", ".join(names))
    return "\n".join(lines) or "none"


def _validate_outfit(data, valid_ids):
    bad = []
    outfit = []
    for o in data.get("outfit", []):
        if o.get("item_id") in valid_ids:
            outfit.append(o)
        else:
            bad.append(o.get("item_id"))
    data["outfit"] = outfit
    data["swaps"] = [w for w in data.get("swaps", [])
                     if w.get("item_id") in valid_ids and w.get("instead_of_item_id") in valid_ids]
    return data, bad


def recommend_outfit(s, items, history, occasion, dress_code, weather, notes, avoid_ids=()):
    valid_ids = {it["id"] for it in items}
    items_by_id = {it["id"]: it for it in items}
    request = (
        f"Occasion: {occasion}\nDress code: {dress_code}\nWeather: {weather or 'not given'}\n"
        f"Extra notes: {notes or 'none'}\n"
    )
    if avoid_ids:
        request += ("Give a DIFFERENT outfit from the last suggestion; avoid these IDs where reasonable: "
                    + ", ".join(f"#{i}" for i in avoid_ids) + "\n")
    messages = [
        {"role": "system", "content": STYLIST_SYSTEM.format(profile=s["profile"])},
        {"role": "user", "content": (
            f"WARDROBE:\n{_wardrobe_text(items)}\n\n"
            f"RECENTLY WORN:\n{_history_text(history, items_by_id)}\n\n{request}")},
    ]
    data = _chat(s, s["text_model"], messages, OUTFIT_SCHEMA, temperature=0.6)
    data, bad = _validate_outfit(data, valid_ids)
    if bad or not data["outfit"]:
        # one correction round
        messages += [
            {"role": "assistant", "content": json.dumps(data)},
            {"role": "user", "content": (
                f"These IDs do not exist: {bad}. Use only IDs from the WARDROBE list and answer again.")},
        ]
        data = _chat(s, s["text_model"], messages, OUTFIT_SCHEMA, temperature=0.3)
        data, bad = _validate_outfit(data, valid_ids)
    data["invalid_ids"] = bad
    return data


# ---------------------------------------------------------------- gaps

GAP_SCHEMA = {
    "type": "object",
    "properties": {
        "wardrobe_summary": {"type": "string"},
        "gaps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item": {"type": "string"},
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "why": {"type": "string"},
                    "what_to_look_for": {"type": "string"},
                    "example_brands": {"type": "array", "items": {"type": "string"}},
                    "pairs_with_item_ids": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["item", "priority", "why", "what_to_look_for",
                             "example_brands", "pairs_with_item_ids"],
            },
        },
        "overrepresented": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["wardrobe_summary", "gaps", "overrepresented"],
}

GAP_SYSTEM = """You are a personal stylist auditing a client's wardrobe (each line starts with #ID).

Client profile:
{profile}

Compare the wardrobe with a well-rounded classic wardrobe for this client's style, climate and life
(work, interviews, weekends, dinners, travel, weddings). Identify what is missing or worn out.
- gaps: 4 to 10 items, most useful first. A gap is a specific item ("mid-grey wool flannel trousers"),
  not a category. Note what to look for (fabric, cut, color, and fit advice tied to his fit notes)
  and 2-3 example brands within his budget.
- pairs_with_item_ids: IDs of items he already owns that the new piece would work with. Only real IDs.
- Do not list things he already owns in good condition.
- overrepresented: categories or colors he has more of than he needs (may be empty).
Write plainly."""


def gap_analysis(s, items, focus):
    valid_ids = {it["id"] for it in items}
    messages = [
        {"role": "system", "content": GAP_SYSTEM.format(profile=s["profile"])},
        {"role": "user", "content": (
            f"WARDROBE:\n{_wardrobe_text(items) or '(empty)'}\n\n"
            f"Focus for this review: {focus or 'overall wardrobe'}")},
    ]
    data = _chat(s, s["text_model"], messages, GAP_SCHEMA, temperature=0.4)
    for g in data.get("gaps", []):
        g["pairs_with_item_ids"] = [i for i in g.get("pairs_with_item_ids", []) if i in valid_ids]
    order = {"high": 0, "medium": 1, "low": 2}
    data["gaps"] = sorted(data.get("gaps", []), key=lambda g: order.get(g.get("priority"), 3))
    return data
