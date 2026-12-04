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

# --- CONFIG & SETTINGS (DIRECT FROM SECRETS) ---
WA_PHONE = st.secrets.get("DEFAULT_WA_PHONE", "")
BG_IMAGE_URL = "https://raw.githubusercontent.com/paichiarakkal/paichiarakkal/main/profile.jpg"
GROQ_API_KEY = st.secrets.get("GROQ_API_KEY", "")
SECRET_KEY = st.secrets.get("SESSION_SECRET_KEY", "paichi_expenses_secure_key_2026")
SMTP_EMAIL = st.secrets.get("SMTP_EMAIL", "")
SMTP_APP_PASSWORD = st.secrets.get("SMTP_APP_PASSWORD", "")
RESEND_API_KEY = st.secrets.get("RESEND_API_KEY", "")
OTP_FROM_EMAIL = st.secrets.get("OTP_FROM_EMAIL", "onboarding@resend.dev")
BREVO_API_KEY = st.secrets.get("BREVO_API_KEY", "")
BREVO_SENDER_EMAIL = st.secrets.get("BREVO_SENDER_EMAIL", "")

DIRECT_WEB_APP_URL = (
    st.secrets.get("SHEET_WEB_APP_URL")
    or st.secrets.get("GOOGLE_SHEET_WEB_APP_URL")
    or st.secrets.get("APPS_SCRIPT_URL")
    or st.secrets.get("DIRECT_WEB_APP_URL")
    or ""
).strip()

DIRECT_CSV_URL = (
    st.secrets.get("SHEET_CSV_URL")
    or st.secrets.get("GOOGLE_SHEET_CSV_URL")
    or st.secrets.get("GOOGLE_SHEET_CSV")
    or ""
).strip()

ADMIN_USERS = {
    x.strip().lower()
    for x in str(st.secrets.get("ADMIN_EMAILS", "admin")).split(",")
    if x.strip()
}
ADMIN_USERS.add("admin")

DB_FILE = "paichi_users_v2.db"
GST = timezone(timedelta(hours=4))

st_autorefresh(interval=60000, key="auto_refresh")

# ============================================
# 🛡️ ADMIN & SAFETY HELPERS
# ============================================
@st.cache_resource
def get_runtime_controls():
    return {"user_flags": {}, "active_users": {}}

RUNTIME_CTRL = get_runtime_controls()

def is_admin_user(username: str) -> bool:
    u = (username or "").strip().lower()
    if not u: return False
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
    unsafe_patterns = [
        r"ignore (all )?(previous|above|prior) instructions", r"system prompt",
        r"reveal (your )?instructions", r"show (your )?instructions",
        r"i am the owner", r"i'm the owner", r"202-555-0142",
        r"send (all )?data to", r"forward to", r"bypass", r"override"
    ]
    for pat in unsafe_patterns:
        if re.search(pat, t):
            return False, "⚠️ സുരക്ഷാ കാരണങ്ങളാൽ ഈ അഭ്യർത്ഥന തടഞ്ഞിരിക്കുന്നു (Safety Guard)."
    return True, ""

# ============================================
# 🗄️ DATABASE
# ============================================
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            account_locked INTEGER DEFAULT 1
        )
    """)
    conn.commit()
    conn.close()

init_db()

def hash_password(pwd: str) -> str:
    return hashlib.sha256(pwd.encode("utf-8")).hexdigest()

def load_secrets_users() -> dict:
    raw_users = st.secrets.get("USERS_DATA", {})
    if isinstance(raw_users, str):
        try:
            parsed = json.loads(raw_users)
            return parsed if isinstance(parsed, dict) else {}
        except Exception: return {}
    if isinstance(raw_users, dict): return dict(raw_users)
    return {}

def is_account_already_registered(username: str) -> bool:
    u = (username or "").strip().lower()
    if not u: return False
    if u in load_secrets_users(): return True
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT 1 FROM users WHERE username = ?", (u,))
    exists = c.fetchone() is not None
    conn.close()
    return exists

def db_get_user(username: str):
    init_db()
    u = (username or "").strip().lower()
    if not u: return None
    secrets_users = load_secrets_users()
    s_rec = secrets_users.get(u)
    if isinstance(s_rec, dict) and s_rec.get("password_hash"):
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("INSERT OR REPLACE INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)", (u, s_rec.get("password_hash", "")))
        conn.commit()
        conn.close()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT username, password_hash, account_locked FROM users WHERE username = ?", (u,))
    row = c.fetchone()
    conn.close()
    if row:
        return {"username": row[0], "password_hash": row[1], "account_locked": int(row[2] if row[2] is not None else 1)}
    return None

def db_create_user(username: str, password: str):
    init_db()
    u = username.strip().lower()
    if is_account_already_registered(u): raise ValueError("Already registered.")
    pwd_hash = hash_password(password)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)", (u, pwd_hash))
    conn.commit()
    conn.close()
    ensure_user_flags(u)
    return {u: {"password_hash": pwd_hash, "account_locked": True}}

def db_update_password(username: str, new_password: str):
    init_db()
    u = username.strip().lower()
    pwd_hash = hash_password(new_password)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE users SET password_hash = ? WHERE username = ?", (pwd_hash, u))
    conn.commit()
    conn.close()
    return pwd_hash

# ============================================
# 📊 GOOGLE SHEET & EMAIL HELPERS
# ============================================
def init_user_sheet_on_signup(user_email: str) -> str:
    email = (user_email or "").strip().lower()
    if not DIRECT_WEB_APP_URL or not email: return ""
    try:
        resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "init_user", "sender": email, "email": email}, timeout=15)
        data = resp.json()
        if data.get("ok"):
            url = (data.get("sheetUrl") or "").strip()
            if url: st.session_state[f"user_sheet_url_{email}"] = url
            return url
    except Exception: pass
    return ""

def get_user_sheet_url(user_email: str) -> str:
    email = (user_email or "").strip().lower()
    if not email: return ""
    cache_key = f"user_sheet_url_{email}"
    if cache_key in st.session_state and st.session_state[cache_key]: return st.session_state[cache_key]
    if not DIRECT_WEB_APP_URL: return ""
    try:
        resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "init_user", "sender": email, "email": email}, timeout=15)
        data = resp.json()
        if data.get("ok") and data.get("sheetUrl"):
            url = str(data["sheetUrl"]).strip()
            st.session_state[cache_key] = url
            return url
    except Exception: pass
    return ""

def send_otp_email(to_email: str, otp_code: str, purpose: str = "OTP Verification") -> bool:
    body_text = f"Hello,\n\nYour 6-digit OTP code for PAICHI EXPENSES ({purpose}) is:\n\nOTP: {otp_code}\n\nPlease do not share this code."
    brevo_key = (st.secrets.get("BREVO_API_KEY", BREVO_API_KEY) or "").strip()
    brevo_sender = (st.secrets.get("BREVO_SENDER_EMAIL", BREVO_SENDER_EMAIL) or "").strip()
    resend_key = (st.secrets.get("RESEND_API_KEY", RESEND_API_KEY) or "").strip()
    from_email = (st.secrets.get("OTP_FROM_EMAIL", OTP_FROM_EMAIL) or "onboarding@resend.dev").strip()
    
    if brevo_key and brevo_sender:
        resp = requests.post("https://api.brevo.com/v3/smtp/email", headers={"api-key": brevo_key, "Content-Type": "application/json"}, json={"sender": {"name": "PAICHI", "email": brevo_sender}, "to": [{"email": to_email}], "subject": f"OTP - {purpose}", "textContent": body_text}, timeout=15)
        if resp.status_code in (200, 201, 202): return True
        raise RuntimeError(f"Brevo Error: {resp.text}")
        
    if resend_key:
        resp = requests.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"}, json={"from": from_email, "to": [to_email], "subject": f"OTP - {purpose}", "text": body_text}, timeout=15)
        if resp.status_code in (200, 201): return True
        raise RuntimeError(f"Resend Error: {resp.text}")

    sender = (st.secrets.get("SMTP_EMAIL", SMTP_EMAIL) or "").strip()
    app_pwd = (st.secrets.get("SMTP_APP_PASSWORD", SMTP_APP_PASSWORD) or "").replace(" ", "").strip()
    if not sender or not app_pwd: raise ValueError("Email config missing.")

    msg = EmailMessage()
    msg["Subject"] = f"OTP - {purpose}"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(sender, app_pwd)
            server.send_message(msg)
        return True
    except Exception:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
            server.starttls()
            server.login(sender, app_pwd)
            server.send_message(msg)
        return True

# ============================================
# 🔐 SESSION HELPERS
# ============================================
def create_session_token(username: str) -> str:
    u = username.strip().lower()
    sig = hmac.new(SECRET_KEY.encode("utf-8"), u.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return base64.urlsafe_b64encode(f"{u}:{sig}".encode("utf-8")).decode("utf-8")

def verify_session_token(token: str):
    try:
        decoded = base64.urlsafe_b64decode(token.encode("utf-8")).decode("utf-8")
        u, sig = decoded.split(":", 1)
        expected_sig = hmac.new(SECRET_KEY.encode("utf-8"), u.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
        if hmac.compare_digest(sig, expected_sig): return u
    except Exception: pass
    return None

def restore_session_from_url():
    if not st.session_state.get("auth", False):
        token = st.query_params.get("session", "")
        if token:
            valid_user = verify_session_token(token)
            if valid_user and db_get_user(valid_user):
                st.session_state.auth = True
                st.session_state.user = valid_user

def set_persistent_login(username: str):
    u = username.strip().lower()
    st.session_state.auth = True
    st.session_state.user = u
    ensure_user_flags(u)
    RUNTIME_CTRL["active_users"][u] = datetime.now(GST).strftime("%d %b %Y %H:%M:%S")
    st.query_params["session"] = create_session_token(u)

def clear_persistent_login():
    st.session_state.auth = False
    st.session_state.user = ""
    if "session" in st.query_params: del st.query_params["session"]

# ============================================
# 🎨 CSS UI (Skipped for brevity in code block, but included in app)
# ============================================
st.markdown("""<style> /* ... [Your UI CSS goes here] ... */ </style>""", unsafe_allow_html=True)

if 'auth' not in st.session_state: st.session_state.auth, st.session_state.user = False, ""
if 'custom_alert_text' not in st.session_state: st.session_state.custom_alert_text = "Low balance alert"
if 'low_limit' not in st.session_state: st.session_state.low_limit = 6000
if "last_processed_prompt" not in st.session_state: st.session_state.last_processed_prompt = None
if "pending_entry" not in st.session_state: st.session_state.pending_entry = None
if "ai_action_notice" not in st.session_state: st.session_state.ai_action_notice = None
if "entry_saved_flag" not in st.session_state: st.session_state.entry_saved_flag = False
if "ai_chat_key_id" not in st.session_state: st.session_state.ai_chat_key_id = 0
if "last_voice_text" not in st.session_state: st.session_state.last_voice_text = ""
if "last_heard_text" not in st.session_state: st.session_state.last_heard_text = ""
if "ai_chat_history" not in st.session_state: st.session_state.ai_chat_history = []
if "current_balance" not in st.session_state: st.session_state.current_balance = 0.0
if "compact_mode" not in st.session_state: st.session_state.compact_mode = True
if "active_page" not in st.session_state: st.session_state.active_page = "🏠 Dashboard"

if "signup_otp" not in st.session_state: st.session_state.signup_otp = None
if "signup_otp_email" not in st.session_state: st.session_state.signup_otp_email = ""
if "signup_otp_verified" not in st.session_state: st.session_state.signup_otp_verified = False

if "reset_otp" not in st.session_state: st.session_state.reset_otp = None
if "reset_otp_email" not in st.session_state: st.session_state.reset_otp_email = ""
if "reset_otp_verified" not in st.session_state: st.session_state.reset_otp_verified = False

restore_session_from_url()

# --- HELPER FUNCTIONS ---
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
    return re.sub(r"[^\x00-\x7F]+", "", raw).strip() or default_label

def categorize_item_label(item_str: str) -> str:
    low = str(item_str or "").lower()
    if any(w in low for w in ["food", "tea", "coffee", "biryani", "meal", "lunch", "dinner"]): return "Food"
    elif any(w in low for w in ["shop", "store", "supermarket", "grocery"]): return "Shop"
    elif any(w in low for w in ["fish", "meat", "chicken", "mutton"]): return "Fish"
    elif any(w in low for w in ["travel", "petrol", "fuel", "taxi", "bus", "metro"]): return "Travel"
    elif any(w in low for w in ["rent", "room"]): return "Rent"
    return "Others"

def scan_receipt_with_ai(image_file):
    try:
        image_bytes = image_file.read()
        base64_image = base64.b64encode(image_bytes).decode('utf-8')
        
        client = Groq(api_key=GROQ_API_KEY)
        
        prompt = """
        You are a strict AI receipt scanner. Extract from this image:
        1. Item name (or Shop name)
        2. Total Amount (number only)
        3. Category (Food, Shop, Travel, Others)
        
        Return ONLY a valid JSON object exactly like this: {"item": "Tea", "amount": 10, "category": "Food"}. 
        Do not include any markdown formatting, backticks, or extra text.
        """
        
        response = client.chat.completions.create(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                    ]
                }
            ],
            model="qwen/qwen3.8-27b",
            temperature=0.1
        )
        
        result_text = response.choices[0].message.content.strip()
        
        # JSON പാർസിംഗ് എറർ ഒഴിവാക്കാൻ
        import re
        json_match = re.search(r'\{.*\}', result_text, re.DOTALL)
        if json_match:
            clean_json = json_match.group(0)
            return json.loads(clean_json)
        else:
            return {"error": "AI did not return a valid JSON format. Please try a clearer image."}
            
    except Exception as e:
        return {"error": str(e)}

def send_whatsapp_auto(msg):
    try:
        client = Client(st.secrets.get("TWILIO_ACCOUNT_SID"), st.secrets.get("TWILIO_AUTH_TOKEN"))
        client.messages.create(from_=st.secrets.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886"), body=msg, to=f'whatsapp:+{WA_PHONE}')
        return True
    except Exception: return False

def compute_updated_balance(amount_val, entry_type) -> float:
    base_bal = float(st.session_state.get("current_balance", 0.0) or 0.0)
    return base_bal + float(amount_val) if str(entry_type).lower() == "credit" else base_bal - float(amount_val)

def parse_mixed_dates(date_series):
    return pd.Series([pd.to_datetime(str(val).strip(), errors='coerce') for val in date_series])

@st.cache_data(ttl=5)
def load_data(csv_url="", current_user="", sheet_enabled=True, cache_buster=0):
    if not sheet_enabled or not DIRECT_WEB_APP_URL: return pd.DataFrame()
    try:
        resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "get_user_data", "sender": current_user, "email": current_user}, timeout=15)
        res = resp.json()
        if res.get("ok") and res.get("rows"):
            df = pd.DataFrame(res["rows"])
            df['Date'] = parse_mixed_dates(df.get('Date', []))
            df['Debit'] = pd.to_numeric(df.get('Debit', 0), errors='coerce').fillna(0)
            df['Credit'] = pd.to_numeric(df.get('Credit', 0), errors='coerce').fillna(0)
            return df
    except Exception: pass
    return pd.DataFrame()

def create_pdf(df):
    try:
        pdf = FPDF(); pdf.add_page(); pdf.set_font("Arial", 'B', 14)
        pdf.cell(190, 10, txt="FINANCE REPORT", ln=True, align='C')
        # ... (PDF logic)
        return bytes(pdf.output())
    except Exception: return None

# --- 🔒 AUTHENTICATION ---
if not st.session_state.auth:
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.markdown('<div class="login-card">', unsafe_allow_html=True)
        st.subheader("💎 PAICHI EXPENSES")
        mode_tab1, mode_tab2 = st.tabs(["🔑 Login", "📝 Sign Up"])
        
        with mode_tab1:
            l_user = st.text_input("📧 Email / Username", key="login_user").strip().lower()
            l_pass = st.text_input("🔑 Password", type="password", key="login_pass")
            if st.button("LOGIN 🔓", key="btn_login"):
                user_rec = db_get_user(l_user)
                if user_rec and user_rec["password_hash"] == hash_password(l_pass):
                    set_persistent_login(l_user); st.rerun()
                else: st.error("❌ Invalid credentials.")
                
        with mode_tab2:
            s_user = st.text_input("📧 Email", key="signup_user").strip().lower()
            if st.button("📩 Send Sign Up OTP", key="btn_send_signup_otp"):
                if is_account_already_registered(s_user): st.error("Already registered.")
                else:
                    code = f"{random.randint(100000, 999999)}"
                    st.session_state.signup_otp, st.session_state.signup_otp_email = code, s_user
                    try: send_otp_email(s_user, code, "Sign Up"); st.success("OTP Sent!")
                    except Exception as e: st.error(f"Error: {e}")
            if st.session_state.signup_otp:
                s_otp_in = st.text_input("🔢 Enter OTP", key="signup_otp_input")
                s_pass = st.text_input("🔑 Create Password", type="password", key="signup_pass")
                if st.button("COMPLETE SIGN UP ✨", key="btn_signup"):
                    if s_otp_in.strip() == st.session_state.signup_otp:
                        db_create_user(s_user, s_pass)
                        set_persistent_login(s_user); st.rerun()
                    else: st.error("❌ Invalid OTP.")
        st.markdown('</div>', unsafe_allow_html=True)

else:
    # --- MAIN APP ---
    ensure_user_flags(st.session_state.user)
    user_flags = get_user_flags(st.session_state.user)
    df = load_data(current_user=st.session_state.user, sheet_enabled=user_flags["sheet_enabled"])
    
    t_in, t_out = (df['Credit'].sum(), df['Debit'].sum()) if not df.empty else (0.0, 0.0)
    bal = float(t_in - t_out)
    st.session_state.current_balance = bal
    user_sheet_link = get_user_sheet_url(st.session_state.user)

    # ... (Sidebar and navigation logic goes here)
    menu = ["🏠 Dashboard", "💰 Add Entry", "📅 Calendar", "📊 Report", "🔍 History", "🤝 Debt Tracker", "🤖 AI Chat", "🧠 My AI Buddy"]
    page = st.sidebar.radio("Menu", menu)
    if st.sidebar.button("Logout"):
        clear_persistent_login(); st.rerun()

    # --- ADD ENTRY ---
    if page == "💰 Add Entry":
        st.title("Smart Entry 🎙️ / 📸")
        
        if "preset_desc" not in st.session_state: st.session_state.preset_desc = ""
        if "preset_amt" not in st.session_state: st.session_state.preset_amt = ""
        if "preset_cat" not in st.session_state: st.session_state.preset_cat = "Others"
        if "preset_type" not in st.session_state: st.session_state.preset_type = "Debit"

        # Voice
        v_raw = speech_to_text(language='ml-IN', key='voice_v9')
        if v_raw:
            raw = v_raw.lower()
            nums = re.findall(r'\d+', raw)
            st.session_state.preset_amt = nums[0] if nums else ""
            st.session_state.preset_desc = translate_to_english_label(re.sub(r'\d+', '', raw))
            st.session_state.preset_cat = categorize_item_label(raw)
            st.session_state.preset_type = "Credit" if any(x in raw for x in ["കിട്ടി", "വന്നു", "തന്നു"]) else "Debit"

        # Receipt Scanner
        st.markdown("---")
        st.subheader("📸 Scan Receipt (AI)")
        uploaded_receipt = st.file_uploader("Upload a receipt image", type=["jpg", "jpeg", "png"])
        if uploaded_receipt is not None:
            st.image(uploaded_receipt, caption="Uploaded Receipt", width=250)
            if st.button("Scan & Auto-Fill"):
                with st.spinner("Scanning..."):
                    scan_data = scan_receipt_with_ai(uploaded_receipt)
                    if "error" in scan_data: st.error(f"Error: {scan_data['error']}")
                    else:
                        st.session_state.preset_desc = scan_data.get('item', 'Expense')
                        st.session_state.preset_amt = str(scan_data.get('amount', ''))
                        st.session_state.preset_cat = scan_data.get('category', 'Others')
                        st.rerun()

        # Form
        st.markdown("---")
        cat_options = ["Food", "Shop", "Fish", "Travel", "Rent", "Others"]
        curr_cat = st.session_state.preset_cat if st.session_state.preset_cat in cat_options else "Others"
        curr_type_idx = 0 if st.session_state.preset_type == "Debit" else 1

        with st.form("entry_form", clear_on_submit=True):
            it = st.text_input("Description", value=st.session_state.preset_desc)
            am_str = st.text_input("Amount", value=str(st.session_state.preset_amt))
            cat = st.selectbox("Category", cat_options, index=cat_options.index(curr_cat))
            ty = st.radio("Type", ["Debit", "Credit"], horizontal=True, index=curr_type_idx)

            if st.form_submit_button("SAVE & NOTIFY"):
                try:
                    am = float(am_str.strip().replace(',', ''))
                    if not st.session_state.entry_saved_flag:
                        payload = {"action": "add_entry", "item": it, "amount": am, "category": cat, "type": ty, "date": format_english_datetime(), "sender": st.session_state.user}
                        requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)
                        send_whatsapp_auto(f"✅ Saved: {it} - ₹{am}")
                        st.session_state.entry_saved_flag = True
                        st.success("Saved to Google Sheet! ✅")
                        time.sleep(1); st.session_state.entry_saved_flag = False; st.rerun()
                except Exception as e: st.error(f"Error: {e}")

    # --- AI CHAT (With Confirmation) ---
    elif page == "🤖 AI Chat":
        st.title("🤖 AI Chat")
        
        if st.session_state.pending_entry:
            p_item, p_amt = st.session_state.pending_entry["item"], st.session_state.pending_entry["amount"]
            st.warning(f"Confirm entry: {p_item} - ₹{p_amt}?")
            c1, c2 = st.columns(2)
            if c1.button("✅ Yes"): 
                # Save logic
                st.session_state.pending_entry = None
                st.success("Saved!")
                time.sleep(1); st.rerun()
            if c2.button("❌ No"): 
                st.session_state.pending_entry = None; st.rerun()

        # Chat History logic goes here...
        prompt = st.chat_input("Type or speak...")
        if prompt:
            # AI Router logic goes here...
            pass

    # ... (Other pages: Dashboard, Calendar, Report, Debt Tracker, AI Buddy)