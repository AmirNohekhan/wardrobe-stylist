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

# Each slot only accepts IDs from these categories (enforced by the JSON schema),
# so a small model cannot put sneakers in "socks" or invent IDs.
SLOTS = [
    # key, label, categories, required, extra test
    ("outerwear", "Outerwear", ["Outerwear"], False, lambda it: "vest" not in (it.get("subcategory") or "").lower()),
    ("layer", "Layer", ["Blazer / Sport coat", "Knitwear", "Suit", "Outerwear"], False,
     lambda it: it["category"] != "Outerwear" or "vest" in (it.get("subcategory") or "").lower()),
    ("top", "Top", ["Shirt", "T-shirt / Polo"], True, None),
    ("bottom", "Bottoms", ["Trousers", "Jeans", "Shorts"], True, None),
    ("shoes", "Shoes", ["Shoes"], True, None),
    ("belt", "Belt", ["Belt"], False, None),
    ("socks", "Socks", ["Socks"], False, None),
    ("tie", "Tie", ["Tie"], False, None),
    ("accessory", "Accessory", ["Watch", "Bag", "Hat / Scarf / Gloves", "Pocket square"], False, None),
]


def _temperature_f(weather):
    """Read a temperature like '40 F', '38°F', '5C' or '75 degrees' from the weather text."""
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:°|deg(?:rees)?)?\s*([cCfF])?\b", weather or "")
    if not m:
        return None
    t = float(m.group(1))
    return t * 9 / 5 + 32 if (m.group(2) or "").lower() == "c" else t


def _slot_items(items, temp_f=None):
    out = {}
    cold = temp_f is not None and temp_f <= 55
    hot = temp_f is not None and temp_f >= 78
    for key, label, cats, required, test in SLOTS:
        if hot and key in ("outerwear", "layer"):
            continue
        ids = [it["id"] for it in items if it["category"] in cats and (test is None or test(it))]
        if ids:
            out[key] = (label, required or (cold and key == "outerwear"), ids)
    return out


def _outfit_schema(slot_items, all_ids):
    props = {}
    for key, (label, required, ids) in slot_items.items():
        props[key] = {
            "type": "object",
            "properties": {
                "item_id": {"type": "integer", "enum": ids if required else [0] + ids},
                "why": {"type": "string", "maxLength": 140},
            },
            "required": ["item_id", "why"],
        }
    props["summary"] = {"type": "string", "maxLength": 300}
    props["styling_tips"] = {"type": "array", "items": {"type": "string", "maxLength": 160},
                             "minItems": 2, "maxItems": 4}
    props["swaps"] = {
        "type": "array", "maxItems": 3,
        "items": {"type": "object", "properties": {
            "slot": {"type": "string", "enum": list(slot_items)},
            "item_id": {"type": "integer", "enum": all_ids},
            "when": {"type": "string", "maxLength": 120}},
            "required": ["slot", "item_id", "when"]},
    }
    props["missing_items"] = {
        "type": "array", "maxItems": 3,
        "items": {"type": "object", "properties": {
            "item": {"type": "string", "maxLength": 80}, "why": {"type": "string", "maxLength": 140}},
            "required": ["item", "why"]},
    }
    return {"type": "object", "properties": props, "required": list(props)}


STYLIST_SYSTEM = """You are a personal stylist. You dress one client using ONLY the clothes in his wardrobe.
The wardrobe is grouped by slot. Each line: #ID | category | name | color | pattern | material | fit |
formality (F1 athletic/lounge, F2 casual, F3 smart casual, F4 business, F5 formal) | seasons (Sp Su Fa Wi) |
condition if not Good | short note.

Client profile:
{profile}

How to answer:
- Fill each slot with the #ID of ONE item from that slot's group. Use 0 for an optional slot you leave empty
  (for example no outerwear in warm weather, no layer, or a slot whose group does not fit the occasion).
- Pick items that suit the occasion's formality, the weather and the season, and that go together in color.
  Most items in one outfit should be within one formality level of each other.
- For cold weather pick a real coat or warm jacket; keep technical/ski gear (F1-F2 shells, hiking items) for outdoor activities.
- "why": one short sentence. "summary": one or two sentences to the client describing the look. Do not explain your reasoning.
- styling_tips: 2-4 concrete tips (tucking, cuffs, belt/shoe match, layering), using his fit notes.
- swaps: up to 3 alternatives, each for one slot, using an ID from that same slot's group.
- missing_items: things he does not own that would improve this outfit (e.g. belt, knit, socks). Empty if none.
- Avoid repeating a recently worn outfit when another good option exists. Write plainly."""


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


def _wardrobe_text(items, slot_items=None):
    if not slot_items:
        return "\n".join(compact_line(it) for it in items)
    by_id = {it["id"]: it for it in items}
    blocks = []
    for key, (label, required, ids) in slot_items.items():
        head = f"[{key}] {label}" + ("" if required else " (optional, 0 = none)")
        blocks.append(head + "\n" + "\n".join(compact_line(by_id[i]) for i in ids))
    return "\n\n".join(blocks)


def _history_text(history, items_by_id):
    lines = []
    for h in history:
        names = [items_by_id[i]["name"] for i in h["item_ids"] if i in items_by_id]
        lines.append(f"{h['worn_on']} ({h['occasion']}): " + ", ".join(names))
    return "\n".join(lines) or "none"


def _to_outfit(data, slot_items):
    """Convert slot answers into the list format the app shows."""
    outfit, chosen = [], {}
    for key, (label, required, ids) in slot_items.items():
        ans = data.get(key) or {}
        iid = ans.get("item_id")
        if iid in ids:
            outfit.append({"item_id": iid, "role": label, "why": ans.get("why", "")})
            chosen[key] = iid
    swaps = []
    for w in data.get("swaps", []):
        slot = w.get("slot")
        if slot in slot_items and w.get("item_id") in slot_items[slot][2] and slot in chosen \
                and w["item_id"] != chosen[slot]:
            swaps.append({"item_id": w["item_id"], "instead_of_item_id": chosen[slot], "when": w.get("when", "")})
    return {
        "summary": data.get("summary", ""),
        "outfit": outfit,
        "styling_tips": data.get("styling_tips", []),
        "swaps": swaps,
        "missing_items": data.get("missing_items", []),
        "invalid_ids": [],
    }


def recommend_outfit(s, items, history, occasion, dress_code, weather, notes, avoid_ids=()):
    items_by_id = {it["id"]: it for it in items}
    temp_f = _temperature_f(weather)
    slot_items = _slot_items(items, temp_f)
    schema = _outfit_schema(slot_items, sorted(items_by_id))
    request = (
        f"Occasion: {occasion}\nDress code: {dress_code}\nWeather: {weather or 'not given'}\n"
        f"Extra notes: {notes or 'none'}\n"
    )
    if temp_f is not None and temp_f <= 55:
        request += "It is cold: choose a warm coat or jacket that suits the occasion's formality.\n"
    if avoid_ids:
        request += ("Give a DIFFERENT outfit from the last suggestion; avoid these IDs where reasonable: "
                    + ", ".join(f"#{i}" for i in avoid_ids) + "\n")
    messages = [
        {"role": "system", "content": STYLIST_SYSTEM.format(profile=s["profile"])},
        {"role": "user", "content": (
            f"WARDROBE:\n{_wardrobe_text(items, slot_items)}\n\n"
            f"RECENTLY WORN:\n{_history_text(history, items_by_id)}\n\n{request}")},
    ]
    data = _chat(s, s["text_model"], messages, schema, temperature=0.6)
    return _to_outfit(data, slot_items)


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
