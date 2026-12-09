"""Wardrobe Stylist: local Streamlit app.  Run with:  streamlit run app.py"""
import io
import uuid

import pandas as pd
import streamlit as st
from PIL import Image, ImageOps

import db
import llm
from settings import load_settings, save_settings

try:  # iPhone HEIC photos
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

st.set_page_config(page_title="Wardrobe Stylist", page_icon="👔", layout="wide")
db.init_db()
S = load_settings()

FIT_OPTIONS = ["", "Slim", "Tailored", "Regular / classic", "Relaxed", "Oversized"]
DRESS_CODES = ["Let the stylist decide", "Casual", "Smart casual", "Business casual",
               "Business formal (suit)", "Cocktail", "Black tie"]


# ----------------------------------------------------------------- helpers

def save_photo(uploaded) -> str:
    """Fix rotation, shrink to 1280px, save as JPEG. Returns path relative to app folder."""
    img = Image.open(uploaded)
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((1280, 1280))
    rel = f"data/photos/{uuid.uuid4().hex}.jpg"
    img.save(db.BASE_DIR / rel, "JPEG", quality=88)
    return rel


def photo_bytes_for_llm(rel_path: str) -> bytes:
    img = Image.open(db.BASE_DIR / rel_path)
    img.thumbnail((768, 768))  # smaller image = much faster on a laptop
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def show_photo(item, width="stretch"):
    if item.get("photo") and (db.BASE_DIR / item["photo"]).exists():
        st.image(str(db.BASE_DIR / item["photo"]), width=width)
    else:
        st.caption("(no photo)")


# Head-to-toe order for the outfit board
BOARD_ORDER = {
    "Hat / Scarf / Gloves": 0, "Outerwear": 1, "Suit": 2, "Blazer / Sport coat": 2,
    "Knitwear": 3, "Shirt": 4, "T-shirt / Polo": 4, "Tie": 5, "Pocket square": 5,
    "Watch": 6, "Bag": 6, "Belt": 7, "Trousers": 8, "Jeans": 8, "Shorts": 8,
    "Socks": 9, "Shoes": 10, "Other": 6,
}


def outfit_board(pairs):
    """pairs: list of (item, outfit_entry). Shows the pieces stacked head to toe."""
    pairs = sorted(pairs, key=lambda p: BOARD_ORDER.get(p[0].get("category"), 6))
    with st.container(border=True):
        for it, o in pairs:
            pic, txt = st.columns([2, 3], vertical_alignment="center")
            with pic:
                if it.get("photo") and (db.BASE_DIR / it["photo"]).exists():
                    st.image(str(db.BASE_DIR / it["photo"]), width=200)
                else:
                    st.markdown(
                        "<div style='width:200px;height:120px;border:1px dashed #999;border-radius:8px;"
                        "display:flex;align-items:center;justify-content:center;color:#888'>no photo</div>",
                        unsafe_allow_html=True)
            with txt:
                st.markdown(f"**{o.get('role', it['category']).capitalize()}**  \n{it['name']}")
                st.caption(o.get("why", ""))


def item_form(prefix: str, init: dict):
    """Render item fields. Returns dict of values (call inside st.form)."""
    c1, c2 = st.columns(2)
    v = {}
    v["name"] = c1.text_input("Name", init.get("name", ""), key=f"{prefix}name")
    cat = init.get("category") if init.get("category") in db.CATEGORIES else "Other"
    v["category"] = c2.selectbox("Category", db.CATEGORIES, db.CATEGORIES.index(cat), key=f"{prefix}cat")
    v["subcategory"] = c1.text_input("Type", init.get("subcategory", ""), key=f"{prefix}sub",
                                     placeholder="e.g. quilted jacket, penny loafer")
    v["brand"] = c2.text_input("Brand", init.get("brand", ""), key=f"{prefix}brand")
    v["primary_color"] = c1.text_input("Main color", init.get("primary_color", ""), key=f"{prefix}c1")
    v["secondary_color"] = c2.text_input("Second color", init.get("secondary_color", ""), key=f"{prefix}c2")
    v["pattern"] = c1.text_input("Pattern", init.get("pattern", ""), key=f"{prefix}pat")
    v["material"] = c2.text_input("Material", init.get("material", ""), key=f"{prefix}mat")
    fit = init.get("fit", "")
    fit_opts = FIT_OPTIONS if fit in FIT_OPTIONS else FIT_OPTIONS + [fit]
    v["fit"] = c1.selectbox("Fit", fit_opts, fit_opts.index(fit), key=f"{prefix}fit")
    v["size"] = c2.text_input("Size", init.get("size", ""), key=f"{prefix}size")
    v["formality"] = c1.slider("Formality (1 lounge, 5 suit & tie)", 1, 5,
                               int(init.get("formality") or 3), key=f"{prefix}form")
    seasons = init.get("seasons") or []
    if isinstance(seasons, str):
        seasons = [x.strip() for x in seasons.split(",") if x.strip()]
    v["seasons"] = c2.multiselect("Seasons", db.SEASONS, [x for x in seasons if x in db.SEASONS],
                                  key=f"{prefix}seas")
    cond = init.get("condition") or "Good"
    v["condition"] = c1.selectbox("Condition", db.CONDITIONS, db.CONDITIONS.index(cond), key=f"{prefix}cond")
    v["notes"] = st.text_area("Fit / care notes", init.get("notes", ""), key=f"{prefix}notes",
                              placeholder="e.g. sleeves 1 inch long, needs tailoring; dry clean only")
    return v


def run_llm(fn, *args, spinner="Thinking..."):
    try:
        with st.spinner(spinner):
            return fn(S, *args)
    except Exception as e:
        st.error(f"{e}\n\nCheck the Settings page: is Ollama running and are the models downloaded?")
        return None


# ----------------------------------------------------------------- pages

def page_outfit():
    st.header("What should I wear?")
    items = db.list_items()
    if not items:
        st.info("Your wardrobe is empty. Add some items first on the **Add items** page.")
        return
    with st.form("occasion"):
        occasion = st.text_input("Occasion", placeholder="Lead data science interview at an insurance company")
        c1, c2 = st.columns(2)
        dress = c1.selectbox("Dress code", DRESS_CODES)
        weather = c2.text_input("Weather", placeholder="38°F, light rain")
        notes = st.text_input("Anything else?", placeholder="Video call from the waist up / want to look approachable")
        go = st.form_submit_button("Style me", type="primary")
    if go:
        if not occasion.strip():
            st.warning("Describe the occasion first.")
        else:
            st.session_state.outfit_req = (occasion, dress, weather, notes)
            st.session_state.outfit = run_llm(llm.recommend_outfit, items, db.recent_outfits(10),
                                              occasion, dress, weather, notes, (),
                                              spinner="Putting an outfit together...")
    res = st.session_state.get("outfit")
    if not res:
        return
    by_id = {it["id"]: it for it in items}
    st.subheader("The outfit")
    st.write(res.get("summary", ""))
    if res.get("invalid_ids"):
        st.caption(f"Ignored items the model made up: {res['invalid_ids']}")
    board, notes = st.columns([3, 2])
    with board:
        outfit_board([(by_id[o["item_id"]], o) for o in res["outfit"]])
    with notes:
        if res.get("styling_tips"):
            st.subheader("How to wear it")
            for t in res["styling_tips"]:
                st.markdown(f"- {t}")
    if res.get("swaps"):
        st.subheader("Swaps")
        for w in res["swaps"]:
            st.markdown(f"- **{by_id[w['item_id']]['name']}** instead of "
                        f"{by_id[w['instead_of_item_id']]['name']}: {w['when']}")
    if res.get("missing_items"):
        st.subheader("Missing for this occasion")
        for m in res["missing_items"]:
            st.markdown(f"- **{m['item']}**: {m['why']}")
    c1, c2 = st.columns(2)
    if c1.button("I'll wear this", type="primary"):
        db.log_outfit(st.session_state.outfit_req[0], [o["item_id"] for o in res["outfit"]])
        st.success("Logged. Future suggestions will avoid repeating it too soon.")
    if c2.button("Try another"):
        occasion, dress, weather, notes = st.session_state.outfit_req
        new = run_llm(llm.recommend_outfit, items, db.recent_outfits(10), occasion, dress, weather,
                      notes, [o["item_id"] for o in res["outfit"]], spinner="Trying another combination...")
        if new:
            st.session_state.outfit = new
            st.rerun()


def page_wardrobe():
    st.header("Wardrobe")
    items = db.list_items()
    if not items:
        st.info("Nothing here yet. Go to **Add items**.")
        return
    c1, c2 = st.columns([2, 1])
    q = c1.text_input("Search", placeholder="navy, flannel, Barbour...")
    cats = c2.multiselect("Category", db.CATEGORIES)
    shown = [it for it in items
             if (not cats or it["category"] in cats)
             and (not q or q.lower() in " ".join(str(v) for v in it.values()).lower())]
    st.caption(f"{len(shown)} of {len(items)} items")
    cols = st.columns(4)
    for n, it in enumerate(shown):
        with cols[n % 4]:
            show_photo(it)
            st.markdown(f"**{it['name'] or '(unnamed)'}**")
            st.caption(" · ".join(x for x in (it["brand"], it["primary_color"], it["material"], it["fit"]) if x))
            with st.expander("Edit"):
                with st.form(f"edit{it['id']}"):
                    vals = item_form(f"e{it['id']}_", it)
                    if st.form_submit_button("Save changes"):
                        vals["photo"] = it["photo"]
                        db.update_item(it["id"], vals)
                        st.rerun()
                if st.checkbox("Delete this item", key=f"delchk{it['id']}"):
                    if st.button("Confirm delete", key=f"del{it['id']}"):
                        db.delete_item(it["id"])
                        st.rerun()
    df = pd.DataFrame(items).drop(columns=["photo"])
    st.download_button("Export to CSV", df.to_csv(index=False).encode(), "wardrobe.csv", "text/csv")


def page_add():
    st.header("Add items")
    ss = st.session_state
    ss.setdefault("queue", [])
    ss.setdefault("up_key", 0)
    st.write("Upload one photo per item, laid flat or on a hanger against a plain background. "
             "The stylist model fills in the details and you correct them.")
    files = st.file_uploader("Photos", type=["jpg", "jpeg", "png", "webp", "heic", "heif"],
                             accept_multiple_files=True, key=f"up{ss.up_key}")
    c1, c2 = st.columns(2)
    if c1.button("Add photos to queue", type="primary", disabled=not files):
        for f in files:
            try:
                ss.queue.append({"uid": uuid.uuid4().hex, "photo": save_photo(f), "tags": None})
            except Exception as e:
                st.error(f"Could not read {f.name}: {e}")
        ss.up_key += 1
        st.rerun()
    if c2.button("Add an item without a photo"):
        ss.queue.append({"uid": uuid.uuid4().hex, "photo": None, "tags": {}})
        st.rerun()

    if not ss.queue:
        return
    st.divider()
    cur = ss.queue[0]
    st.subheader(f"Item 1 of {len(ss.queue)} in queue")
    left, right = st.columns([1, 2])
    with left:
        if cur["photo"]:
            st.image(str(db.BASE_DIR / cur["photo"]), width="stretch")
            if st.button("Auto-tag again"):
                cur["tags"] = None
        auto = S.get("auto_tag", True)
    if cur["tags"] is None and cur["photo"] and auto:
        t = run_llm(llm.tag_photo, photo_bytes_for_llm(cur["photo"]), spinner="Reading the photo...")
        cur["tags"] = t or {}
        if t:
            cur["uid"] = uuid.uuid4().hex  # fresh widget keys so the form shows the new tags
    tags = cur["tags"] or {}
    init = {**tags, "material": tags.get("material_guess", ""), "brand": tags.get("brand_if_visible", ""),
            "notes": tags.get("style_notes", "")}
    with right:
        with st.form(f"add{cur['uid']}"):
            vals = item_form(f"a{cur['uid']}_", init)
            save = st.form_submit_button("Save to wardrobe", type="primary")
        if st.button("Discard this one"):
            if cur["photo"]:
                (db.BASE_DIR / cur["photo"]).unlink(missing_ok=True)
            ss.queue.pop(0)
            st.rerun()
    if save:
        vals["photo"] = cur["photo"]
        db.add_item(vals)
        ss.queue.pop(0)
        st.toast(f"Saved {vals['name'] or 'item'}")
        st.rerun()


def page_gaps():
    st.header("What am I missing?")
    items = db.list_items()
    focus = st.text_input("Focus (optional)", placeholder="interviews and office / winter weekends / a wedding in May")
    if st.button("Review my wardrobe", type="primary"):
        st.session_state.gaps = run_llm(llm.gap_analysis, items, focus, spinner="Reviewing your wardrobe...")
    res = st.session_state.get("gaps")
    if not res:
        return
    by_id = {it["id"]: it for it in items}
    st.write(res.get("wardrobe_summary", ""))
    for g in res.get("gaps", []):
        with st.container(border=True):
            st.markdown(f"**{g['item']}**  ·  {g['priority']} priority")
            st.write(g["why"])
            st.caption(f"Look for: {g['what_to_look_for']}")
            if g.get("example_brands"):
                st.caption("Brands to check: " + ", ".join(g["example_brands"]))
            if g.get("pairs_with_item_ids"):
                st.caption("Works with: " + ", ".join(by_id[i]["name"] for i in g["pairs_with_item_ids"]))
    if res.get("overrepresented"):
        st.subheader("You have plenty of")
        for o in res["overrepresented"]:
            st.markdown(f"- {o}")
    st.caption("Brand and price suggestions come from a local model and may be out of date.")


def page_settings():
    st.header("Settings")
    with st.form("settings"):
        profile = st.text_area("Your style profile (the stylist reads this every time)", S["profile"], height=220)
        c1, c2 = st.columns(2)
        vision = c1.text_input("Vision model (photo tagging)", S["vision_model"])
        text = c2.text_input("Text model (outfits and gaps)", S["text_model"])
        host = c1.text_input("Ollama address", S["ollama_host"])
        ctx = c2.number_input("Context window (tokens)", 4096, 131072, int(S["num_ctx"]), step=4096)
        auto = st.checkbox("Auto-tag photos as soon as they are uploaded", S.get("auto_tag", True))
        gpu = st.checkbox("Use the graphics card (GPU)", S.get("use_gpu", True),
                          help="Untick if you get CUDA errors. The CPU is slower but always works.")
        if st.form_submit_button("Save", type="primary"):
            S.update(profile=profile, vision_model=vision.strip(), text_model=text.strip(),
                     ollama_host=host.strip(), num_ctx=int(ctx), auto_tag=auto, use_gpu=gpu)
            save_settings(S)
            st.success("Saved.")
    if st.button("Test connection to Ollama"):
        ok, msg = llm.check_connection(S)
        (st.success if ok else st.error)(msg)


PAGES = {
    "What should I wear?": page_outfit,
    "Wardrobe": page_wardrobe,
    "Add items": page_add,
    "What am I missing?": page_gaps,
    "Settings": page_settings,
}
with st.sidebar:
    st.title("Wardrobe Stylist")
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    st.caption(f"{len(db.list_items())} items in wardrobe")
PAGES[choice]()
