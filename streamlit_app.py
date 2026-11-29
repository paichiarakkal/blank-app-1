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

# --- STREAMLIT UI SETUP ---
st.set_page_config(page_title="PAICHI EXPENSES AI", layout="wide")

# --- CONFIG & SETTINGS (ALL SECRETS SECURED) ---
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
N8N_WEBHOOK_URL = st.secrets.get("N8N_WEBHOOK_URL", "")
DB_FILE = "paichi_users_v2.db"

# --- TIMEZONE SETUP (GST - Dubai Time) ---
GST = timezone(timedelta(hours=4))

st_autorefresh(interval=60000, key="auto_refresh")

# ============================================
# DATABASE + ST.SECRETS USER STORE (DATA ISOLATION)
# ============================================
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            sheet_url TEXT DEFAULT '',
            csv_url TEXT DEFAULT '',
            links_locked INTEGER DEFAULT 0,
            account_locked INTEGER DEFAULT 1
        )
    """)
    c.execute("PRAGMA table_info(users)")
    existing_cols = [col[1] for col in c.fetchall()]
    if "sheet_url" not in existing_cols:
        c.execute("ALTER TABLE users ADD COLUMN sheet_url TEXT DEFAULT ''")
    if "csv_url" not in existing_cols:
        c.execute("ALTER TABLE users ADD COLUMN csv_url TEXT DEFAULT ''")
    if "links_locked" not in existing_cols:
        c.execute("ALTER TABLE users ADD COLUMN links_locked INTEGER DEFAULT 0")
    if "account_locked" not in existing_cols:
        c.execute("ALTER TABLE users ADD COLUMN account_locked INTEGER DEFAULT 1")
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
        except Exception:
            return {}
    if isinstance(raw_users, dict):
        return dict(raw_users)
    return {}

def is_account_already_registered(username: str) -> bool:
    u = (username or "").strip().lower()
    if not u:
        return False
    if u in load_secrets_users():
        return True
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
    if not u:
        return None

    secrets_users = load_secrets_users()
    s_rec = secrets_users.get(u)
    if isinstance(s_rec, dict) and s_rec.get("password_hash"):
        sheet_val = (s_rec.get("sheet_url") or "").strip()
        csv_val = (s_rec.get("csv_url") or "").strip()
        locked_val = 1 if (sheet_val or csv_val or s_rec.get("links_locked")) else 0
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO users (username, password_hash, sheet_url, csv_url, links_locked, account_locked)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(username) DO UPDATE SET
                password_hash = excluded.password_hash,
                sheet_url = CASE WHEN users.sheet_url != '' THEN users.sheet_url ELSE excluded.sheet_url END,
                csv_url = CASE WHEN users.csv_url != '' THEN users.csv_url ELSE excluded.csv_url END,
                links_locked = CASE WHEN users.links_locked = 1 OR excluded.links_locked = 1 THEN 1 ELSE 0 END,
                account_locked = 1
            """,
            (u, s_rec.get("password_hash", ""), sheet_val, csv_val, locked_val)
        )
        conn.commit()
        c.execute("SELECT username, password_hash, sheet_url, csv_url, links_locked, account_locked FROM users WHERE username = ?", (u,))
        row = c.fetchone()
        conn.close()
        if row:
            s_url_db = row[2] or ""
            c_url_db = row[3] or ""
            is_locked = 1 if (s_url_db or c_url_db or int(row[4] or 0) == 1) else 0
            return {
                "username": row[0],
                "password_hash": row[1],
                "sheet_url": s_url_db,
                "csv_url": c_url_db,
                "links_locked": is_locked,
                "account_locked": int(row[5] if row[5] is not None else 1)
            }

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT username, password_hash, sheet_url, csv_url, links_locked, account_locked FROM users WHERE username = ?", (u,))
    row = c.fetchone()
    conn.close()
    if row:
        s_url_db = row[2] or ""
        c_url_db = row[3] or ""
        is_locked = 1 if (s_url_db or c_url_db or int(row[4] or 0) == 1) else 0
        return {
            "username": row[0],
            "password_hash": row[1],
            "sheet_url": s_url_db,
            "csv_url": c_url_db,
            "links_locked": is_locked,
            "account_locked": int(row[5] if row[5] is not None else 1)
        }
    return None

def db_create_user(username: str, password: str, sheet_url: str = "", csv_url: str = ""):
    init_db()
    u = username.strip().lower()
    if is_account_already_registered(u):
        raise ValueError("This Google/email account is already registered and locked.")
    pwd_hash = hash_password(password)
    s_url = (sheet_url or "").strip()
    c_url = (csv_url or "").strip()
    locked_flag = 1 if (s_url or c_url) else 0
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "INSERT INTO users (username, password_hash, sheet_url, csv_url, links_locked, account_locked) VALUES (?, ?, ?, ?, ?, 1)",
        (u, pwd_hash, s_url, c_url, locked_flag)
    )
    conn.commit()
    conn.close()
    return {
        u: {
            "password_hash": pwd_hash,
            "sheet_url": s_url,
            "csv_url": c_url,
            "links_locked": bool(locked_flag),
            "account_locked": True
        }
    }

def db_bind_links_once(username: str, sheet_url: str = "", csv_url: str = ""):
    init_db()
    u = username.strip().lower()
    existing = db_get_user(u)
    if not existing:
        return False, "Account not found."
    if existing.get("links_locked") == 1 or existing.get("sheet_url") or existing.get("csv_url"):
        return False, "Links are already submitted and permanently locked."

    s_url = (sheet_url or "").strip()
    c_url = (csv_url or "").strip()
    if not s_url and not c_url:
        return False, "Enter at least one link (Web App URL or CSV URL)."

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "UPDATE users SET sheet_url = ?, csv_url = ?, links_locked = 1 WHERE username = ?",
        (s_url, c_url, u)
    )
    conn.commit()
    conn.close()
    return True, "Links submitted and permanently locked."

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
# EMAIL OTP HELPER (BREVO -> RESEND -> SMTP)
# ============================================
def send_otp_email(to_email: str, otp_code: str, purpose: str = "OTP Verification") -> bool:
    brevo_key = (st.secrets.get("BREVO_API_KEY", BREVO_API_KEY) or "").strip()
    brevo_sender = (st.secrets.get("BREVO_SENDER_EMAIL", BREVO_SENDER_EMAIL) or "").strip()
    resend_key = (st.secrets.get("RESEND_API_KEY", RESEND_API_KEY) or "").strip()
    from_email = (st.secrets.get("OTP_FROM_EMAIL", OTP_FROM_EMAIL) or "onboarding@resend.dev").strip()

    body_text = (
        f"Hello,\n\n"
        f"Your 6-digit OTP code for PAICHI EXPENSES ({purpose}) is:\n\n"
        f"OTP: {otp_code}\n\n"
        f"Please do not share this code with anyone."
    )

    if brevo_key and brevo_sender:
        resp = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={
                "api-key": brevo_key,
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            json={
                "sender": {"name": "PAICHI EXPENSES", "email": brevo_sender},
                "to": [{"email": to_email}],
                "subject": f"PAICHI EXPENSES - {purpose} OTP",
                "textContent": body_text
            },
            timeout=15
        )
        if resp.status_code in (200, 201, 202):
            return True
        raise RuntimeError(f"Brevo API Error ({resp.status_code}): {resp.text}")

    if resend_key:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {resend_key}",
                "Content-Type": "application/json"
            },
            json={
                "from": from_email,
                "to": [to_email],
                "subject": f"PAICHI EXPENSES - {purpose} OTP",
                "text": body_text
            },
            timeout=15
        )
        if resp.status_code in (200, 201):
            return True
        raise RuntimeError(f"Resend API Error ({resp.status_code}): {resp.text}")

    sender = (st.secrets.get("SMTP_EMAIL", SMTP_EMAIL) or "").strip()
    app_pwd = (st.secrets.get("SMTP_APP_PASSWORD", SMTP_APP_PASSWORD) or "").replace(" ", "").strip()

    if not sender or not app_pwd:
        raise ValueError("Email provider secrets not configured.")

    msg = EmailMessage()
    msg["Subject"] = f"PAICHI EXPENSES - {purpose} OTP"
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(sender, app_pwd)
            server.send_message(msg)
        return True
    except Exception as ssl_err:
        try:
            with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(sender, app_pwd)
                server.send_message(msg)
            return True
        except Exception as tls_err:
            raise RuntimeError(f"SSL Error: {ssl_err} | TLS Error: {tls_err}")

# ============================================
# SIGNED TOKEN SESSION
# ============================================
def create_session_token(username: str) -> str:
    u = username.strip().lower()
    sig = hmac.new(SECRET_KEY.encode("utf-8"), u.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    raw = f"{u}:{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("utf-8")

def verify_session_token(token: str):
    try:
        decoded = base64.urlsafe_b64decode(token.encode("utf-8")).decode("utf-8")
        u, sig = decoded.split(":", 1)
        expected_sig = hmac.new(SECRET_KEY.encode("utf-8"), u.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
        if hmac.compare_digest(sig, expected_sig):
            return u
    except Exception:
        pass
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
    st.query_params["session"] = create_session_token(u)

def clear_persistent_login():
    st.session_state.auth = False
    st.session_state.user = ""
    if "session" in st.query_params:
        del st.query_params["session"]

# ============================================
# 3D GLASSMORPHISM CSS
# ============================================
st.markdown(f"""
    <style>
    [data-testid="stAppViewContainer"] {{ 
        background-image: linear-gradient(rgba(10, 10, 25, 0.85), rgba(10, 10, 25, 0.95)), url("{BG_IMAGE_URL}"); 
        background-size: cover; background-attachment: fixed; background-position: center;
    }}
    [data-testid="stSidebar"] {{ 
        background: rgba(20, 20, 35, 0.6) !important; backdrop-filter: blur(15px);
        border-right: 1px solid rgba(255, 255, 255, 0.1); box-shadow: 5px 0 15px rgba(0,0,0,0.5);
    }}
    .stButton>button {{ 
        background: linear-gradient(135deg, #FFD700, #FFA500); color: #000; border-radius: 12px; 
        font-weight: bold; width: 100%; border: none; padding: 10px;
        box-shadow: 0 4px 15px rgba(255, 215, 0, 0.4), inset 0 -3px 0 rgba(0,0,0,0.2);
        transition: all 0.2s ease;
    }}
    .stButton>button:hover {{ transform: translateY(-2px); box-shadow: 0 6px 20px rgba(255, 215, 0, 0.6); }}
    .glass-card {{ background: rgba(255, 255, 255, 0.05); backdrop-filter: blur(10px); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 20px; padding: 25px; box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37); margin-bottom: 25px; text-align: center; }}
    .balance-banner {{ background: linear-gradient(135deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.02)); backdrop-filter: blur(10px); padding: 30px; border-radius: 20px; border-left: 8px solid #FFD700; text-align: center; margin-bottom: 25px; box-shadow: 0 10px 30px rgba(0,0,0,0.5); }}
    .category-box {{ background: rgba(0, 0, 0, 0.5); padding: 20px; border-radius: 15px; text-align: center; border-bottom: 4px solid #FFD700; margin-bottom: 15px; box-shadow: 0 4px 15px rgba(0,0,0,0.3); }}
    .category-box:hover {{ transform: scale(1.03); }}
    .alert-banner {{ background: linear-gradient(90deg, #ff4d4d, #cc0000); color: white; padding: 15px; border-radius: 10px; text-align: center; font-weight: bold; margin-bottom: 20px; box-shadow: 0 4px 15px rgba(255, 77, 77, 0.4); }}
    .login-card {{ background: rgba(20, 20, 35, 0.8); backdrop-filter: blur(20px); padding: 40px; border-radius: 20px; max-width: 450px; margin: auto; margin-top: 80px; border: 1px solid rgba(255, 255, 255, 0.1); box-shadow: 0 15px 35px rgba(0,0,0,0.6); }}
    h1, h2, h3, p, label {{ color: #FFFFFF !important; font-weight: bold !important; text-shadow: 0 2px 4px rgba(0,0,0,0.5); }}
    [data-testid="stChatMessage"] {{ background: rgba(32, 44, 51, 0.9) !important; border-radius: 15px !important; padding: 15px !important; margin-bottom: 10px !important; border: 1px solid rgba(255,255,255,0.05) !important; box-shadow: 0 4px 10px rgba(0,0,0,0.3); }}
    [data-testid="stChatInput"] {{ background-color: rgba(42, 57, 66, 0.92) !important; border-radius: 28px !important; border: 1px solid rgba(255,255,255,0.18) !important; padding: 4px 8px !important; }}
    [data-testid="stChatInput"] textarea {{ color: white !important; }}
    input, textarea, select {{ color: #FFFFFF !important; -webkit-text-fill-color: #FFFFFF !important; background-color: rgba(0, 0, 0, 0.5) !important; border: 1px solid rgba(255, 255, 255, 0.2) !important; border-radius: 8px !important; }}
    ::placeholder {{ color: #AAAAAA !important; }}
    </style>
""", unsafe_allow_html=True)

# --- SESSION STATE INIT ---
for k, v in {
    'auth': False, 'user': "", 'custom_alert_text': "Low balance alert",
    'low_limit': 6000, 'pending_entry': None, 'pending_multi': None,
    'ai_action_notice': None, 'entry_saved_flag': False, 'ai_chat_key_id': 0,
    'last_voice_text': "", 'last_heard_text': "", 'ai_chat_history': [],
    'signup_otp': None, 'signup_otp_email': "", 'signup_otp_verified': False,
    'reset_otp': None, 'reset_otp_email': "", 'reset_otp_verified': False
}.items():
    if k not in st.session_state:
        st.session_state[k] = v

restore_session_from_url()

# ============================================
# HELPER FUNCTIONS
# ============================================
def format_display_name(username: str) -> str:
    u = (username or "").strip()
    return u.split("@", 1)[0] if "@" in u else u

def format_english_datetime(dt_value=None) -> str:
    if dt_value is None:
        dt_obj = datetime.now(GST)
    elif isinstance(dt_value, datetime):
        dt_obj = dt_value
    else:
        parsed = pd.to_datetime(str(dt_value).strip(), errors="coerce")
        dt_obj = parsed.to_pydatetime() if not pd.isna(parsed) else datetime.now(GST)
    return dt_obj.strftime("%d %b %Y %H:%M:%S")

def translate_to_english_label(text: str, default_label: str = "Expense") -> str:
    raw = (text or "").strip()
    if not raw:
        return default_label
    low = raw.lower()
    mapping = {
        "ചായ": "Tea", "കാപ്പി": "Coffee", "കോഫി": "Coffee", "ഭക്ഷണം": "Food",
        "ചിക്കൻ": "Chicken", "മീൻ": "Fish", "ബിരിയാണി": "Biryani", "കട": "Shop",
        "യാത്ര": "Travel", "പെട്രോൾ": "Petrol", "വാടക": "Rent", "ജയ": "Jaya",
        "شاي": "Tea", "قهوة": "Coffee", "طعام": "Food", "चाय": "Tea", "खाना": "Food"
    }
    for k, v in mapping.items():
        if k in low:
            return v
    if GROQ_API_KEY and re.search(r"[^\x00-\x7F]", raw):
        try:
            client = Groq(api_key=GROQ_API_KEY)
            resp = client.chat.completions.create(
                model="openai/gpt-oss-120b",
                messages=[
                    {"role": "system", "content": "Translate the given expense/item/name text into clean concise English (1 to 2 words). Fix voice transcription mistakes. Return ONLY the English text."},
                    {"role": "user", "content": raw}
                ],
                max_tokens=30
            )
            translated = (resp.choices[0].message.content or "").strip().strip('"').strip("'")
            if translated:
                return translated
        except Exception:
            pass
    cleaned = re.sub(r"[^\x00-\x7F]+", "", raw).strip()
    return cleaned if cleaned else default_label

def categorize_item_label(item_str: str) -> str:
    low = str(item_str or "").lower()
    if any(w in low for w in ["food", "tea", "coffee", "biryani", "meal", "lunch", "dinner", "breakfast", "ഭക്ഷണം", "ചായ", "കോഫി", "ഹോട്ടൽ", "ബിരിയാണി"]):
        return "Food"
    elif any(w in low for w in ["shop", "store", "supermarket", "grocery", "കട", "സാധനങ്ങൾ", "സൂപ്പർമാർക്കറ്റ്"]):
        return "Shop"
    elif any(w in low for w in ["fish", "meat", "chicken", "mutton", "മീൻ", "ഇറച്ചി", "ചിക്കൻ"]):
        return "Fish"
    elif any(w in low for w in ["travel", "petrol", "fuel", "taxi", "bus", "metro", "യാത്ര", "പെട്രോൾ", "വണ്ടി", "ടാക്സി"]):
        return "Travel"
    elif any(w in low for w in ["rent", "room", "വാടക", "റൂം"]):
        return "Rent"
    return "Others"

def get_active_web_app_url() -> str:
    prof = db_get_user(st.session_state.get("user", ""))
    return prof["sheet_url"].strip() if (prof and prof.get("sheet_url")) else ""

def get_active_csv_url() -> str:
    prof = db_get_user(st.session_state.get("user", ""))
    return prof["csv_url"].strip() if (prof and prof.get("csv_url")) else ""

def send_whatsapp_auto(msg: str):
    try:
        account_sid = st.secrets.get("TWILIO_ACCOUNT_SID", "")
        auth_token = st.secrets.get("TWILIO_AUTH_TOKEN", "")
        if account_sid and auth_token and WA_PHONE:
            client = Client(account_sid, auth_token)
            client.messages.create(from_='whatsapp:+14155238886', body=msg, to=f'whatsapp:+{WA_PHONE}')
    except Exception:
        pass

def forward_to_n8n(payload: dict):
    """Optional bridge to sync events with n8n AI Agent workflows"""
    if N8N_WEBHOOK_URL:
        try:
            requests.post(N8N_WEBHOOK_URL, json=payload, timeout=5)
        except Exception:
            pass

def parse_mixed_dates(date_series):
    parsed = []
    for val in date_series:
        dt = pd.to_datetime(str(val).strip(), errors='coerce')
        if pd.isna(dt):
            dt = pd.to_datetime(str(val).strip(), dayfirst=True, errors='coerce')
        parsed.append(dt)
    return pd.Series(parsed)

@st.cache_data(ttl=5)
def load_data(active_csv_url="", cache_buster=0):
    try:
        target_csv = (active_csv_url or "").strip()
        if not target_csv:
            return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])
        sep = "&" if "?" in target_csv else "?"
        df = pd.read_csv(f"{target_csv}{sep}r={random.randint(1,999999)}_{cache_buster}")
        df.columns = df.columns.str.strip()
        df['Date'] = parse_mixed_dates(df['Date'])
        df['Debit'] = pd.to_numeric(df['Debit'], errors='coerce').fillna(0)
        df['Credit'] = pd.to_numeric(df['Credit'], errors='coerce').fillna(0)
        return df
    except Exception:
        return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])

@st.cache_data(ttl=5)
def load_debts_data(active_csv_url="", cache_buster=0):
    try:
        target_csv = (active_csv_url or "").strip()
        if not target_csv:
            return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])
        sep = "&" if "?" in target_csv else "?"
        df = pd.read_csv(f"{target_csv}{sep}r={random.randint(1,999999)}_{cache_buster}")
        df.columns = df.columns.str.strip()
        df['Amount'] = pd.to_numeric(df['Amount'], errors='coerce').fillna(0)
        return df
    except Exception:
        return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])

def refresh_user_sheet_cache():
    st.cache_data.clear()

def create_pdf(df):
    try:
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Arial", 'B', 14)
        pdf.cell(190, 10, txt="PAICHI FINANCE REPORT", ln=True, align='C')
        pdf.ln(10)
        pdf.set_font("Arial", 'B', 10)
        widths = {"Date": 30, "Item": 85, "Debit": 35, "Credit": 35}
        for col in widths: pdf.cell(widths[col], 10, txt=col, border=1, align='C')
        pdf.ln()
        pdf.set_font("Arial", size=9)
        for _, row in df.iterrows():
            if pdf.get_y() > 260: pdf.add_page()
            y_start = pdf.get_y()
            pdf.cell(30, 10, txt=str(row['Date']), border=0)
            x_after_date = pdf.get_x()
            pdf.multi_cell(85, 5, txt=str(row['Item']).encode('ascii', 'ignore').decode('ascii'), border=0)
            h = max(10, pdf.get_y() - y_start)
            pdf.set_xy(x_after_date + 85, y_start)
            pdf.cell(35, h, txt=str(row['Debit']), border=0, align='R')
            pdf.cell(35, h, txt=str(row['Credit']), border=0, align='R')
            pdf.set_xy(10, y_start)
            for w in widths.values(): pdf.cell(w, h, txt="", border=1)
            pdf.set_y(y_start + h)
        return bytes(pdf.output())
    except Exception:
        return None

def build_full_financial_context(df_exp: pd.DataFrame, df_d: pd.DataFrame) -> str:
    now_gst = datetime.now(GST)
    eng_now = now_gst.strftime("%d %b %Y %H:%M:%S")
    today_str = now_gst.strftime("%Y-%m-%d")
    month_key = now_gst.strftime("%Y-%m")
    days_in_month = py_calendar.monthrange(now_gst.year, now_gst.month)[1]
    remaining_days = max(1, days_in_month - now_gst.day + 1)

    t_in = float(df_exp["Credit"].sum()) if not df_exp.empty else 0.0
    t_out = float(df_exp["Debit"].sum()) if not df_exp.empty else 0.0
    bal = t_in - t_out

    today_crd = today_deb = month_crd = month_deb = 0.0
    cat_summary_str = "No expense categories yet."
    recent_str = "No recent transactions."

    if not df_exp.empty and "Date" in df_exp.columns:
        valid_df = df_exp.dropna(subset=["Date"]).copy()
        if not valid_df.empty:
            valid_df["DayKey"] = valid_df["Date"].dt.strftime("%Y-%m-%d")
            valid_df["MonthKey"] = valid_df["Date"].dt.strftime("%Y-%m")
            valid_df["Cat"] = valid_df["Item"].apply(categorize_item_label)

            t_rows = valid_df[valid_df["DayKey"] == today_str]
            today_crd = float(t_rows["Credit"].sum()) if not t_rows.empty else 0.0
            today_deb = float(t_rows["Debit"].sum()) if not t_rows.empty else 0.0

            m_rows = valid_df[valid_df["MonthKey"] == month_key]
            month_crd = float(m_rows["Credit"].sum()) if not m_rows.empty else 0.0
            month_deb = float(m_rows["Debit"].sum()) if not m_rows.empty else 0.0

            cat_totals = valid_df.groupby("Cat")["Debit"].sum().to_dict()
            cat_parts = [f"{k}: ₹{v:,.2f}" for k, v in cat_totals.items() if v > 0]
            if cat_parts:
                cat_summary_str = ", ".join(cat_parts)

            tail_df = valid_df.sort_values(by="Date", ascending=False).head(8)
            rec_list = []
            for _, r in tail_df.iterrows():
                dt_lbl = r["Date"].strftime("%d %b %Y")
                if float(r["Debit"]) > 0:
                    rec_list.append(f"[{dt_lbl}] {r['Item']} - Debit ₹{float(r['Debit']):,.2f}")
                if float(r["Credit"]) > 0:
                    rec_list.append(f"[{dt_lbl}] {r['Item']} - Credit ₹{float(r['Credit']):,.2f}")
            if rec_list:
                recent_str = " | ".join(rec_list)

    safe_daily_spend = max(0.0, bal / remaining_days) if bal > 0 else 0.0
    lent_pending = borrowed_pending = 0.0
    debt_lines = []
    if df_d is not None and not df_d.empty and "Type" in df_d.columns:
        pend = df_d[df_d["Status"] == "Pending"] if "Status" in df_d.columns else df_d
        if not pend.empty:
            lent_pending = float(pend[pend["Type"].astype(str).str.contains("Lent", case=False, na=False)]["Amount"].sum())
            borrowed_pending = float(pend[pend["Type"].astype(str).str.contains("Borrowed", case=False, na=False)]["Amount"].sum())
            for _, dr in pend.head(8).iterrows():
                debt_lines.append(f"{dr['Name']} ({dr['Type']}: ₹{float(dr['Amount']):,.2f})")

    debt_summary_str = (
        f"Pending Lent (Receivable): ₹{lent_pending:,.2f}, Pending Borrowed (Payable): ₹{borrowed_pending:,.2f}, "
        f"Net Debt Position: ₹{lent_pending - borrowed_pending:,.2f}."
    )
    if debt_lines:
        debt_summary_str += " Items: " + ", ".join(debt_lines)

    return (
        f"Current Date/Time (GST): {eng_now}. "
        f"Available Balance: ₹{bal:,.2f}, Total Credit: ₹{t_in:,.2f}, Total Debit: ₹{t_out:,.2f}. "
        f"Today -> Credit: ₹{today_crd:,.2f}, Debit: ₹{today_deb:,.2f}. "
        f"Current Month -> Credit: ₹{month_crd:,.2f}, Debit: ₹{month_deb:,.2f}. "
        f"Remaining days in month: {remaining_days}, Safe Daily Spend: ₹{safe_daily_spend:,.2f}/day. "
        f"Category Debit Totals -> {cat_summary_str}. "
        f"Debts -> {debt_summary_str} "
        f"Recent Transactions -> {recent_str}."
    )

def add_new_entry(item, amount, category="Others", type="Debit", entry_date=None):
    try:
        target_url = get_active_web_app_url()
        eng_item = translate_to_english_label(item, "Expense")
        eng_cat = translate_to_english_label(category, "Others")
        eng_date = format_english_datetime(entry_date)
        payload = {
            "item": eng_item,
            "amount": amount,
            "category": eng_cat,
            "type": type,
            "date": eng_date,
            "sender": format_display_name(st.session_state.user)
        }
        if target_url:
            requests.post(target_url, json=payload, timeout=10)
            refresh_user_sheet_cache()
        forward_to_n8n({"event": "new_entry", "user": st.session_state.user, **payload})
        send_whatsapp_auto(f"✅ *AI Entry Added*\n📝 Item: {eng_item}\n💰 Amt: ₹{amount}\n📅 Date: {eng_date}")
        return True, f"Saved: {eng_item} - ₹{amount} ({type})"
    except Exception as e:
        return False, f"Failed to save: {str(e)}"

def add_multiple_entries(entries_list):
    saved_items = []
    try:
        target_url = get_active_web_app_url()
        for entry in entries_list:
            eng_item = translate_to_english_label(entry.get("item", "Expense"), "Expense")
            eng_cat = translate_to_english_label(entry.get("category", "Others"), "Others")
            amt = float(entry.get("amount", 0) or 0)
            e_type = "Credit" if str(entry.get("type", "Debit")).lower() == "credit" else "Debit"
            eng_date = format_english_datetime(entry.get("date"))
            payload = {
                "item": eng_item,
                "amount": amt,
                "category": eng_cat,
                "type": e_type,
                "date": eng_date,
                "sender": format_display_name(st.session_state.user)
            }
            if target_url:
                requests.post(target_url, json=payload, timeout=10)
            saved_items.append(f"{eng_item} (₹{amt})")
        refresh_user_sheet_cache()
        summary = ", ".join(saved_items)
        send_whatsapp_auto(f"✅ *AI Multi-Entries Added*\n{summary}")
        return True, f"Saved {len(saved_items)} items: {summary}"
    except Exception as e:
        return False, f"Failed to save multi-entries: {str(e)}"

def add_debt_via_ai(name, type, amount, date=None):
    try:
        target_url = get_active_web_app_url()
        eng_name = translate_to_english_label(name, "Person")
        eng_type = "Lent" if "Lent" in str(type) or "കൊടുത്ത" in str(type) else "Borrowed"
        eng_date_str = " ".join(format_english_datetime(date).split(" ")[0:3])
        payload = {
            "action": "add_debt",
            "name": eng_name,
            "type": eng_type,
            "amount": amount,
            "date": eng_date_str,
            "sender": format_display_name(st.session_state.user)
        }
        if target_url:
            requests.post(target_url, json=payload, timeout=10)
            refresh_user_sheet_cache()
        send_whatsapp_auto(f"🤝 *AI Debt Added*\n👤 Person: {eng_name}\n📌 Type: {eng_type}\n💰 Amt: ₹{amount}")
        return True, f"Debt saved: {eng_type} - {eng_name} - ₹{amount}"
    except Exception as e:
        return False, f"Failed to save debt: {str(e)}"

# ============================================
# LOGIN / SIGN UP / OTP RESET SCREEN
# ============================================
if not st.session_state.auth:
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.markdown('<div class="login-card">', unsafe_allow_html=True)
        st.subheader("🔐 PAICHI EXPENSES AI")

        mode_tab1, mode_tab2 = st.tabs(["🔑 Login", "📝 Sign Up"])

        with mode_tab1:
            l_user = st.text_input("📧 Email / Username", key="login_user", placeholder="Enter your email or username").strip().lower()
            l_pass = st.text_input("🔑 Password", type="password", key="login_pass", placeholder="Enter your password")

            if st.button("LOGIN 🔓", key="btn_login"):
                user_rec = db_get_user(l_user)
                if not l_user or not l_pass:
                    st.error("❌ Please enter email and password.")
                elif not user_rec:
                    st.error("❌ Account not found. Please sign up first.")
                elif user_rec["password_hash"] == hash_password(l_pass):
                    refresh_user_sheet_cache()
                    set_persistent_login(l_user)
                    st.rerun()
                else:
                    st.error("❌ Incorrect password.")

            with st.expander("🔄 Forgot Password (Email OTP)"):
                r_user = st.text_input("📧 Registered Email", key="reset_user", placeholder="Enter your registered email").strip().lower()
                if st.button("📩 Send Reset OTP", key="btn_send_reset_otp"):
                    if not r_user or "@" not in r_user or not db_get_user(r_user):
                        st.error("❌ Valid registered email required.")
                    else:
                        code = f"{random.randint(100000, 999999)}"
                        st.session_state.reset_otp = code
                        st.session_state.reset_otp_email = r_user
                        st.session_state.reset_otp_verified = False
                        try:
                            send_otp_email(r_user, code, purpose="Reset Password")
                            st.success("✅ 6-digit OTP sent to your email.")
                        except Exception as e:
                            st.error(f"❌ Failed: {e}")

                if st.session_state.reset_otp and st.session_state.reset_otp_email == r_user:
                    r_otp_in = st.text_input("🔢 Enter Reset OTP", key="reset_otp_input", max_chars=6)
                    if st.button("✅ Verify Reset OTP", key="btn_verify_reset_otp"):
                        if r_otp_in.strip() == st.session_state.reset_otp:
                            st.session_state.reset_otp_verified = True
                            st.success("✅ OTP verified.")
                        else:
                            st.error("❌ Invalid OTP.")

                if st.session_state.reset_otp_verified and st.session_state.reset_otp_email == r_user:
                    r_new_pass = st.text_input("🔑 New Password", type="password", key="reset_new_pass")
                    r_confirm_pass = st.text_input("🔒 Confirm New Password", type="password", key="reset_confirm_pass")
                    if st.button("RESET PASSWORD 🔁", key="btn_reset_pass"):
                        if r_new_pass and r_new_pass == r_confirm_pass:
                            db_update_password(r_user, r_new_pass)
                            st.session_state.reset_otp = None
                            st.session_state.reset_otp_verified = False
                            st.success("✅ Password updated.")
                        else:
                            st.error("❌ Passwords do not match.")

        with mode_tab2:
            st.caption("Each user gets an isolated private Google Sheet link.")
            s_user = st.text_input("📧 Google / Email ID", key="signup_user", placeholder="example@gmail.com").strip().lower()
            if is_account_already_registered(s_user):
                st.error("❌ Account already registered.")
            else:
                if st.button("📩 Send Sign Up OTP", key="btn_send_signup_otp"):
                    if not s_user or "@" not in s_user:
                        st.error("❌ Enter a valid email.")
                    else:
                        code = f"{random.randint(100000, 999999)}"
                        st.session_state.signup_otp = code
                        st.session_state.signup_otp_email = s_user
                        st.session_state.signup_otp_verified = False
                        try:
                            send_otp_email(s_user, code, purpose="Sign Up")
                            st.success("✅ 6-digit OTP sent to your email.")
                        except Exception as e:
                            st.error(f"❌ Failed: {e}")

                if st.session_state.signup_otp and st.session_state.signup_otp_email == s_user:
                    s_otp_in = st.text_input("🔢 Enter OTP", key="signup_otp_input", max_chars=6)
                    if st.button("✅ Verify OTP", key="btn_verify_signup_otp"):
                        if s_otp_in.strip() == st.session_state.signup_otp:
                            st.session_state.signup_otp_verified = True
                            st.success("✅ OTP verified.")
                        else:
                            st.error("❌ Invalid OTP.")

                if st.session_state.signup_otp_verified and st.session_state.signup_otp_email == s_user:
                    s_pass = st.text_input("🔑 Create Password", type="password", key="signup_pass")
                    s_confirm = st.text_input("🔒 Confirm Password", type="password", key="signup_confirm")
                    if st.button("COMPLETE SIGN UP ✨", key="btn_signup"):
                        if s_pass and s_pass == s_confirm:
                            db_create_user(s_user, s_pass, "", "")
                            st.session_state.signup_otp = None
                            st.session_state.signup_otp_verified = False
                            refresh_user_sheet_cache()
                            set_persistent_login(s_user)
                            st.rerun()
                        else:
                            st.error("❌ Passwords do not match.")

        st.markdown('</div>', unsafe_allow_html=True)

# ============================================
# AUTHENTICATED MAIN APP
# ============================================
else:
    user_profile = db_get_user(st.session_state.user) or {}
    active_csv = get_active_csv_url()
    df = load_data(active_csv)
    t_in, t_out = (df['Credit'].sum(), df['Debit'].sum()) if not df.empty else (0.0, 0.0)
    bal = t_in - t_out

    st.sidebar.caption(f"👤 {format_display_name(st.session_state.user)}")

    with st.sidebar.expander("🔗 Link Private Sheet (One-Time)"):
        has_locked_links = (
            user_profile.get("links_locked") == 1
            or bool((user_profile.get("sheet_url") or "").strip())
            or bool((user_profile.get("csv_url") or "").strip())
        )
        if has_locked_links:
            st.info("🔒 Your private Google Sheet is linked and locked.")
        else:
            sb_sheet = st.text_input("Sheet Web App Link", key="sb_sheet_url", placeholder="https://script.google.com/macros/s/.../exec").strip()
            sb_csv = st.text_input("Sheet CSV Link", key="sb_csv_url", placeholder="https://docs.google.com/spreadsheets/d/.../export?format=csv").strip()
            if st.button("SUBMIT LINK ONCE 🔒", key="btn_sb_link_once"):
                ok_l, msg_l = db_bind_links_once(st.session_state.user, sb_sheet, sb_csv)
                if ok_l:
                    refresh_user_sheet_cache()
                    st.success(f"✅ {msg_l}")
                    time.sleep(1)
                    st.rerun()
                else:
                    st.error(f"❌ {msg_l}")

    with st.sidebar.expander("⚙️ Settings"):
        if st.button("🔄 Sync Data"):
            refresh_user_sheet_cache()
            st.rerun()
        st.session_state.custom_alert_text = st.text_area("Alert Message", value=st.session_state.custom_alert_text)
        st.session_state.low_limit = st.number_input("Low Balance Limit (₹)", value=st.session_state.low_limit)

    menu = ["🏠 Dashboard", "💰 Add Entry", "📅 Calendar", "📊 Report", "🔍 History", "🤝 Debt Tracker", "🤖 AI Chat", "🧠 My AI Buddy"]
    page = st.sidebar.radio("Menu", menu)
    if st.sidebar.button("Logout"):
        clear_persistent_login()
        st.rerun()

    # --- DASHBOARD ---
    if page == "🏠 Dashboard":
        if bal < st.session_state.low_limit:
            st.markdown(f'<div class="alert-banner">⚠️ Low Balance Alert: {st.session_state.custom_alert_text} (₹{bal:,.2f})!</div>', unsafe_allow_html=True)

        st.markdown(f'<div class="balance-banner"><span style="font-size:22px; color:#E0B0FF; letter-spacing: 2px;">AVAILABLE BALANCE</span><br><span style="font-size:50px; color:#FFD700; font-family: monospace;">₹{bal:,.2f}</span></div>', unsafe_allow_html=True)
        st.title("Financial Overview")
        st.markdown(f'<div class="glass-card"><h2 style="color:#00FF00;">Credit: ₹{t_in:,.2f}</h2><h2 style="color:#FF3131;">Debit: ₹{t_out:,.2f}</h2></div>', unsafe_allow_html=True)

        if not df.empty and 'Item' in df.columns:
            df['Cat'] = df['Item'].apply(categorize_item_label)
            cats = df.groupby('Cat')['Debit'].sum().to_dict()
            cols = st.columns(3)
            for idx, (c_name, c_amt) in enumerate(cats.items()):
                if c_amt > 0:
                    with cols[idx % 3]:
                        st.markdown(f'<div class="category-box"><span style="color:#aaa;">Total {c_name}</span><br><span style="font-size:24px; color:#FFF;">₹{c_amt:,.2f}</span></div>', unsafe_allow_html=True)

    # --- ADD ENTRY ---
    elif page == "💰 Add Entry":
        st.title("Smart Voice Entry 🎙️")
        v_raw = speech_to_text(language='ml-IN', key='voice_v9')
        v_cat, v_amt, v_desc, v_type = "Others", "", "", "Debit"

        if v_raw:
            raw = v_raw.lower().replace('.', '').replace(',', '')
            nums = re.findall(r'\d+', raw)
            v_amt = nums[0] if nums else ""
            raw_desc = re.sub(r'\d+', '', raw).strip()
            v_desc = translate_to_english_label(raw_desc, "Expense")
            v_cat = categorize_item_label(raw)
            if any(x in raw for x in ["credit", "received", "salary", "കിട്ടി", "വന്നു", "തന്നു"]):
                v_type = "Credit"

        with st.form("entry_form", clear_on_submit=True):
            it = st.text_input("Description", value=v_desc)
            am_str = st.text_input("Amount", value=str(v_amt))
            cat_opts = ["Food", "Shop", "Fish", "Travel", "Rent", "Others"]
            cat = st.selectbox("Category", cat_opts, index=cat_opts.index(v_cat) if v_cat in cat_opts else 5)
            ty = st.radio("Type", ["Debit", "Credit"], horizontal=True, index=0 if v_type == "Debit" else 1)

            if st.form_submit_button("SAVE & NOTIFY"):
                try:
                    am = float(am_str.strip().replace(',', ''))
                    if not st.session_state.entry_saved_flag:
                        ok, msg = add_new_entry(it, am, cat, ty)
                        st.session_state.entry_saved_flag = True
                        if ok:
                            st.success("Saved! ✅")
                        else:
                            st.error(msg)
                        time.sleep(1)
                        st.session_state.entry_saved_flag = False
                        st.rerun()
                except Exception as e:
                    st.error(f"Error! Valid amount required. {e}")

    # --- CALENDAR ---
    elif page == "📅 Calendar":
        st.title("P&L Calendar View 📅")
        st.markdown("""
            <style>
            .fc { background-color: #ffffff !important; color: #111111 !important; padding: 12px; border-radius: 14px; }
            .fc a, .fc-col-header-cell-cushion, .fc-daygrid-day-number { color: #111111 !important; text-decoration: none !important; font-weight: 600 !important; }
            .fc-toolbar-title { color: #111111 !important; font-weight: 700 !important; }
            .fc-button-primary { background-color: #e55353 !important; border-color: #e55353 !important; color: #ffffff !important; font-weight: 700 !important; }
            .fc-event { border: none !important; border-radius: 3px !important; font-size: 11px !important; font-weight: 700 !important; padding: 1px 3px !important; margin-top: 2px !important; }
            </style>
        """, unsafe_allow_html=True)

        if df.empty:
            st.info("No data available yet.")
        else:
            df_cal = df.dropna(subset=['Date']).copy()
            df_cal['DayKey'] = df_cal['Date'].dt.strftime('%Y-%m-%d')
            summary = df_cal.groupby('DayKey', as_index=False).agg({'Debit': 'sum', 'Credit': 'sum'})

            events = []
            for _, row in summary.iterrows():
                if row['Debit'] > 0:
                    events.append({"title": f"-₹{row['Debit']:,.0f}", "start": row['DayKey'], "backgroundColor": "#d9383a", "textColor": "#ffffff"})
                if row['Credit'] > 0:
                    events.append({"title": f"+₹{row['Credit']:,.0f}", "start": row['DayKey'], "backgroundColor": "#2e8b57", "textColor": "#ffffff"})

            cal_data = calendar(
                events=events,
                options={"headerToolbar": {"left": "prev,next today", "center": "title", "right": "dayGridMonth"}, "initialView": "dayGridMonth", "height": "auto", "dayMaxEvents": True},
                key="pnl_calendar_view"
            )

            selected_date = None
            if cal_data:
                if cal_data.get("callback") == "eventClick":
                    selected_date = cal_data.get("eventClick", {}).get("event", {}).get("start", "").split("T")[0]
                elif cal_data.get("callback") == "dateClick":
                    selected_date = cal_data.get("dateClick", {}).get("date", "").split("T")[0]

            if selected_date:
                st.markdown("---")
                st.subheader(f"📋 Details for {selected_date}")
                day_df = df_cal[df_cal['DayKey'] == selected_date].copy()
                if not day_df.empty:
                    day_df['Date'] = day_df['Date'].dt.strftime('%d %b %Y')
                    st.dataframe(day_df[['Date', 'Item', 'Debit', 'Credit']], use_container_width=True)

    # --- REPORT & HISTORY ---
    elif page in ["📊 Report", "🔍 History"]:
        if df.empty:
            st.info("No data available yet.")
        else:
            df_rep = df.dropna(subset=['Date']).copy()
            df_rep['Month'] = df_rep['Date'].dt.strftime('%B %Y')
            months = df_rep.dropna(subset=['Month']).sort_values(by='Date', ascending=False)['Month'].unique()

            if len(months) == 0:
                st.warning("No data found!")
            else:
                sel_m = st.selectbox("Select Month", months)
                m_df = df_rep[df_rep['Month'] == sel_m].copy()
                m_deb, m_crd = m_df['Debit'].sum(), m_df['Credit'].sum()

                if page == "📊 Report":
                    st.title("Monthly Expense Analysis")
                    c1, c2, c3 = st.columns(3)
                    c1.markdown(f'<div class="glass-card"><h3 style="color:#00FF00;">Credit</h3><h1 style="color:#00FF00;">₹{m_crd:,.2f}</h1></div>', unsafe_allow_html=True)
                    c2.markdown(f'<div class="glass-card"><h3 style="color:#FF3131;">Expense</h3><h1 style="color:#FF3131;">₹{m_deb:,.2f}</h1></div>', unsafe_allow_html=True)
                    c3.markdown(f'<div class="glass-card"><h3 style="color:#FFD700;">Savings</h3><h1 style="color:#FFD700;">₹{m_crd - m_deb:,.2f}</h1></div>', unsafe_allow_html=True)

                    m_df['Cat'] = m_df['Item'].apply(categorize_item_label)
                    st.plotly_chart(px.pie(m_df[m_df['Debit'] > 0], values='Debit', names='Cat', hole=0.4), use_container_width=True)

                clean_df = m_df.drop(columns=['Month', 'Cat'], errors='ignore')
                clean_df['Date'] = clean_df['Date'].dt.strftime('%d %b %Y')
                st.dataframe(clean_df.iloc[::-1], use_container_width=True)

                if page == "📊 Report":
                    pdf_bytes = create_pdf(clean_df)
                    if pdf_bytes:
                        st.download_button("📄 Download PDF Report", data=pdf_bytes, file_name=f"Expense_Report_{sel_m}.pdf", mime="application/pdf")

    # --- DEBT TRACKER ---
    elif page == "🤝 Debt Tracker":
        st.title("🤝 Debt Tracker")
        df_debts = load_debts_data(active_csv)
        tab1, tab2, tab3 = st.tabs(["📋 View All Debts", "➕ Add New Debt", "⚙️ Settlement History"])

        with tab1:
            if not df_debts.empty and 'Status' in df_debts.columns:
                pending_df = df_debts[df_debts['Status'] == "Pending"]
                total_lent = pending_df[pending_df['Type'].str.contains("Lent", na=False)]['Amount'].sum()
                total_borrowed = pending_df[pending_df['Type'].str.contains("Borrowed", na=False)]['Amount'].sum()
            else:
                total_lent, total_borrowed = 0.0, 0.0

            col_a, col_b = st.columns(2)
            col_a.markdown(f'<div class="glass-card"><h4 style="color:#00FF00;">Total Lent (Receivable)</h4><h2 style="color:#00FF00;">₹{total_lent:,.2f}</h2></div>', unsafe_allow_html=True)
            col_b.markdown(f'<div class="glass-card"><h4 style="color:#FF3131;">Total Borrowed (Payable)</h4><h2 style="color:#FF3131;">₹{total_borrowed:,.2f}</h2></div>', unsafe_allow_html=True)

            if df_debts.empty or 'Status' not in df_debts.columns or len(df_debts[df_debts['Status'] == "Pending"]) == 0:
                st.info("No pending debts available.")
            else:
                for debt in df_debts[df_debts['Status'] == "Pending"].to_dict('records'):
                    c1, c2, c3, c4, c5 = st.columns([2, 2, 2, 2, 2])
                    c1.write(f"**{debt['Name']}**")
                    c2.write(f"{debt['Type']}")
                    c3.write(f"**₹{debt['Amount']:,.2f}**")
                    c4.write(f"{str(debt['Date']).split(' ')[0]}")
                    if c5.button("✅ Settle", key=f"settle_{debt['ID']}"):
                        target_url = get_active_web_app_url()
                        if target_url:
                            requests.post(target_url, json={"action": "settle_debt", "id": debt['ID']}, timeout=10)
                            refresh_user_sheet_cache()
                        st.success(f"Settled debt for {debt['Name']}.")
                        time.sleep(1)
                        st.rerun()

        with tab2:
            with st.form("cloud_debt_form", clear_on_submit=True):
                d_name = st.text_input("👤 Person Name")
                d_type = st.selectbox("📌 Transaction Type", ["Lent", "Borrowed"])
                d_amount = st.number_input("💰 Amount (₹)", min_value=1.0, step=10.0)
                d_date = st.date_input("📅 Date", value=datetime.now(GST).date())
                if st.form_submit_button("SAVE TO GOOGLE SHEET 💾"):
                    if d_name.strip():
                        ok, msg = add_debt_via_ai(d_name.strip(), d_type, d_amount, d_date.strftime("%d %b %Y"))
                        st.success(msg) if ok else st.error(msg)
                        time.sleep(1)
                        st.rerun()
                    else:
                        st.error("Please enter a person name.")

        with tab3:
            if df_debts.empty or 'Status' not in df_debts.columns or len(df_debts[df_debts['Status'] == "Settled"]) == 0:
                st.info("No settled records available.")
            else:
                for _, item in df_debts[df_debts['Status'] == "Settled"].iterrows():
                    st.write(f"✔️ **{item['Name']}** - {item['Type']} - ₹{item['Amount']:,.2f}")

    # --- MY AI BUDDY ---
    elif page == "🧠 My AI Buddy":
        st.title("🧠 Your Personal AI Buddy")
        if "buddy_messages" not in st.session_state:
            st.session_state.buddy_messages = []
        for msg in st.session_state.buddy_messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
        user_input = st.chat_input("Ask me anything in Malayalam, English, Arabic, or Hindi...", key="buddy_chat_box")
        if user_input:
            st.session_state.buddy_messages.append({"role": "user", "content": user_input})
            with st.chat_message("user"):
                st.markdown(user_input)
            with st.spinner("Thinking..."):
                try:
                    client = Groq(api_key=GROQ_API_KEY)
                    system_prompt = "You are a helpful personal AI assistant. Understand English, Malayalam, Arabic, or Hindi, and reply clearly and politely."
                    messages = [{"role": "system", "content": system_prompt}] + st.session_state.buddy_messages[-4:]
                    response = client.chat.completions.create(model="openai/gpt-oss-120b", messages=messages, max_tokens=1024)
                    ai_reply = response.choices[0].message.content
                    st.session_state.buddy_messages.append({"role": "assistant", "content": ai_reply})
                    with st.chat_message("assistant"):
                        st.markdown(ai_reply)
                except Exception as e:
                    st.error(f"Error: {e}")

    # --- AI CHAT (UNIFIED AGENT: SINGLE + MULTI + DEBT + LIVE ANALYTICS) ---
    elif page == "🤖 AI Chat":
        st.title("🤖 PAICHI AI Financial Agent")

        if st.session_state.ai_action_notice:
            st.success(st.session_state.ai_action_notice)

        if st.session_state.last_heard_text:
            st.caption(f"🎙️ Heard: {st.session_state.last_heard_text}")

        for h_msg in st.session_state.ai_chat_history[-8:]:
            with st.chat_message(h_msg["role"]):
                st.markdown(h_msg["content"])

        # Single Entry Confirmation
        if st.session_state.pending_entry:
            pe = st.session_state.pending_entry
            st.info(f"**Confirm Entry:** {pe['item']} - ₹{pe['amount']} ({pe['type']}) | {pe['date']}")
            c1, c2 = st.columns(2)
            if c1.button("✅ Yes, Save", key="save_single_btn"):
                st.session_state.pending_entry = None
                ok, msg = add_new_entry(pe['item'], pe['amount'], pe['category'], pe['type'], pe['date'])
                st.session_state.ai_action_notice = msg
                st.session_state.ai_chat_history.append({"role": "assistant", "content": msg})
                st.rerun()
            if c2.button("❌ Cancel", key="cancel_single_btn"):
                st.session_state.pending_entry = None
                st.session_state.ai_action_notice = "Entry cancelled."
                st.rerun()

        # Multi-Entry Confirmation
        if st.session_state.pending_multi:
            pm_list = st.session_state.pending_multi
            summary_lines = ", ".join([f"{x['item']} (₹{x['amount']})" for x in pm_list])
            st.info(f"**Confirm Multiple Entries:** {summary_lines}")
            c1, c2 = st.columns(2)
            if c1.button("✅ Save All", key="save_multi_btn"):
                st.session_state.pending_multi = None
                ok, msg = add_multiple_entries(pm_list)
                st.session_state.ai_action_notice = msg
                st.session_state.ai_chat_history.append({"role": "assistant", "content": msg})
                st.rerun()
            if c2.button("❌ Cancel All", key="cancel_multi_btn"):
                st.session_state.pending_multi = None
                st.session_state.ai_action_notice = "Multiple entries cancelled."
                st.rerun()

        v_col, _ = st.columns([1.4, 2.6])
        with v_col:
            v_raw = speech_to_text(
                language='ml-IN',
                start_prompt="🎙️ Speak (ML / EN)",
                stop_prompt="⏹️ Stop",
                just_once=True,
                key=f'ai_voice_input_{st.session_state.ai_chat_key_id}'
            )

        prompt = st.chat_input("Say 'Tea 10, Biryani 150' or ask 'What is my safe daily spend?'", key="ai_chat_box")

        final_prompt = None
        if v_raw and v_raw.strip() and v_raw.strip() != st.session_state.last_voice_text:
            st.session_state.last_voice_text = v_raw.strip()
            st.session_state.last_heard_text = v_raw.strip()
            st.session_state.ai_chat_key_id += 1
            final_prompt = v_raw.strip()
        elif prompt and prompt.strip():
            st.session_state.last_heard_text = prompt.strip()
            final_prompt = prompt.strip()

        if final_prompt:
            st.session_state.ai_action_notice = None
            with st.chat_message("user"):
                st.markdown(final_prompt)
            st.session_state.ai_chat_history.append({"role": "user", "content": final_prompt})

            with st.spinner("AI Agent analyzing..."):
                try:
                    if not GROQ_API_KEY:
                        st.error("GROQ_API_KEY is missing in Secrets.")
                    else:
                        df_debts_ctx = load_debts_data(active_csv)
                        full_ctx = build_full_financial_context(df, df_debts_ctx)
                        client = Groq(api_key=GROQ_API_KEY)

                        router_system = (
                            "You are PAICHI AI Financial Agent. Understand Malayalam, English, Arabic, or Hindi. "
                            f"LIVE APP DATA & MATH CONTEXT: {full_ctx} "
                            "Reply ONLY with a valid JSON object (no markdown) in one of these 4 formats:\n"
                            '1) Single expense/income: {"action":"single_entry","item":"English Item","amount":10,"category":"Food","type":"Debit"}\n'
                            '2) Multiple expenses/incomes: {"action":"multi_entry","entries":[{"item":"Tea","amount":10,"category":"Food","type":"Debit"},{"item":"Biryani","amount":150,"category":"Food","type":"Debit"}]}\n'
                            '3) Debt lent/borrowed: {"action":"debt_entry","name":"English Name","type":"Lent","amount":500}\n'
                            '4) Question / balance / safe daily spend / advice: {"action":"answer","reply":"Clear accurate answer in English using exact numbers from LIVE APP DATA"}'
                        )

                        resp = client.chat.completions.create(
                            model="openai/gpt-oss-120b",
                            messages=[
                                {"role": "system", "content": router_system},
                                *[{"role": m["role"], "content": m["content"]} for m in st.session_state.ai_chat_history[-4:-1]],
                                {"role": "user", "content": final_prompt}
                            ],
                            max_tokens=700
                        )

                        raw_out = (resp.choices[0].message.content or "").strip()
                        json_match = re.search(r"\{.*\}", raw_out, re.DOTALL)
                        parsed = json.loads(json_match.group(0)) if json_match else {}

                        action = parsed.get("action")

                        if action == "single_entry":
                            st.session_state.pending_entry = {
                                "item": translate_to_english_label(str(parsed.get("item", "Expense")), "Expense"),
                                "amount": float(parsed.get("amount", 0) or 0),
                                "category": translate_to_english_label(str(parsed.get("category", "Others")), "Others"),
                                "type": "Credit" if str(parsed.get("type", "Debit")).lower() == "credit" else "Debit",
                                "date": format_english_datetime()
                            }
                            st.rerun()

                        elif action == "multi_entry" and isinstance(parsed.get("entries"), list):
                            cleaned_entries = []
                            for item_obj in parsed["entries"]:
                                cleaned_entries.append({
                                    "item": translate_to_english_label(str(item_obj.get("item", "Expense")), "Expense"),
                                    "amount": float(item_obj.get("amount", 0) or 0),
                                    "category": translate_to_english_label(str(item_obj.get("category", "Others")), "Others"),
                                    "type": "Credit" if str(item_obj.get("type", "Debit")).lower() == "credit" else "Debit",
                                    "date": format_english_datetime()
                                })
                            st.session_state.pending_multi = cleaned_entries
                            st.rerun()

                        elif action == "debt_entry":
                            d_name = translate_to_english_label(str(parsed.get("name", "Person")), "Person")
                            d_type = "Borrowed" if "borrow" in str(parsed.get("type", "Lent")).lower() else "Lent"
                            d_amount = float(parsed.get("amount", 0) or 0)
                            ok, msg = add_debt_via_ai(d_name, d_type, d_amount, format_english_datetime())
                            st.session_state.ai_action_notice = msg
                            st.session_state.ai_chat_history.append({"role": "assistant", "content": msg})
                            st.rerun()

                        else:
                            reply_txt = str(parsed.get("reply", "")).strip() or raw_out
                            with st.chat_message("assistant"):
                                st.markdown(reply_txt)
                            st.session_state.ai_chat_history.append({"role": "assistant", "content": reply_txt})

                except Exception as e:
                    st.error(f"AI Error: {str(e)}")