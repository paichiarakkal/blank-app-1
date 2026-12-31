from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import streamlit as st

st.set_page_config(
    page_title="എന്റെ 2027 ഡയറി",
    page_icon="📓",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# --- STORAGE ---
DATA_DIR = Path("diary_data")
DATA_DIR.mkdir(exist_ok=True)
ENTRIES_FILE = DATA_DIR / "entries_2027.json"
GOALS_FILE = DATA_DIR / "goals_2027.json"

GST = timezone(timedelta(hours=4))


def load_json(path: Path, default):
  if not path.exists():
    return default
  try:
    return json.loads(path.read_text(encoding="utf-8"))
  except Exception:
    return default


def save_json(path: Path, data):
  path.write_text(
      json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
  )


entries = load_json(ENTRIES_FILE, {})
goals = load_json(
    GOALS_FILE,
    [
        {
            "text": "SiteSense & AI agents updates",
            "category": "ജോലി",
            "done": False,
        },
        {
            "text": "Python practice (manual scripts & edge cases)",
            "category": "പഠനം",
            "done": False,
        },
        {
            "text": "Trading kill switch & SIP discipline",
            "category": "സാമ്പത്തികം",
            "done": False,
        },
        {
            "text": "Mahe & Dubai family moments",
            "category": "കുടുംബം",
            "done": False,
        },
    ],
)

# --- GLASSMORPHISM + MOBILE-FIRST CSS ---
st.markdown(
    """
    <style>
    [data-testid="stAppViewContainer"] {
        background: radial-gradient(circle at top left, #1e1b4b 0%, #0b0d17 55%, #05060b 100%);
        color: #f8fafc;
    }
    .diary-hero {
        background: rgba(255, 255, 255, 0.06);
        border: 1px solid rgba(255, 215, 0, 0.25);
        border-radius: 20px;
        padding: 18px 20px;
        margin-bottom: 16px;
        backdrop-filter: blur(12px);
    }
    .diary-card {
        background: rgba(255, 255, 255, 0.05);
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 16px;
        padding: 16px;
        margin-bottom: 12px;
    }
    .gold-pill {
        display: inline-block;
        background: rgba(255, 215, 0, 0.15);
        color: #ffd700;
        border: 1px solid rgba(255, 215, 0, 0.35);
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 700;
        margin-right: 6px;
    }
    .stButton > button {
        border-radius: 12px !important;
        font-weight: 700 !important;
        padding: 10px 14px !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- HEADER ---
now_gst = datetime.now(GST)
default_2027_date = (
    date(2027, 1, 1) if now_gst.year < 2027 else now_gst.date()
)

st.markdown(
    f"""
    <div class="diary-hero">
        <span class="gold-pill">2027 EDITION</span>
        <span class="gold-pill">GST: {now_gst.strftime('%d %b %Y')}</span>
        <h2 style="margin:8px 0 4px 0; color:#ffd700;">📓 എന്റെ 2027 ഡയറി</h2>
        <div style="color:#cbd5e1; font-size:14px;">Faisal Arakkal • ദിവസവും എഴുതാം, സേവ് ചെയ്യാം, ബാക്കപ്പ് എടുക്കാം</div>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- QUICK STATS ---
total_entries = len(entries)
streak = 0
check_day = default_2027_date
while check_day.isoformat() in entries:
  streak += 1
  check_day -= timedelta(days=1)

done_goals = sum(1 for g in goals if g.get("done"))
c1, c2, c3 = st.columns(3)
c1.metric("ആകെ എൻട്രികൾ", total_entries)
c2.metric("തുടർച്ച (Streak)", f"{streak} ദിവസം")
c3.metric("ലക്ഷ്യങ്ങൾ", f"{done_goals}/{len(goals)}")

tab_write, tab_history, tab_goals, tab_backup = st.tabs(
    ["✍️ എഴുതുക", "📚 പഴയവ", "🎯 ലക്ഷ്യങ്ങൾ", "💾 ബാക്കപ്പ്"]
)

# --- TAB 1: WRITE ---
with tab_write:
  selected_date = st.date_input(
      "തീയതി തിരഞ്ഞെടുക്കുക",
      value=default_2027_date,
      min_value=date(2027, 1, 1),
      max_value=date(2027, 12, 31),
      key="diary_date_picker",
  )
  date_key = selected_date.isoformat()
  existing = entries.get(date_key, {})

  with st.form("diary_entry_form", clear_on_submit=False):
    col_a, col_b = st.columns(2)
    location = col_a.selectbox(
        "സ്ഥലം",
        ["ദുബായ്", "മാഹി", "യാത്രയിൽ", "മറ്റുള്ളവ"],
        index=(
            ["ദുബായ്", "മാഹി", "യാത്രയിൽ", "മറ്റുള്ളവ"].index(
                existing.get("location", "ദുബായ്")
            )
            if existing.get("location", "ദുബായ്")
            in ["ദുബായ്", "മാഹി", "യാത്രയിൽ", "മറ്റുള്ളവ"]
            else 0
        ),
    )
    mood = col_b.selectbox(
        "മൂഡ്",
        [
            "😊 സന്തോഷം",
            "🔥 ഫോക്കസ്ഡ്",
            "😌 ശാന്തം",
            "😓 ക്ഷീണം",
            "🤔 ചിന്തയിൽ",
        ],
        index=(
            [
                "😊 സന്തോഷം",
                "🔥 ഫോക്കസ്ഡ്",
                "😌 ശാന്തം",
                "😓 ക്ഷീണം",
                "🤔 ചിന്തയിൽ",
            ].index(existing.get("mood", "😊 സന്തോഷം"))
            if existing.get("mood", "😊 സന്തോഷം")
            in [
                "😊 സന്തോഷം",
                "🔥 ഫോക്കസ്ഡ്",
                "😌 ശാന്തം",
                "😓 ക്ഷീണം",
                "🤔 ചിന്തയിൽ",
            ]
            else 0
        ),
    )

    headline = st.text_input(
        "ഇന്നത്തെ പ്രധാന കാര്യം (Headline)",
        value=existing.get("headline", ""),
        placeholder="ഉദാ: SiteSense ഡെമോ പൂർത്തിയായി / മാഹി യാത്ര",
    )
    notes = st.text_area(
        "ഡയറി കുറിപ്പ്",
        value=existing.get("notes", ""),
        height=180,
        placeholder="ഇന്ന് നടന്ന കാര്യങ്ങൾ, പഠിച്ച പാഠങ്ങൾ, അനുഭവങ്ങൾ...",
    )
    money_note = st.text_input(
        "ചെലവ് / ട്രേഡിംഗ് / സാമ്പത്തിക കുറിപ്പ് (ഓപ്ഷണൽ)",
        value=existing.get("money_note", ""),
        placeholder="ഉദാ: കിൽ സ്വിച്ച് പാലിച്ചു, SIP ഓട്ടോ-ഡെബിറ്റ്",
    )
    tomorrow = st.text_input(
        "നാളത്തേക്ക് (Next Action)",
        value=existing.get("tomorrow", ""),
        placeholder="നാളെ ആദ്യം ചെയ്യേണ്ടത്...",
    )

    save_clicked = st.form_submit_button(
        "💾 സേവ് ചെയ്യുക", use_container_width=True
    )

  if save_clicked:
    entries[date_key] = {
        "date": date_key,
        "location": location,
        "mood": mood,
        "headline": headline.strip(),
        "notes": notes.strip(),
        "money_note": money_note.strip(),
        "tomorrow": tomorrow.strip(),
        "updated_at": now_gst.strftime("%d %b %Y %H:%M"),
    }
    save_json(ENTRIES_FILE, entries)
    st.success(f"✅ {selected_date.strftime('%d %b %Y')} ഡയറി സേവ് ചെയ്തു!")
    st.rerun()

# --- TAB 2: HISTORY ---
with tab_history:
  search_q = st.text_input(
      "🔍 തിരയുക", placeholder="വാക്ക്, സ്ഥലം, അല്ലെങ്കിൽ കുറിപ്പ്..."
  ).strip().lower()
  sorted_keys = sorted(entries.keys(), reverse=True)

  shown = 0
  for k in sorted_keys:
    item = entries[k]
    blob = " ".join([
        k,
        item.get("location", ""),
        item.get("mood", ""),
        item.get("headline", ""),
        item.get("notes", ""),
        item.get("money_note", ""),
        item.get("tomorrow", ""),
    ]).lower()
    if search_q and search_q not in blob:
      continue
    shown += 1
    st.markdown(
        f"""
        <div class="diary-card">
            <div style="display:flex; justify-content:space-between; align-items:center;">
                <strong style="color:#ffd700; font-size:16px;">📅 {k}</strong>
                <span style="color:#cbd5e1; font-size:13px;">{item.get('mood','')} • {item.get('location','')}</span>
            </div>
            <div style="font-size:15px; font-weight:700; margin-top:6px;">{item.get('headline') or '(തലക്കെട്ടില്ല)'}</div>
            <p style="margin:8px 0; white-space:pre-line; color:#e2e8f0;">{item.get('notes','')}</p>
            {f"<div style='color:#93c5fd; font-size:13px;'>💰 {item.get('money_note')}</div>" if item.get('money_note') else ""}
            {f"<div style='color:#86efac; font-size:13px;'>➡️ നാളത്തേക്ക്: {item.get('tomorrow')}</div>" if item.get('tomorrow') else ""}
        </div>
        """,
        unsafe_allow_html=True,
    )

  if shown == 0:
    st.info("എൻട്രികൾ ഒന്നും കണ്ടെത്താനായില്ല. 'എഴുതുക' ടാബിൽ നിന്ന് തുടങ്ങാം.")

# --- TAB 3: GOALS ---
with tab_goals:
  st.subheader("2027 ലക്ഷ്യങ്ങൾ")
  updated = False
  for i, g in enumerate(goals):
    col_chk, col_txt = st.columns([0.12, 0.88])
    checked = col_chk.checkbox(
        "", value=bool(g.get("done")), key=f"goal_chk_{i}"
    )
    if checked != bool(g.get("done")):
      goals[i]["done"] = checked
      updated = True
    label = f"~~{g['text']}~~" if checked else g["text"]
    col_txt.markdown(f"**{label}**  `{g.get('category', 'പൊതുവായത്')}`")

  if updated:
    save_json(GOALS_FILE, goals)
    st.rerun()

  with st.form("add_goal_form", clear_on_submit=True):
    new_goal = st.text_input("പുതിയ ലക്ഷ്യം ചേർക്കുക")
    new_cat = st.selectbox(
        "വിഭാഗം", ["ജോലി", "പഠനം", "സാമ്പത്തികം", "കുടുംബം", "ആരോഗ്യം"]
    )
    if st.form_submit_button("➕ ചേർക്കുക", use_container_width=True):
      if new_goal.strip():
        goals.append(
            {"text": new_goal.strip(), "category": new_cat, "done": False}
        )
        save_json(GOALS_FILE, goals)
        st.rerun()

# --- TAB 4: BACKUP ---
with tab_backup:
  st.subheader("ബാക്കപ്പ് & എക്സ്പോർട്ട്")
  json_export = json.dumps(
      {"entries": entries, "goals": goals}, ensure_ascii=False, indent=2
  )
  st.download_button(
      "⬇️ JSON ബാക്കപ്പ് ഡൗൺലോഡ് ചെയ്യുക",
      data=json_export.encode("utf-8"),
      file_name="paichi_2027_diary_backup.json",
      mime="application/json",
      use_container_width=True,
  )

  txt_lines = ["PAICHI 2027 DIARY", "=" * 30]
  for k in sorted(entries.keys()):
    item = entries[k]
    txt_lines.append(
        f"\n[{k}] {item.get('mood','')} | {item.get('location','')}\n"
        f"Headline: {item.get('headline','')}\n"
        f"Notes: {item.get('notes','')}\n"
        f"Money: {item.get('money_note','')}\n"
        f"Tomorrow: {item.get('tomorrow','')}"
    )
  st.download_button(
      "📄 TXT റിപ്പോർട്ട് ഡൗൺലോഡ് ചെയ്യുക",
      data="\n".join(txt_lines).encode("utf-8"),
      file_name="paichi_2027_diary.txt",
      mime="text/plain",
      use_container_width=True,
  )

  uploaded = st.file_uploader("JSON ബാക്കപ്പ് Restore ചെയ്യുക", type=["json"])
  if uploaded is not None:
    try:
      payload = json.loads(uploaded.read().decode("utf-8"))
      if isinstance(payload, dict) and "entries" in payload:
        entries = payload["entries"]
        goals = payload.get("goals", goals)
        save_json(ENTRIES_FILE, entries)
        save_json(GOALS_FILE, goals)
        st.success("✅ ബാക്കപ്പ് Restore ആയി!")
        st.rerun()
    except Exception as e:
      st.error(f"Restore പിശക്: {e}")