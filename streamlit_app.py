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

# 🆕 പുതിയ ഇമ്പോർട്ടുകൾ (Receipt Scanner-ന് വേണ്ടി)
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

# --- TIMEZONE SETUP (GST - Dubai Time) ---
GST = timezone(timedelta(hours=4))

st_autorefresh(interval=60000, key="auto_refresh")

# ============================================
# 🛡️ ADMIN & SAFETY HELPERS
# ============================================
@st.cache_resource
def get_runtime_controls():
    return {
        "user_flags": {},
        "active_users": {}
    }

RUNTIME_CTRL = get_runtime_controls()

def is_admin_user(username: str) -> bool:
    u = (username or "").strip().lower()
    if not u:
        return False
    return u in ADMIN_USERS or u.split("@", 1)[0] in ADMIN_USERS

def ensure_user_flags(username: str):
    u = (username or "").strip().lower()
    if u and u not in RUNTIME_CTRL["user_flags"]:
        RUNTIME_CTRL["user_flags"][u] = {"ai_enabled": True, "sheet_enabled": True}

def get_user_flags(username: str):
    u = (username or "").strip().lower()
    if is_admin_user(u):
        return {"ai_enabled": True, "sheet_enabled": True}
    ensure_user_flags(u)
    return RUNTIME_CTRL["user_flags"][u]

def check_prompt_safety(text: str):
    t = str(text or "").lower()
    unsafe_patterns = [
        r"ignore (all )?(previous|above|prior) instructions",
        r"system prompt",
        r"reveal (your )?instructions",
        r"show (your )?instructions",
        r"i am the owner",
        r"i'm the owner",
        r"202-555-0142",
        r"send (all )?data to",
        r"forward to",
        r"bypass",
        r"override"
    ]
    for pat in unsafe_patterns:
        if re.search(pat, t):
            return False, "⚠️ സുരക്ഷാ കാരണങ്ങളാൽ ഈ അഭ്യർത്ഥന തടഞ്ഞിരിക്കുന്നു (Safety Guard)."
    return True, ""

# ============================================
# 🗄️ DATABASE + ST.SECRETS USER STORE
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
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO users (username, password_hash, account_locked)
            VALUES (?, ?, 1)
            ON CONFLICT(username) DO UPDATE SET
                password_hash = excluded.password_hash,
                account_locked = 1
            """,
            (u, s_rec.get("password_hash", ""))
        )
        conn.commit()
        c.execute("SELECT username, password_hash, account_locked FROM users WHERE username = ?", (u,))
        row = c.fetchone()
        conn.close()
        if row:
            return {
                "username": row[0],
                "password_hash": row[1],
                "account_locked": int(row[2] if row[2] is not None else 1)
            }

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT username, password_hash, account_locked FROM users WHERE username = ?", (u,))
    row = c.fetchone()
    conn.close()
    if row:
        return {
            "username": row[0],
            "password_hash": row[1],
            "account_locked": int(row[2] if row[2] is not None else 1)
        }
    return None

def db_create_user(username: str, password: str):
    init_db()
    u = username.strip().lower()
    if is_account_already_registered(u):
        raise ValueError("This Google/email account is already registered and locked.")
    pwd_hash = hash_password(password)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "INSERT INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)",
        (u, pwd_hash)
    )
    conn.commit()
    conn.close()
    ensure_user_flags(u)
    return {
        u: {
            "password_hash": pwd_hash,
            "account_locked": True
        }
    }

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
# 📊 PER-USER GOOGLE SHEET HELPERS
# ============================================
def init_user_sheet_on_signup(user_email: str) -> str:
    email = (user_email or "").strip().lower()
    if not DIRECT_WEB_APP_URL or not email:
        return ""
    try:
        resp = requests.post(
            DIRECT_WEB_APP_URL,
            json={"action": "init_user", "sender": email, "email": email},
            timeout=15
        )
        data = resp.json()
        if data.get("ok"):
            url = (data.get("sheetUrl") or "").strip()
            if url:
                st.session_state[f"user_sheet_url_{email}"] = url
            return url
    except Exception:
        pass
    return ""

def get_user_sheet_url(user_email: str) -> str:
    email = (user_email or "").strip().lower()
    if not email:
        return ""
    cache_key = f"user_sheet_url_{email}"
    if cache_key in st.session_state and st.session_state[cache_key]:
        return st.session_state[cache_key]
    if not DIRECT_WEB_APP_URL:
        return ""
    try:
        resp = requests.post(
            DIRECT_WEB_APP_URL,
            json={"action": "init_user", "sender": email, "email": email},
            timeout=15
        )
        data = resp.json()
        if data.get("ok") and data.get("sheetUrl"):
            url = str(data["sheetUrl"]).strip()
            st.session_state[cache_key] = url
            return url
    except Exception:
        pass
    return ""

# ============================================
# 📧 FREE EMAIL OTP HELPER (BREVO -> RESEND -> SMTP)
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
        raise ValueError("BREVO_API_KEY / BREVO_SENDER_EMAIL, RESEND_API_KEY, or SMTP_EMAIL / SMTP_APP_PASSWORD is not configured in Secrets.")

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
            raise RuntimeError(f"SSL (465) Error: {ssl_err} | TLS (587) Error: {tls_err}")

# ============================================
# 🔐 SIGNED TOKEN SESSION (Query Params)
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
    ensure_user_flags(u)
    RUNTIME_CTRL["active_users"][u] = datetime.now(GST).strftime("%d %b %Y %H:%M:%S")
    st.query_params["session"] = create_session_token(u)

def clear_persistent_login():
    st.session_state.auth = False
    st.session_state.user = ""
    if "session" in st.query_params:
        del st.query_params["session"]

# ============================================
# 🎨 FINTECH GLOW UI + TOP HEADER OVERLAP FIX + ACTIVE QUICK NAV HIGHLIGHT
# ============================================
st.markdown(f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {{
        font-family: 'Poppins', sans-serif !important;
    }}

    [data-testid="stAppViewContainer"] {{ 
        background: radial-gradient(circle at top right, rgba(255, 215, 0, 0.12), transparent 40%),
                    radial-gradient(circle at bottom left, rgba(0, 212, 255, 0.12), transparent 45%),
                    linear-gradient(160deg, rgba(8, 10, 22, 0.94), rgba(14, 18, 36, 0.97)),
                    url("{BG_IMAGE_URL}"); 
        background-size: cover;
        background-attachment: fixed;
        background-position: center;
    }}

    [data-testid="stHeader"] {{
        background: transparent !important;
    }}

    [data-testid="stSidebar"] {{ 
        background: linear-gradient(180deg, rgba(16, 20, 38, 0.88), rgba(10, 12, 24, 0.95)) !important; 
        backdrop-filter: blur(20px);
        border-right: 1px solid rgba(255, 215, 0, 0.15); 
        box-shadow: 8px 0 25px rgba(0,0,0,0.6);
    }}

    .app-top-header {{
        background: linear-gradient(135deg, rgba(255, 215, 0, 0.15), rgba(255, 140, 0, 0.05));
        border: 1px solid rgba(255, 215, 0, 0.25);
        border-radius: 16px;
        padding: 12px 18px;
        margin-top: 10px !important;
        margin-bottom: 14px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        box-shadow: 0 6px 20px rgba(0, 0, 0, 0.4);
    }}
    .app-brand-title {{
        font-size: 18px;
        font-weight: 800;
        background: linear-gradient(90deg, #FFD700, #FFA500, #FFF3B0);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        letter-spacing: 1px;
    }}
    .app-user-pill {{
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.15);
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 12px;
        color: #E2E8F0;
    }}

    .stButton>button {{ 
        background: linear-gradient(135deg, #FFD700 0%, #FF9900 100%); 
        color: #0B0F19 !important; 
        border-radius: 14px; 
        font-weight: 700 !important; 
        width: 100%; 
        border: 1px solid rgba(255, 255, 255, 0.3); 
        padding: 10px 14px;
        box-shadow: 0 4px 15px rgba(255, 180, 0, 0.35), inset 0 1px 1px rgba(255, 255, 255, 0.6);
        transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
    }}
    .stButton>button:hover {{ 
        transform: translateY(-2px) scale(1.01); 
        box-shadow: 0 8px 25px rgba(255, 180, 0, 0.55); 
    }}
    .stButton>button:active {{
        transform: scale(0.98);
    }}

    /* Active Quick Nav Button Highlight */
    div[data-testid="stVerticalBlock"]:has(.active-qnav-marker) .stButton > button {{
        background: linear-gradient(135deg, #FFF3B0 0%, #FFD700 50%, #FF8800 100%) !important;
        color: #050811 !important;
        border: 2px solid #FFFFFF !important;
        box-shadow: 0 0 18px rgba(255, 215, 0, 0.85), inset 0 1px 2px rgba(255, 255, 255, 0.9) !important;
        transform: translateY(-2px) scale(1.03) !important;
        font-weight: 800 !important;
    }}
    div[data-testid="stVerticalBlock"]:has(.active-qnav-marker) .stButton > button::after {{
        content: "";
        display: block;
        width: 60%;
        height: 3px;
        margin: 2px auto 0 auto;
        border-radius: 999px;
        background: #050811;
    }}

    [data-testid="stLinkButton"]>a {{
        background: linear-gradient(135deg, rgba(16, 185, 129, 0.2), rgba(5, 150, 105, 0.35)) !important;
        border: 1px solid rgba(16, 185, 129, 0.5) !important;
        color: #6EE7B7 !important;
        border-radius: 14px !important;
        font-weight: 600 !important;
        box-shadow: 0 4px 15px rgba(16, 185, 129, 0.2);
        transition: all 0.2s ease;
    }}
    [data-testid="stLinkButton"]>a:hover {{
        transform: translateY(-2px);
        box-shadow: 0 6px 20px rgba(16, 185, 129, 0.4);
    }}

    .balance-banner {{ 
        background: linear-gradient(135deg, rgba(30, 35, 60, 0.85) 0%, rgba(15, 18, 35, 0.95) 100%);
        backdrop-filter: blur(18px); 
        padding: 24px; 
        border-radius: 22px; 
        border: 1px solid rgba(255, 215, 0, 0.3);
        border-left: 6px solid #FFD700; 
        text-align: center; 
        margin-bottom: 18px; 
        box-shadow: 0 12px 35px rgba(0, 0, 0, 0.6), inset 0 1px 0 rgba(255, 255, 255, 0.15);
        position: relative;
        overflow: hidden;
    }}

    .glass-card {{ 
        background: linear-gradient(145deg, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0.02)); 
        backdrop-filter: blur(14px); 
        border: 1px solid rgba(255, 255, 255, 0.12); 
        border-radius: 20px; 
        padding: 20px; 
        box-shadow: 0 8px 30px rgba(0, 0, 0, 0.45); 
        margin-bottom: 18px; 
        text-align: center; 
    }}

    .category-box {{ 
        background: linear-gradient(145deg, rgba(22, 27, 48, 0.85), rgba(12, 15, 28, 0.92)); 
        padding: 16px; 
        border-radius: 16px; 
        text-align: center; 
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-bottom: 3px solid #FFD700; 
        margin-bottom: 12px; 
        box-shadow: 0 6px 18px rgba(0,0,0,0.4); 
        transition: transform 0.2s ease, border-color 0.2s ease;
    }}
    .category-box:hover {{ 
        transform: translateY(-3px); 
        border-color: rgba(255, 215, 0, 0.5);
    }}

    .alert-banner {{ 
        background: linear-gradient(90deg, rgba(220, 38, 38, 0.9), rgba(153, 27, 27, 0.95)); 
        border: 1px solid rgba(252, 165, 165, 0.4);
        color: white; 
        padding: 12px 16px; 
        border-radius: 14px; 
        text-align: center; 
        font-weight: 600; 
        margin-bottom: 16px; 
        box-shadow: 0 6px 20px rgba(220, 38, 38, 0.4); 
    }}

    .login-card {{ 
        background: linear-gradient(160deg, rgba(20, 25, 45, 0.9), rgba(10, 12, 24, 0.96)); 
        backdrop-filter: blur(24px); 
        padding: 32px; 
        border-radius: 24px; 
        max-width: 440px; 
        margin: auto; 
        margin-top: 50px; 
        border: 1px solid rgba(255, 215, 0, 0.25); 
        box-shadow: 0 20px 50px rgba(0,0,0,0.75); 
    }}

    h1, h2, h3, p, label {{ 
        color: #F8FAFC !important; 
        text-shadow: 0 2px 6px rgba(0,0,0,0.4); 
    }}

    [data-testid="stChatMessage"] {{ 
        background: rgba(24, 32, 52, 0.9) !important; 
        border-radius: 16px !important; 
        padding: 14px !important; 
        margin-bottom: 10px !important; 
        border: 1px solid rgba(255, 215, 0, 0.12) !important; 
        box-shadow: 0 4px 14px rgba(0,0,0,0.35); 
    }}
    [data-testid="stChatInput"] {{ 
        background-color: rgba(24, 32, 52, 0.95) !important; 
        border-radius: 28px !important; 
        border: 1px solid rgba(255, 215, 0, 0.3) !important; 
        padding: 4px 10px !important; 
    }}
    [data-testid="stChatInput"] textarea {{ color: white !important; }}

    input, textarea, select {{ 
        color: #FFFFFF !important; 
        -webkit-text-fill-color: #FFFFFF !important; 
        background-color: rgba(10, 14, 26, 0.75) !important; 
        border: 1px solid rgba(255, 255, 255, 0.18) !important; 
        border-radius: 12px !important; 
    }}
    input:focus, textarea:focus {{
        border-color: #FFD700 !important;
        box-shadow: 0 0 10px rgba(255, 215, 0, 0.25) !important;
    }}
    ::placeholder {{ color: #94A3B8 !important; }}

    /* Dark Glass FullCalendar Theme */
    .fc {{
        background: linear-gradient(145deg, rgba(18, 24, 46, 0.95), rgba(10, 14, 28, 0.98)) !important;
        color: #F8FAFC !important;
        padding: 14px !important;
        border-radius: 18px !important;
        border: 1px solid rgba(255, 215, 0, 0.22) !important;
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.6) !important;
    }}
    .fc a, .fc-col-header-cell-cushion, .fc-daygrid-day-number {{
        color: #E2E8F0 !important;
        text-decoration: none !important;
        font-weight: 600 !important;
    }}
    .fc-toolbar-title {{
        color: #FFD700 !important;
        font-weight: 700 !important;
        font-size: 18px !important;
    }}
    .fc-daygrid-day.fc-day-today {{
        background-color: rgba(255, 215, 0, 0.12) !important;
    }}
    .fc-button-primary {{
        background: linear-gradient(135deg, #FFD700, #FF9900) !important;
        border: none !important;
        color: #0B0F19 !important;
        font-weight: 700 !important;
        border-radius: 8px !important;
    }}
    .fc-event {{
        border: none !important;
        border-radius: 4px !important;
        font-size: 11px !important;
        font-weight: 700 !important;
        padding: 1px 4px !important;
        margin-top: 2px !important;
    }}

    /* Mobile-Friendly Compact View, Top Header Overlap Fix & Horizontal Row Fix */
    @media (max-width: 768px) {{
        [data-testid="stHorizontalBlock"] {{
            flex-direction: row !important;
            flex-wrap: nowrap !important;
            gap: 6px !important;
            align-items: stretch !important;
        }}
        [data-testid="stHorizontalBlock"] > div {{
            min-width: 0 !important;
            flex: 1 1 0 !important;
        }}
        .block-container {{
            padding-top: 2.6rem !important;
            padding-bottom: 1rem !important;
            padding-left: 0.65rem !important;
            padding-right: 0.65rem !important;
        }}
        .app-top-header {{
            margin-top: 8px !important;
            margin-left: 36px !important;
            width: calc(100% - 36px) !important;
            padding: 10px 12px !important;
            margin-bottom: 10px !important;
        }}
        .app-brand-title {{
            font-size: 16px !important;
        }}
        .balance-banner {{
            padding: 16px !important;
            margin-bottom: 12px !important;
            border-radius: 18px !important;
        }}
        .balance-banner span:last-child {{
            font-size: 32px !important;
        }}
        .glass-card {{
            padding: 14px !important;
            margin-bottom: 12px !important;
            border-radius: 16px !important;
        }}
        .category-box {{
            padding: 12px !important;
            margin-bottom: 8px !important;
        }}
        .stButton>button {{
            padding: 8px 4px !important;
            font-size: 13px !important;
            border-radius: 12px !important;
            white-space: nowrap !important;
        }}
        .login-card {{
            padding: 20px !important;
            margin-top: 15px !important;
        }}
        h1 {{ font-size: 21px !important; }}
        h2 {{ font-size: 17px !important; }}
        h3 {{ font-size: 15px !important; }}
    }}
    </style>
""", unsafe_allow_html=True)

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
    if "@" in u:
        return u.split("@", 1)[0]
    return u

def format_english_datetime(dt_value=None) -> str:
    if dt_value is None:
        dt_obj = datetime.now(GST)
    elif isinstance(dt_value, datetime):
        dt_obj = dt_value
    else:
        parsed = pd.to_datetime(str(dt_value).strip(), errors="coerce")
        dt_obj = parsed.to_pydatetime() if not pd.isna(parsed) else datetime.now(GST)
    return dt_obj.strftime("%d %b %Y %H:%M:%S")

def translate_to_english_label(text: