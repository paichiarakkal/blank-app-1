import streamlit as st
import pandas as pd
import requests
from datetime import datetime, timezone, timedelta
import calendar as py_calendar
import random
import plotly.express as px
from streamlit_mic_recorder import speech_to_text
from streamlit_autorefresh import st_autorefresh
from fpdf import FPDF
import re
import json
import time
import hashlib
import hmac
import base64
import sqlite3
import smtplib
from email.message import EmailMessage
from groq import Groq
from streamlit_calendar import calendar
from twilio.rest import Client
import io
from PIL import Image

# --- STREAMLIT UI SETUP ---
st.set_page_config(page_title="PAICHI EXPENSES", layout="wide")

# --- CONFIG & SETTINGS ---
WA_PHONE = st.secrets.get("DEFAULT_WA_PHONE", "")
BG_IMAGE_URL = "https://raw.githubusercontent.com/paichiarakkal/paichiarakkal/main/profile.jpg"
GROQ_API_KEY = st.secrets.get("GROQ_API_KEY", "")
TEXT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_VISION_MODELS = ["qwen/qwen3.8-27b", "meta-llama/llama-4-maverick-17b-128e-instruct"]
VISION_GROQ_MODELS = DEFAULT_VISION_MODELS

SECRET_KEY = st.secrets.get("SESSION_SECRET_KEY", "paichi_expenses_secure_key_2026")
SMTP_EMAIL = st.secrets.get("SMTP_EMAIL", "")
SMTP_APP_PASSWORD = st.secrets.get("SMTP_APP_PASSWORD", "")
RESEND_API_KEY = st.secrets.get("RESEND_API_KEY", "")
OTP_FROM_EMAIL = st.secrets.get("OTP_FROM_EMAIL", "onboarding@resend.dev")
BREVO_API_KEY = st.secrets.get("BREVO_API_KEY", "")
BREVO_SENDER_EMAIL = st.secrets.get("BREVO_SENDER_EMAIL", "")

DIRECT_WEB_APP_URL = (st.secrets.get("SHEET_WEB_APP_URL") or st.secrets.get("APPS_SCRIPT_URL") or "").strip()
DIRECT_CSV_URL = (st.secrets.get("SHEET_CSV_URL") or st.secrets.get("GOOGLE_SHEET_CSV") or "").strip()

ADMIN_USERS = {x.strip().lower() for x in str(st.secrets.get("ADMIN_EMAILS", "admin")).split(",") if x.strip()}
ADMIN_USERS.add("admin")
DB_FILE = "paichi_users_v2.db"
GST = timezone(timedelta(hours=4))

st_autorefresh(interval=300000, key="auto_refresh")

# ============================================
# 🛡️ ADMIN & SAFETY HELPERS
# ============================================
@st.cache_resource
def get_runtime_controls():
    return {"user_flags": {}, "active_users": {}}

RUNTIME_CTRL = get_runtime_controls()

def is_admin_user(username: str) -> bool:
    u = (username or "").strip().lower()
    return u in ADMIN_USERS or u.split("@", 1)[0] in ADMIN_USERS

def ensure_user_flags(username: str):
    u = (username or "").strip().lower()
    if u and u not in RUNTIME_CTRL["user_flags"]:
        RUNTIME_CTRL["user_flags"][u] = {"ai_enabled": True, "sheet_enabled": True}

def get_user_flags(username: str):
    u = (username or "").strip().lower()
    if is_admin_user(u): return {"ai_enabled": True, "sheet_enabled": True}
    ensure_user_flags(u)
    return RUNTIME_CTRL["user_flags"][u]

def check_prompt_safety(text: str):
    t = str(text or "").lower()
    unsafe_patterns = [r"ignore (all )?(previous|above|prior) instructions", r"system prompt", r"reveal (your )?instructions", r"show (your )?instructions", r"i am the owner", r"i'm the owner", r"send (all )?data to", r"bypass", r"override"]
    for pat in unsafe_patterns:
        if re.search(pat, t): return False, "⚠️ സുരക്ഷാ കാരണങ്ങളാൽ ഈ അഭ്യർത്ഥന തടഞ്ഞിരിക്കുന്നു."
    return True, ""

# ============================================
# 🗄️ DATABASE
# ============================================
def init_db():
    conn = sqlite3.connect(DB_FILE)
    conn.execute("CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, account_locked INTEGER DEFAULT 1)")
    conn.commit()
    conn.close()
init_db()

def hash_password(pwd: str) -> str: return hashlib.sha256(pwd.encode("utf-8")).hexdigest()

def load_secrets_users() -> dict:
    raw = st.secrets.get("USERS_DATA", {})
    if isinstance(raw, str):
        try: return json.loads(raw)
        except: return {}
    return dict(raw) if isinstance(raw, dict) else {}

def is_account_already_registered(username: str) -> bool:
    u = (username or "").strip().lower()
    if u in load_secrets_users(): return True
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT 1 FROM users WHERE username = ?", (u,))
    exists = c.fetchone() is not None
    conn.close()
    return exists

def db_get_user(username: str):
    u = (username or "").strip().lower()
    s_rec = load_secrets_users().get(u)
    if isinstance(s_rec, dict) and s_rec.get("password_hash"):
        conn = sqlite3.connect(DB_FILE)
        conn.execute("INSERT OR REPLACE INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)", (u, s_rec.get("password_hash", "")))
        conn.commit(); conn.close()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT username, password_hash, account_locked FROM users WHERE username = ?", (u,))
    row = c.fetchone(); conn.close()
    return {"username": row[0], "password_hash": row[1], "account_locked": int(row[2])} if row else None

def db_create_user(username: str, password: str):
    u = username.strip().lower()
    if is_account_already_registered(u): raise ValueError("Already registered.")
    pwd_hash = hash_password(password)
    conn = sqlite3.connect(DB_FILE)
    conn.execute("INSERT INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)", (u, pwd_hash))
    conn.commit(); conn.close(); ensure_user_flags(u)
    return {u: {"password_hash": pwd_hash, "account_locked": True}}

def db_update_password(username: str, new_password: str):
    u = username.strip().lower()
    pwd_hash = hash_password(new_password)
    conn = sqlite3.connect(DB_FILE)
    conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (pwd_hash, u))
    conn.commit(); conn.close()
    return pwd_hash

# ============================================
# 📊 HELPERS
# ============================================
def safe_parse_amount(raw_amt) -> float:
    if raw_amt is None: return 0.0
    if isinstance(raw_amt, (int, float)): return float(raw_amt)
    cleaned = re.sub(r"[^0-9.]", "", str(raw_amt).strip())
    try: return float(cleaned) if cleaned else 0.0
    except: return 0.0

def format_display_name(username: str) -> str:
    u = (username or "").strip()
    return u.split("@", 1)[0] if "@" in u else u

def format_english_datetime(dt_value=None) -> str:
    if dt_value is None: dt_obj = datetime.now(GST)
    elif isinstance(dt_value, datetime): dt_obj = dt_value
    else:
        parsed = pd.to_datetime(str(dt_value).strip(), errors="coerce")
        dt_obj = parsed.to_pydatetime() if not pd.isna(parsed) else datetime.now(GST)
    return dt_obj.strftime("%d %b %Y %H:%M:%S")

def translate_to_english_label(text: str, default_label: str = "Expense") -> str:
    raw = (text or "").strip()
    if not raw: return default_label
    mapping = {"ചായ": "Tea", "കാപ്പി": "Coffee", "ഭക്ഷണം": "Food", "ചിക്കൻ": "Chicken", "മീൻ": "Fish", "ബിരിയാണി": "Biryani", "കട": "Shop", "യാത്ര": "Travel", "പെട്രോൾ": "Petrol", "വാടക": "Rent"}
    for k, v in mapping.items():
        if k in raw.lower(): return v
    cleaned = re.sub(r"[^\x00-\x7F]+", "", raw).strip()
    return cleaned if cleaned else default_label

def categorize_item_label(item_str: str) -> str:
    low = str(item_str or "").lower()
    if any(w in low for w in ["food", "tea", "coffee", "biryani", "meal", "ഭക്ഷണം", "ചായ", "ഹോട്ടൽ"]): return "Food"
    elif any(w in low for w in ["shop", "store", "grocery", "കട", "സാധനങ്ങൾ"]): return "Shop"
    elif any(w in low for w in ["fish", "meat", "chicken", "മീൻ", "ഇറച്ചി"]): return "Fish"
    elif any(w in low for w in ["travel", "petrol", "taxi", "യാത്ര", "പെട്രോൾ"]): return "Travel"
    elif any(w in low for w in ["rent", "room", "വാടക"]): return "Rent"
    return "Others"

def scan_receipt_with_ai(image_file):
    if not GROQ_API_KEY: return {"error": "GROQ_API_KEY missing."}
    try:
        img_bytes = image_file.getvalue() if hasattr(image_file, "getvalue") else image_file.read()
        base64_image = base64.b64encode(img_bytes).decode("utf-8")
        client = Groq(api_key=GROQ_API_KEY)
        prompt = """Extract ALL expense line items from this receipt. Return ONLY JSON: {"items": [{"item": "Name", "amount": 50, "category": "Food"}]}"""
        
        for v_model in VISION_GROQ_MODELS:
            try:
                response = client.chat.completions.create(
                    model=v_model,
                    messages=[{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}]}],
                    temperature=0.1
                )
                result_text = response.choices[0].message.content.strip()
                json_match = re.search(r"\{.*\}", result_text, re.DOTALL)
                parsed = json.loads(json_match.group(0) if json_match else result_text)
                items = parsed.get("items", []) if isinstance(parsed, dict) else []
                return {"items": [{"item": translate_to_english_label(str(r.get("item", ""))), "amount": safe_parse_amount(r.get("amount")), "category": categorize_item_label(str(r.get("item", "")))} for r in items if safe_parse_amount(r.get("amount")) > 0]}
            except Exception as e:
                if "model_not_found" in str(e).lower() or "404" in str(e): continue
                raise
        return {"error": "No vision model available."}
    except Exception as e: return {"error": str(e)}

def send_whatsapp_auto(msg):
    try:
        client = Client(st.secrets.get("TWILIO_ACCOUNT_SID"), st.secrets.get("TWILIO_AUTH_TOKEN"))
        client.messages.create(from_=st.secrets.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886"), body=msg, to=f'whatsapp:+{WA_PHONE}')
    except: pass

def save_single_sheet_row(item, amount, category="Others", entry_type="Debit", entry_date=None):
    curr_u = (st.session_state.get("user", "") or "").strip().lower()
    if not get_user_flags(curr_u).get("sheet_enabled", True): return False, "Sheet off.", None
    payload = {"action": "add_entry", "item": translate_to_english_label(item), "amount": amount, "category": category, "type": entry_type, "date": format_english_datetime(entry_date), "sender": curr_u}
    if DIRECT_WEB_APP_URL: requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)
    return True, "Saved", 0.0

def add_new_entry(item, amount, category="Others", type="Debit", entry_date=None):
    try:
        curr_u = (st.session_state.get("user", "") or "").strip().lower()
        if not get_user_flags(curr_u).get("sheet_enabled", True): return False, "Sheet access is off."
        amt_num = safe_parse_amount(amount)
        if amt_num <= 0: return False, "⚠️ Amount must be > 0."
        
        eng_item = translate_to_english_label(item)
        eng_date = format_english_datetime(entry_date)
        payload = {"action": "add_entry", "item": eng_item, "amount": amt_num, "category": category, "type": type, "date": eng_date, "sender": curr_u}
        if DIRECT_WEB_APP_URL: requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)
        
        send_whatsapp_auto(f"✅ Saved: {eng_item} - ₹{amt_num:,.2f}")
        return True, f"Saved: {eng_item} - ₹{amt_num:,.2f}"
    except Exception as e: return False, str(e)

def add_bulk_entries(items_list):
    try:
        saved = []
        for row in items_list:
            ok, msg = add_new_entry(row.get("item"), row.get("amount"), row.get("category"), "Debit", None)
            if ok: saved.append(msg)
        return True, f"Saved {len(saved)} items."
    except Exception as e: return False, str(e)

def build_full_financial_context(df_exp):
    bal = float(df_exp["Credit"].sum() - df_exp["Debit"].sum()) if not df_exp.empty else 0.0
    return f"Balance: ₹{bal:,.2f}"

@st.cache_data(ttl=45)
def load_data(csv_url="", current_user="", sheet_enabled=True, cache_buster=0):
    if not sheet_enabled or not DIRECT_WEB_APP_URL: return pd.DataFrame()
    try:
        resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "get_user_data", "sender": current_user}, timeout=15)
        res = resp.json()
        if res.get("ok") and res.get("rows"):
            df = pd.DataFrame(res["rows"])
            df['Debit'] = pd.to_numeric(df.get('Debit', 0), errors='coerce').fillna(0)
            df['Credit'] = pd.to_numeric(df.get('Credit', 0), errors='coerce').fillna(0)
            return df
    except: pass
    return pd.DataFrame()

def refresh_user_sheet_cache(): st.cache_data.clear()

# --- 🔒 LOGIN & SIGN UP ---
if 'auth' not in st.session_state: st.session_state.auth, st.session_state.user = False, ""
if "pending_entry" not in st.session_state: st.session_state.pending_entry = None
if "ai_chat_history" not in st.session_state: st.session_state.ai_chat_history = []
if "scanned_receipt_items" not in st.session_state: st.session_state.scanned_receipt_items = []
if "current_balance" not in st.session_state: st.session_state.current_balance = 0.0

if not st.session_state.auth:
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.subheader("💎 PAICHI EXPENSES LOGIN")
        l_user = st.text_input("📧 Email").strip().lower()
        l_pass = st.text_input("🔑 Password", type="password")
        if st.button("LOGIN 🔓"):
            user = db_get_user(l_user)
            if user and user["password_hash"] == hash_password(l_pass):
                st.session_state.auth = True; st.session_state.user = l_user; st.rerun()
            else: st.error("❌ Invalid credentials.")

else:
    user_flags = get_user_flags(st.session_state.user)
    df = load_data(DIRECT_WEB_APP_URL, st.session_state.user, user_flags["sheet_enabled"])
    bal = float(df['Credit'].sum() - df['Debit'].sum()) if not df.empty else 0.0

    st.sidebar.write(f"👤 {st.session_state.user}")
    page = st.sidebar.radio("Menu", ["🏠 Dashboard", "💰 Add Entry", "🤖 AI Chat"])
    if st.sidebar.button("Logout"):
        st.session_state.auth = False; st.rerun()

    if page == "💰 Add Entry":
        st.title("Add Entry 📸 / 🎙️")
        
        uploaded = st.file_uploader("Upload Receipt", type=["jpg", "png"])
        if uploaded and st.button("Scan Receipt"):
            res = scan_receipt_with_ai(uploaded)
            if "error" in res: st.error(res["error"])
            else: st.session_state.scanned_receipt_items = res.get("items", [])
            
        if st.session_state.scanned_receipt_items:
            st.write("### Scanned Items:")
            for i, item in enumerate(st.session_state.scanned_receipt_items):
                st.write(f"- {item['item']}: ₹{item['amount']}")
            if st.button("Save All to Sheet"):
                ok, msg = add_bulk_entries(st.session_state.scanned_receipt_items)
                if ok: st.success(msg); st.session_state.scanned_receipt_items = []; st.rerun()
                else: st.error(msg)

        with st.form("manual_entry"):
            it = st.text_input("Description")
            am = st.number_input("Amount", min_value=1.0)
            if st.form_submit_button("SAVE"):
                ok, msg = add_new_entry(it, am, "Others", "Debit")
                if ok: st.success(msg); st.rerun()
                else: st.error(msg)

    elif page == "🤖 AI Chat":
        st.title("AI Chat")
        
        # Confirmation UI
        if st.session_state.pending_entry:
            st.warning(f"Entry: {st.session_state.pending_entry['item']} - ₹{st.session_state.pending_entry['amount']}. Save?")
            c1, c2 = st.columns(2)
            if c1.button("✅ Yes"): 
                ok, msg = add_new_entry(**st.session_state.pending_entry); st.success(msg) if ok else st.error(msg)
                st.session_state.pending_entry = None; st.rerun()
            if c2.button("❌ No"): 
                st.session_state.pending_entry = None; st.rerun()

        for msg in st.session_state.ai_chat_history: st.chat_message(msg["role"]).write(msg["content"])

        prompt = st.chat_input("Type or speak...")
        if prompt:
            st.session_state.ai_chat_history.append({"role": "user", "content": prompt})
            client = Groq(api_key=GROQ_API_KEY)
            router_sys = 'If user wants to add expense, reply ONLY JSON: {"action":"prepare_entry","item":"Name","amount":10,"category":"Food"}. Else reply with JSON: {"action":"answer","reply":"your text"}'
            
            try:
                resp = client.chat.completions.create(model=TEXT_GROQ_MODEL, messages=[{"role": "system", "content": router_sys}, {"role": "user", "content": prompt}])
                parsed = json.loads(re.search(r"\{.*\}", resp.choices[0].message.content, re.DOTALL).group(0))
                
                if parsed.get("action") == "prepare_entry":
                    st.session_state.pending_entry = {"item": parsed["item"], "amount": parsed["amount"], "category": parsed["category"], "type": "Debit", "entry_date": None}
                    st.rerun()
                else:
                    st.session_state.ai_chat_history.append({"role": "assistant", "content": parsed.get("reply")})
            except: st.error("AI Error")

    elif page == "🏠 Dashboard":
        st.title("Dashboard")
        st.metric("Balance", f"₹{bal:,.2f}")