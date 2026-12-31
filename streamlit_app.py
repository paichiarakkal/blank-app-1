from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(
    page_title="PAICHI 2027 DIARY PRO",
    page_icon="📓",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# Optional voice recorder (if installed)
try:
  from streamlit_mic_recorder import speech_to_text

  HAS_VOICE = True
except Exception:
  HAS_VOICE = False

# --- STORAGE ---
DATA_DIR = Path("diary_data_pro")
DATA_DIR.mkdir(exist_ok=True)
ENTRIES_FILE = DATA_DIR / "entries_2027.json"
GOALS_FILE = DATA_DIR / "goals_2027.json"
CONFIG_FILE = DATA_DIR / "config_2027.json"

GST = timezone(timedelta(hours=4))
BG_IMAGE_URL = (
    "https://raw.githubusercontent.com/paichiarakkal/paichiarakkal/main/profile.jpg"
)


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


def hash_pin(pin: str) -> str:
  return hashlib.sha256(pin.strip().encode("utf-8")).hexdigest()


entries = load_json(ENTRIES_FILE, {})
goals = load_json(
    GOALS_FILE,
    [
        {"text": "SiteSense & AI agents updates", "category": "ജോലി", "done": False},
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
        {"text": "Mahe & Dubai family moments", "category": "കുടുംബം", "done": False},
    ],
)
cfg = load_json(CONFIG_FILE, {"pin_hash": "", "daily_budget_note": ""})

# --- STYLING ---
st.markdown(
    f"""
    <style>
    [data-testid="stAppViewContainer"] {{
        background-image: linear-gradient(rgba(9, 11, 24, 0.88), rgba(6, 7, 16, 0.96)), url("{BG_IMAGE_URL}");
        background-size: cover;
        background-attachment: fixed;
        background-position: center;
        color: #f8fafc;
    }}
    .hero-box {{
        background: linear-gradient(135deg, rgba(255,215,0,0.14), rgba(99,102,241,0.12));
        border: 1px solid rgba(255, 215, 0, 0.35);
        border-radius: 22px;
        padding: 20px;
        margin-bottom: 16px;
        backdrop-filter: blur(14px);
        box-shadow: 0 12px 32px rgba(0,0,0,0.45);
    }}
    .entry-card {{
        background: rgba(255, 255, 255, 0.06);
        border: 1px solid rgba(255, 255, 255, 0.14);
        border-left: 5px solid #ffd700;
        border-radius: 18px;
        padding: 16px 18px;
        margin-bottom: 14px;
        backdrop-filter: blur(10px);
    }}
    .chip {{
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 700;
        background: rgba(255,215,0,0.18);
        color: #ffd700;
        border: 1px solid rgba(255,215,0,0.35);
        margin-right: 6px;
    }}
    .stButton > button {{
        background: linear-gradient(135deg, #ffd700, #f59e0b) !important;
        color: #0b0d17 !important;
        border: none !important;
        border-radius: 12px !important;
        font-weight: 800 !important;
    }}
    div[data-baseweb="tab-list"] {{
        flex-wrap: wrap !important;
        gap: 6px !important;
    }}
    button[data-baseweb="tab"] {{
        font-size: 12px !important;
        padding: 6px 10px !important;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

# --- OPTIONAL PIN LOCK ---
if "diary_unlocked" not in st.session_state:
  st.session_state.diary_unlocked = not bool(cfg.get("pin_hash"))

if not st.session_state.diary_unlocked:
  st.markdown(
      """
      <div class="hero-box">
          <h2 style="margin:0; color:#ffd700;">🔒 ഡയറി ലോക്ക്</h2>
          <p style="margin:6px 0 0 0; color:#cbd5e1;">തുറക്കാൻ നിങ്ങളുടെ 4-അക്ക PIN നൽകുക</p>
      </div>
      """,
      unsafe_allow_html=True,
  )
  pin_in = st.text_input("PIN", type="password", max_chars=8)
  if st.button("🔓 Unlock", use_container_width=True):
    if hash_pin(pin_in) == cfg.get("pin_hash"):
      st.session_state.diary_unlocked = True
      st.rerun()
    else:
      st.error("തെറ്റായ PIN!")
  st.stop()

now_gst = datetime.now(GST)
default_day = date(2027, 1, 1) if now_gst.year < 2027 else now_gst.date()

# --- HEADER ---
st.markdown(
    f"""
    <div class="hero-box">
        <span class="chip">2027 PRO</span>
        <span class="chip">GST: {now_gst.strftime('%d %b %Y')}</span>
        <h2 style="margin:8px 0 4px 0; color:#ffd700;">📓 എന്റെ 2027 ഡയറി</h2>
        <div style="color:#e2e8f0; font-size:14px;">Faisal Arakkal • Daily Journal, Voice Notes, Mood & Backup</div>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- METRICS ---
streak = 0
cur = default_day
while cur.isoformat() in entries:
  streak += 1
  cur -= timedelta(days=1)

total_spend = sum(float(v.get("spend_amt", 0) or 0) for v in entries.values())
done_goals = sum(1 for g in goals if g.get("done"))

m1, m2, m3, m4 = st.columns(4)
m1.metric("എൻട്രികൾ", len(entries))
m2.metric("Streak", f"{streak}d")
m3.metric("ലക്ഷ്യങ്ങൾ", f"{done_goals}/{len(goals)}")
m4.metric("ഡയറി ചെലവ്", f"₹{total_spend:,.0f}")

tab_write, tab_view, tab_insights, tab_goals, tab_settings = st.tabs(
    ["✍️ എഴുത്ത്", "📚 ചരിത്രം", "📈 ഗ്രാഫ്", "🎯 ലക്ഷ്യങ്ങൾ", "⚙️ സെറ്റിംഗ്സ്"]
)

# --- TAB 1: WRITE ---
with tab_write:
  selected_date = st.date_input(
      "തീയതി",
      value=default_day,
      min_value=date(2027, 1, 1),
      max_value=date(2027, 12, 31),
  )
  date_key = selected_date.isoformat()
  existing = entries.get(date_key, {})

  if HAS_VOICE:
    voice_txt = speech_to_text(
        language="ml-IN",
        start_prompt="🎙️ വോയ്സ് ഡയറി (മലയാളം)",
        stop_prompt="⏹️ നിർത്തുക",
        just_once=True,
        key=f"voice_{date_key}",
    )
    if voice_txt:
      st.session_state[f"draft_notes_{date_key}"] = (
          (
              st.session_state.get(
                  f"draft_notes_{date_key}", existing.get("notes", "")
              )
              + " "
              + voice_txt
          ).strip()
      )

  default_notes = st.session_state.get(
      f"draft_notes_{date_key}", existing.get("notes", "")
  )

  with st.form(f"form_{date_key}"):
    c_loc, c_mood = st.columns(2)
    locs = ["ദുബായ്", "മാഹി", "യാത്രയിൽ", "മറ്റുള്ളവ"]
    moods = [
        "😊 സന്തോഷം",
        "🔥 ഫോക്കസ്ഡ്",
        "😌 ശാന്തം",
        "😓 ക്ഷീണം",
        "🤔 ചിന്തയിൽ",
    ]

    location = c_loc.selectbox(
        "സ്ഥലം",
        locs,
        index=locs.index(existing["location"])
        if existing.get("location") in locs
        else 0,
    )
    mood = c_mood.selectbox(
        "മൂഡ്",
        moods,
        index=moods.index(existing["mood"])
        if existing.get("mood") in moods
        else 0,
    )

    headline = st.text_input(
        "ഇന്നത്തെ പ്രധാന കാര്യം", value=existing.get("headline", "")
    )
    notes = st.text_area("ഡയറി കുറിപ്പ്", value=default_notes, height=190)

    c_amt, c_note = st.columns([1, 2])
    spend_amt = c_amt.number_input(
        "ഇന്നത്തെ ചെലവ് (₹)",
        min_value=0.0,
        step=10.0,
        value=float(existing.get("spend_amt", 0) or 0),
    )
    money_note = c_note.text_input(
        "ട്രേഡിംഗ് / SIP / പണം കുറിപ്പ്", value=existing.get("money_note", "")
    )
    tomorrow = st.text_input("നാളത്തേക്ക്", value=existing.get("tomorrow", ""))

    col_s, col_d = st.columns([3, 1])
    save_btn = col_s.form_submit_button(
        "💾 സേവ് ചെയ്യുക", use_container_width=True
    )
    del_btn = col_d.form_submit_button("🗑️ ഡിലീറ്റ്", use_container_width=True)

  if save_btn:
    entries[date_key] = {
        "date": date_key,
        "location": location,
        "mood": mood,
        "headline": headline.strip(),
        "notes": notes.strip(),
        "spend_amt": float(spend_amt),
        "money_note": money_note.strip(),
        "tomorrow": tomorrow.strip(),
        "updated_at": now_gst.strftime("%d %b %Y %H:%M"),
    }
    save_json(ENTRIES_FILE, entries)
    st.session_state.pop(f"draft_notes_{date_key}", None)
    st.success(f"✅ {date_key} സേവ് ചെയ്തു!")
    st.rerun()

  if del_btn and date_key in entries:
    entries.pop(date_key)
    save_json(ENTRIES_FILE, entries)
    st.warning("എൻട്രി ഡിലീറ്റ് ചെയ്തു.")
    st.rerun()

# --- TAB 2: CALENDAR / HISTORY ---
with tab_view:
  if entries:
    pick_key = st.selectbox(
        "തീയതി തിരഞ്ഞെടുത്ത് വായിക്കുക",
        options=sorted(entries.keys(), reverse=True),
    )
    chosen = entries[pick_key]
    st.markdown(
        f"""
        <div class="entry-card">
            <div style="display:flex; justify-content:space-between;">
                <strong style="color:#ffd700; font-size:17px;">📅 {pick_key}</strong>
                <span>{chosen.get('mood','')} • {chosen.get('location','')}</span>
            </div>
            <h4 style="margin:8px 0 6px 0;">{chosen.get('headline') or '(തലക്കെട്ടില്ല)'}</h4>
            <p style="white-space:pre-line; color:#e2e8f0;">{chosen.get('notes','')}</p>
            <div style="color:#93c5fd; font-size:13px;">💰 ചെലവ്: ₹{float(chosen.get('spend_amt',0)):,.0f} — {chosen.get('money_note','')}</div>
            {f"<div style='color:#86efac; font-size:13px; margin-top:4px;'>➡️ നാളത്തേക്ക്: {chosen.get('tomorrow')}</div>" if chosen.get('tomorrow') else ""}
        </div>
        """,
        unsafe_allow_html=True,
    )

    q = st.text_input("🔍 എല്ലാ എൻട്രികളിലും തിരയുക").strip().lower()
    for k in sorted(entries.keys(), reverse=True):
      it = entries[k]
      blob = " ".join(str(x) for x in it.values()).lower()
      if q and q not in blob:
        continue
      st.caption(
          f"**{k}** ({it.get('mood','')}) —"
          f" {it.get('headline') or it.get('notes','')[:70]}"
      )
  else:
    st.info("ഇതുവരെ എൻട്രികൾ ഇല്ല. 'എഴുത്ത്' ടാബിൽ നിന്ന് തുടങ്ങുക.")

# --- TAB 3: INSIGHTS ---
with tab_insights:
  if entries:
    rows = []
    for k, v in sorted(entries.items()):
      rows.append({
          "Date": k,
          "Mood": v.get("mood", "😊 സന്തോഷം"),
          "Location": v.get("location", "ദുബായ്"),
          "Spend": float(v.get("spend_amt", 0) or 0),
      })
    df_i = pd.DataFrame(rows)
    st.plotly_chart(
        px.pie(df_i, names="Mood", title="മൂഡ് വിതരണം", hole=0.45),
        use_container_width=True,
    )
    if df_i["Spend"].sum() > 0:
      st.plotly_chart(
          px.bar(
              df_i, x="Date", y="Spend", title="ദിവസേനയുള്ള ഡയറി ചെലവ് (₹)"
          ),
          use_container_width=True,
      )
  else:
    st.info("ഗ്രാഫുകൾ കാണാൻ കുറഞ്ഞത് ഒരു എൻട്രിയെങ്കിലും ചേർക്കുക.")

# --- TAB 4: GOALS ---
with tab_goals:
  changed = False
  for idx, g in enumerate(goals):
    c_chk, c_lbl = st.columns([0.12, 0.88])
    val = c_chk.checkbox("", value=bool(g.get("done")), key=f"g_{idx}")
    if val != bool(g.get("done")):
      goals[idx]["done"] = val
      changed = True
    txt = f"~~{g['text']}~~" if val else g["text"]
    c_lbl.markdown(f"**{txt}**  `{g.get('category','')}`")
  if changed:
    save_json(GOALS_FILE, goals)
    st.rerun()

  with st.form("new_goal"):
    g_txt = st.text_input("പുതിയ ലക്ഷ്യം")
    g_cat = st.selectbox(
        "വിഭാഗം", ["ജോലി", "പഠനം", "സാമ്പത്തികം", "കുടുംബം", "ആരോഗ്യം"]
    )
    if (
        st.form_submit_button("➕ ചേർക്കുക", use_container_width=True)
        and g_txt.strip()
    ):
      goals.append({"text": g_txt.strip(), "category": g_cat, "done": False})
      save_json(GOALS_FILE, goals)
      st.rerun()

# --- TAB 5: PIN & BACKUP ---
with tab_settings:
  st.subheader("🔒 PIN ലോക്ക് സെറ്റ് ചെയ്യുക")
  new_pin = st.text_input(
      "പുതിയ PIN (ഒഴിവാക്കാൻ ശൂന്യമായി ഇടുക)", type="password"
  )
  if st.button("PIN സേവ് ചെയ്യുക", use_container_width=True):
    cfg["pin_hash"] = hash_pin(new_pin) if new_pin.strip() else ""
    save_json(CONFIG_FILE, cfg)
    st.success("PIN അപ്ഡേറ്റ് ചെയ്തു.")

  st.markdown("---")
  st.subheader("💾 ബാക്കപ്പ് & Restore")
  backup_payload = json.dumps(
      {"entries": entries, "goals": goals}, ensure_ascii=False, indent=2
  )
  st.download_button(
      "⬇️ JSON ബാക്കപ്പ് ഡൗൺലോഡ്",
      data=backup_payload.encode("utf-8"),
      file_name="paichi_2027_diary_pro.json",
      mime="application/json",
      use_container_width=True,
  )
  up = st.file_uploader("JSON ബാക്കപ്പ് Restore", type=["json"])
  if up is not None:
    data_up = json.loads(up.read().decode("utf-8"))
    if isinstance(data_up, dict) and "entries" in data_up:
      save_json(ENTRIES_FILE, data_up["entries"])
      save_json(GOALS_FILE, data_up.get("goals", goals))
      st.success("✅ Restore പൂർത്തിയായി!")
      st.rerun()