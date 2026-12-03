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

def translate_to_english_label(text: str, default_label: str = "Expense") -> str:
    raw = (text or "").strip()
    if not raw:
        return default_label
    low = raw.lower()
    mapping = {
        "ചായ": "Tea",
        "കാപ്പി": "Coffee",
        "കോഫി": "Coffee",
        "ഭക്ഷണം": "Food",
        "ചിക്കൻ": "Chicken",
        "മീൻ": "Fish",
        "ബിരിയാണി": "Biryani",
        "കട": "Shop",
        "യാത്ര": "Travel",
        "പെട്രോൾ": "Petrol",
        "വാടക": "Rent",
        "ജയ": "Jaya",
        "شاي": "Tea",
        "قهوة": "Coffee",
        "طعام": "Food",
        "चाय": "Tea",
        "खाना": "Food"
    }
    for k, v in mapping.items():
        if k in low:
            return v
    if GROQ_API_KEY and get_user_flags(st.session_state.get("user", "")).get("ai_enabled", True) and re.search(r"[^\x00-\x7F]", raw):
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

    today_crd = 0.0
    today_deb = 0.0
    month_crd = 0.0
    month_deb = 0.0
    cat_summary_str = "No expense categories yet."
    month_cat_summary_str = "No current month category expenses yet."
    recent_str = "No recent transactions."
    all_tx_lines = []

    if not df_exp.empty and "Date" in df_exp.columns:
        valid_df = df_exp.dropna(subset=["Date"]).copy()
        if not valid_df.empty:
            valid_df = valid_df.sort_values(by="Date", ascending=False)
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

            if not m_rows.empty:
                m_cat_totals = m_rows.groupby("Cat")["Debit"].sum().to_dict()
                m_cat_parts = [f"{k}: ₹{v:,.2f}" for k, v in m_cat_totals.items() if v > 0]
                if m_cat_parts:
                    month_cat_summary_str = ", ".join(m_cat_parts)

            tail_df = valid_df.head(8)
            rec_list = []
            for _, r in tail_df.iterrows():
                dt_lbl = r["Date"].strftime("%d %b %Y")
                if float(r["Debit"]) > 0:
                    rec_list.append(f"[{dt_lbl}] {r['Item']} ({r['Cat']}) - Debit ₹{float(r['Debit']):,.2f}")
                if float(r["Credit"]) > 0:
                    rec_list.append(f"[{dt_lbl}] {r['Item']} - Credit ₹{float(r['Credit']):,.2f}")
            if rec_list:
                recent_str = " | ".join(rec_list)

            for _, r in valid_df.head(60).iterrows():
                dt_iso = r["Date"].strftime("%Y-%m-%d")
                dt_disp = r["Date"].strftime("%d %b %Y")
                deb_v = float(r["Debit"])
                crd_v = float(r["Credit"])
                cat_v = r["Cat"]
                itm_v = str(r["Item"])
                if deb_v > 0:
                    all_tx_lines.append(f"{dt_iso} ({dt_disp}) | {cat_v} | {itm_v} | Debit: ₹{deb_v:,.2f}")
                if crd_v > 0:
                    all_tx_lines.append(f"{dt_iso} ({dt_disp}) | {cat_v} | {itm_v} | Credit: ₹{crd_v:,.2f}")

    safe_daily_spend = max(0.0, bal / remaining_days) if bal > 0 else 0.0
    month_net = month_crd - month_deb
    today_net = today_crd - today_deb

    lent_pending = 0.0
    borrowed_pending = 0.0
    debt_lines = []
    if df_d is not None and not df_d.empty:
        pend = df_d[df_d["Status"] == "Pending"] if "Status" in df_d.columns else df_d
        if not pend.empty:
            lent_pending = float(pend[pend["Type"].astype(str).str.contains("Lent", case=False, na=False)]["Amount"].sum())
            borrowed_pending = float(pend[pend["Type"].astype(str).str.contains("Borrowed", case=False, na=False)]["Amount"].sum())
            for _, dr in pend.head(20).iterrows():
                d_id = dr.get("ID", "")
                debt_lines.append(f"[ID: {d_id}] {dr['Name']} ({dr['Type']}: ₹{float(dr['Amount']):,.2f})")

    debt_summary_str = (
        f"Pending Lent (Receivable): ₹{lent_pending:,.2f}, Pending Borrowed (Payable): ₹{borrowed_pending:,.2f}, "
        f"Net Debt Position (Lent - Borrowed): ₹{lent_pending - borrowed_pending:,.2f}."
    )
    if debt_lines:
        debt_summary_str += " Items: " + ", ".join(debt_lines)

    tx_ledger_str = "\n".join(all_tx_lines) if all_tx_lines else "No transactions available."

    return (
        f"Current Date/Time (GST): {eng_now} (ISO Date: {today_str}). "
        f"Overall Totals -> Available Balance: ₹{bal:,.2f}, Total Credit: ₹{t_in:,.2f}, Total Debit: ₹{t_out:,.2f}. "
        f"Today ({now_gst.strftime('%d %b %Y')}) -> Today Credit: ₹{today_crd:,.2f}, Today Debit: ₹{today_deb:,.2f}, Today Net: ₹{today_net:,.2f}. "
        f"Current Month ({now_gst.strftime('%B %Y')}) -> Month Credit: ₹{month_crd:,.2f}, Month Debit: ₹{month_deb:,.2f}, Month Net: ₹{month_net:,.2f}, Month Category Debits: {month_cat_summary_str}. "
        f"Daily Math & Budget -> Remaining days in month (including today): {remaining_days}, Suggested Safe Daily Spend (Available Balance / Remaining Days): ₹{safe_daily_spend:,.2f}/day. "
        f"All-Time Category Debit Totals -> {cat_summary_str}. "
        f"Debts -> {debt_summary_str} "
        f"Recent Transactions -> {recent_str}. "
        f"\nTRANSACTION LEDGER FOR DATE-RANGE & CATEGORY QUERIES (YYYY-MM-DD | Category | Item | Type/Amount):\n{tx_ledger_str}"
    )

def send_whatsapp_auto(msg):
    account_sid = (st.secrets.get("TWILIO_ACCOUNT_SID", "") or "").strip()
    auth_token = (st.secrets.get("TWILIO_AUTH_TOKEN", "") or "").strip()
    from_wa = (st.secrets.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886") or "").strip()
    wa_to_raw = (st.secrets.get("DEFAULT_WA_PHONE", WA_PHONE) or "").strip()

    if not account_sid or not auth_token or not wa_to_raw:
        return False

    clean_to = wa_to_raw
    if not clean_to.startswith("whatsapp:"):
        clean_to = f"whatsapp:+{clean_to.lstrip('+')}"

    if not from_wa.startswith("whatsapp:"):
        from_wa = f"whatsapp:+{from_wa.lstrip('+')}"

    try:
        client = Client(account_sid, auth_token)
        client.messages.create(from_=from_wa, body=msg, to=clean_to)
        return True
    except Exception as e:
        err_str = str(e)
        if "429" in err_str or "50 daily limit" in err_str.lower():
            return False
        st.warning(f"⚠️ WhatsApp അയക്കാൻ കഴിഞ്ഞില്ല: {e}")
        return False

def compute_updated_balance(amount_val, entry_type) -> float:
    base_bal = float(st.session_state.get("current_balance", 0.0) or 0.0)
    amt_num = float(amount_val or 0.0)
    if str(entry_type).strip().lower() == "credit":
        return base_bal + amt_num
    return base_bal - amt_num

def parse_mixed_dates(date_series):
    parsed = []
    for val in date_series:
        dt = pd.to_datetime(str(val).strip(), errors='coerce')
        if pd.isna(dt):
            dt = pd.to_datetime(str(val).strip(), dayfirst=True, errors='coerce')
        parsed.append(dt)
    return pd.Series(parsed)

def filter_rows_for_user(df: pd.DataFrame, username: str) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    if is_admin_user(username):
        return df.copy()
    sender_col = None
    for col in df.columns:
        if str(col).strip().lower() in ["sender", "user", "username", "owner"]:
            sender_col = col
            break
    if not sender_col:
        return df.copy()
    u = (username or "").strip().lower()
    u_prefix = u.split("@", 1)[0]
    s_vals = df[sender_col].fillna("").astype(str).str.strip().str.lower()
    return df[s_vals.isin([u, u_prefix, ""])].copy()

@st.cache_data(ttl=5)
def load_data(csv_url="", current_user="", sheet_enabled=True, cache_buster=0):
    if not sheet_enabled:
        return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])
    u = (current_user or "").strip().lower()

    if DIRECT_WEB_APP_URL and u:
        try:
            resp = requests.post(
                DIRECT_WEB_APP_URL,
                json={"action": "get_user_data", "sender": u, "email": u},
                timeout=15
            )
            res = resp.json()
            if res.get("ok"):
                if res.get("sheetUrl"):
                    st.session_state[f"user_sheet_url_{u}"] = str(res["sheetUrl"]).strip()
                rows = res.get("rows", [])
                if not rows:
                    return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])
                df = pd.DataFrame(rows)
                df.columns = df.columns.str.strip()
                df['Date'] = parse_mixed_dates(df['Date'])
                df['Debit'] = pd.to_numeric(df['Debit'], errors='coerce').fillna(0)
                df['Credit'] = pd.to_numeric(df['Credit'], errors='coerce').fillna(0)
                return df
        except Exception:
            pass

    try:
        target_csv = (csv_url or DIRECT_CSV_URL or "").strip()
        if not target_csv:
            return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])
        sep = "&" if "?" in target_csv else "?"
        df = pd.read_csv(f"{target_csv}{sep}r={random.randint(1,999999)}_{cache_buster}")
        df.columns = df.columns.str.strip()
        df['Date'] = parse_mixed_dates(df['Date'])
        df['Debit'] = pd.to_numeric(df['Debit'], errors='coerce').fillna(0)
        df['Credit'] = pd.to_numeric(df['Credit'], errors='coerce').fillna(0)
        return filter_rows_for_user(df, current_user)
    except Exception:
        return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])

@st.cache_data(ttl=5)
def load_debts_data(csv_url="", current_user="", sheet_enabled=True, cache_buster=0):
    if not sheet_enabled:
        return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])
    u = (current_user or "").strip().lower()

    if DIRECT_WEB_APP_URL and u:
        try:
            resp = requests.post(
                DIRECT_WEB_APP_URL,
                json={"action": "get_user_debts", "sender": u, "email": u},
                timeout=15
            )
            res = resp.json()
            if res.get("ok") and isinstance(res.get("rows"), list):
                rows = res.get("rows", [])
                if not rows:
                    return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])
                df = pd.DataFrame(rows)
                df.columns = df.columns.str.strip()
                df['Amount'] = pd.to_numeric(df['Amount'], errors='coerce').fillna(0)
                return df
        except Exception:
            pass

    try:
        target_csv = (csv_url or DIRECT_CSV_URL or "").strip()
        if not target_csv:
            return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])
        sep = "&" if "?" in target_csv else "?"
        df = pd.read_csv(f"{target_csv}{sep}r={random.randint(1,999999)}_{cache_buster}")
        df.columns = df.columns.str.strip()
        df['Amount'] = pd.to_numeric(df['Amount'], errors='coerce').fillna(0)
        return filter_rows_for_user(df, current_user)
    except Exception:
        return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])

def refresh_user_sheet_cache():
    st.cache_data.clear()

def get_real_time_sheet_balance(username: str, fallback_bal: float = 0.0) -> float:
    u = (username or "").strip().lower()
    if not u:
        return float(fallback_bal or 0.0)

    time.sleep(0.6)
    refresh_user_sheet_cache()
    fresh_df = load_data(
        DIRECT_CSV_URL,
        current_user=u,
        sheet_enabled=get_user_flags(u).get("sheet_enabled", True),
        cache_buster=random.randint(1000, 999999)
    )
    if fresh_df is not None and not fresh_df.empty:
        c_sum = float(pd.to_numeric(fresh_df["Credit"], errors="coerce").fillna(0).sum())
        d_sum = float(pd.to_numeric(fresh_df["Debit"], errors="coerce").fillna(0).sum())
        return c_sum - d_sum

    return float(fallback_bal or 0.0)

def create_pdf(df):
    try:
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Arial", 'B', 14)
        pdf.cell(190, 10, txt="FINANCE REPORT", ln=True, align='C')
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

def add_new_entry(item, amount, category="Others", type="Debit", entry_date=None):
    try:
        curr_u = st.session_state.get("user", "").strip().lower()
        if not get_user_flags(curr_u).get("sheet_enabled", True):
            return False, "Sheet access is currently turned off by Admin for this account."
        eng_item = translate_to_english_label(item, "Expense")
        eng_cat = translate_to_english_label(category, "Others")
        eng_date = format_english_datetime(entry_date)
        amt_num = float(amount or 0.0)
        payload = {
            "action": "add_entry",
            "item": eng_item,
            "amount": amt_num,
            "category": eng_cat,
            "type": type,
            "date": eng_date,
            "sender": curr_u,
            "email": curr_u
        }
        if DIRECT_WEB_APP_URL:
            resp = requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)
            try:
                res = resp.json()
                if res.get("sheetUrl"):
                    st.session_state[f"user_sheet_url_{curr_u}"] = str(res["sheetUrl"]).strip()
            except Exception:
                pass

        approx_bal = compute_updated_balance(amt_num, type)
        real_bal = get_real_time_sheet_balance(curr_u, fallback_bal=approx_bal)
        st.session_state.current_balance = real_bal

        send_whatsapp_auto(
            f"✅ *AI Entry Added*\n👤 User: {curr_u}\n📝 Item: {eng_item}\n💰 Amt: ₹{amt_num:,.2f}\n💳 *Available Balance: ₹{real_bal:,.2f}*\n📅 Date: {eng_date}"
        )
        return True, f"Entry saved to your sheet: {eng_item} - ₹{amt_num:,.2f} ({type}) | Balance: ₹{real_bal:,.2f}"
    except Exception as e:
        return False, f"Failed to save to sheet: {str(e)}"

def add_debt_via_ai(name, type, amount, date=None):
    try:
        curr_u = st.session_state.get("user", "").strip().lower()
        if not get_user_flags(curr_u).get("sheet_enabled", True):
            return False, "Sheet access is currently turned off by Admin for this account."
        eng_name = translate_to_english_label(name, "Person")
        eng_type = "Lent" if "Lent" in str(type) or "കൊടുത്ത" in str(type) else "Borrowed"
        eng_date_str = " ".join(format_english_datetime(date).split(" ")[0:3])
        amt_num = float(amount or 0.0)
        payload = {
            "action": "add_debt",
            "name": eng_name,
            "type": eng_type,
            "amount": amt_num,
            "date": eng_date_str,
            "sender": curr_u,
            "email": curr_u
        }
        if DIRECT_WEB_APP_URL:
            requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)

        curr_bal = get_real_time_sheet_balance(curr_u, fallback_bal=float(st.session_state.get("current_balance", 0.0) or 0.0))
        st.session_state.current_balance = curr_bal

        send_whatsapp_auto(
            f"🤝 *AI Debt Added*\n👤 Person: {eng_name}\n📌 Type: {eng_type}\n💰 Amt: ₹{amt_num:,.2f}\n💳 *Available Balance: ₹{curr_bal:,.2f}*"
        )
        return True, f"Debt saved to sheet: {eng_type} - {eng_name} - ₹{amt_num:,.2f}"
    except Exception as e:
        return False, f"Failed to save debt: {str(e)}"

def settle_debt_via_ai(debt_id="", person_name="", amount=None, df_debts=None):
    try:
        curr_u = st.session_state.get("user", "").strip().lower()
        if not get_user_flags(curr_u).get("sheet_enabled", True):
            return False, "Sheet access is currently turned off by Admin for this account."

        target_id = str(debt_id or "").strip()
        matched_name = translate_to_english_label(person_name, "Person") if person_name else ""
        matched_amt = None

        if df_debts is not None and not df_debts.empty:
            pend = df_debts[df_debts["Status"] == "Pending"].copy() if "Status" in df_debts.columns else df_debts.copy()
            if not pend.empty:
                if target_id:
                    id_match = pend[pend["ID"].astype(str).str.strip() == target_id]
                    if not id_match.empty:
                        row0 = id_match.iloc[0]
                        matched_name = str(row0.get("Name", matched_name or "Person"))
                        matched_amt = float(row0.get("Amount", 0) or 0)

                if not target_id and person_name:
                    q_low = person_name.strip().lower()
                    name_matches = pend[pend["Name"].astype(str).str.lower().str.contains(re.escape(q_low), na=False)]
                    if name_matches.empty and matched_name:
                        m_low = matched_name.lower()
                        name_matches = pend[pend["Name"].astype(str).str.lower().str.contains(re.escape(m_low), na=False)]

                    if not name_matches.empty:
                        if amount is not None and float(amount) > 0:
                            amt_matches = name_matches[name_matches["Amount"].astype(float) == float(amount)]
                            chosen = amt_matches.iloc[0] if not amt_matches.empty else name_matches.iloc[0]
                        else:
                            chosen = name_matches.iloc[0]
                        target_id = str(chosen.get("ID", "")).strip()
                        matched_name = str(chosen.get("Name", matched_name))
                        matched_amt = float(chosen.get("Amount", 0) or 0)

        if not target_id and not matched_name:
            return False, "No matching pending debt found to settle."

        payload = {
            "action": "settle_debt",
            "id": target_id,
            "name": matched_name,
            "sender": curr_u,
            "email": curr_u
        }
        if DIRECT_WEB_APP_URL:
            requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)

        amt_str = f" (₹{matched_amt:,.2f})" if matched_amt is not None else ""
        curr_bal = get_real_time_sheet_balance(curr_u, fallback_bal=float(st.session_state.get("current_balance", 0.0) or 0.0))
        st.session_state.current_balance = curr_bal

        send_whatsapp_auto(
            f"✅ *AI Debt Settled*\n👤 Person: {matched_name}{amt_str}\n💳 *Available Balance: ₹{curr_bal:,.2f}*"
        )
        return True, f"Debt settled for {matched_name}{amt_str}."
    except Exception as e:
        return False, f"Failed to settle debt: {str(e)}"

# --- 🔒 LOGIN, PERMANENT SINGLE-REGISTRATION SIGN UP & FORGOT PASSWORD (OTP) ---
if not st.session_state.auth:
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.markdown('<div class="login-card">', unsafe_allow_html=True)
        st.subheader("💎 PAICHI EXPENSES")

        mode_tab1, mode_tab2 = st.tabs(["🔑 Login", "📝 Sign Up"])

        with mode_tab1:
            l_user = st.text_input("📧 Email / Username", key="login_user", placeholder="Enter your email or username").strip().lower()
            l_pass = st.text_input("🔑 Password", type="password", key="login_pass", placeholder="Enter your password")

            if st.button("LOGIN 🔓", key="btn_login"):
                user_rec = db_get_user(l_user)
                if not l_user:
                    st.error("❌ Please enter your email or username.")
                elif not l_pass:
                    st.error("❌ Please enter your password.")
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
                    if not r_user:
                        st.error("❌ Please enter your registered email.")
                    elif not db_get_user(r_user):
                        st.error("❌ No account found for this email.")
                    elif "@" not in r_user:
                        st.error("❌ A valid email address is required for OTP.")
                    else:
                        code = f"{random.randint(100000, 999999)}"
                        st.session_state.reset_otp = code
                        st.session_state.reset_otp_email = r_user
                        st.session_state.reset_otp_verified = False
                        try:
                            send_otp_email(r_user, code, purpose="Reset Password")
                            st.success("✅ 6-digit OTP sent to your email. Check Inbox or Spam.")
                        except Exception as e:
                            st.error(f"❌ Failed to send OTP: {e}")

                if st.session_state.reset_otp and st.session_state.reset_otp_email == r_user:
                    r_otp_in = st.text_input("🔢 Enter Reset OTP", key="reset_otp_input", max_chars=6, placeholder="6-digit OTP")
                    if st.button("✅ Verify Reset OTP", key="btn_verify_reset_otp"):
                        if r_otp_in.strip() == st.session_state.reset_otp:
                            st.session_state.reset_otp_verified = True
                            st.success("✅ OTP verified. Enter your new password.")
                        else:
                            st.error("❌ Invalid OTP.")

                if st.session_state.reset_otp_verified and st.session_state.reset_otp_email == r_user:
                    r_new_pass = st.text_input("🔑 New Password", type="password", key="reset_new_pass", placeholder="Enter new password")
                    r_confirm_pass = st.text_input("🔒 Confirm New Password", type="password", key="reset_confirm_pass", placeholder="Re-enter new password")

                    if st.button("RESET PASSWORD 🔁", key="btn_reset_pass"):
                        if not r_new_pass:
                            st.error("❌ Please enter a new password.")
                        elif r_new_pass != r_confirm_pass:
                            st.error("❌ Passwords do not match.")
                        else:
                            new_hash = db_update_password(r_user, r_new_pass)
                            st.session_state.reset_otp = None
                            st.session_state.reset_otp_email = ""
                            st.session_state.reset_otp_verified = False
                            st.success("✅ Password updated.")
                            st.code(f'"{r_user}": {{"password_hash": "{new_hash}"}}', language="json")

        with mode_tab2:
            st.caption("Each Google/Email account can be registered only once.")
            s_user = st.text_input("📧 Google / Email ID", key="signup_user", placeholder="example@gmail.com").strip().lower()

            if is_account_already_registered(s_user):
                st.error("❌ This Google/Email account is already registered and cannot be submitted again.")
            else:
                if st.button("📩 Send Sign Up OTP", key="btn_send_signup_otp"):
                    if not s_user or "@" not in s_user:
                        st.error("❌ Please enter a valid email address.")
                    elif is_account_already_registered(s_user):
                        st.error("❌ This Google/Email account is already registered and cannot be submitted again.")
                    else:
                        code = f"{random.randint(100000, 999999)}"
                        st.session_state.signup_otp = code
                        st.session_state.signup_otp_email = s_user
                        st.session_state.signup_otp_verified = False
                        try:
                            send_otp_email(s_user, code, purpose="Sign Up")
                            st.success("✅ 6-digit OTP sent to your email. Check Inbox or Spam.")
                        except Exception as e:
                            st.error(f"❌ Failed to send OTP: {e}")

                if st.session_state.signup_otp and st.session_state.signup_otp_email == s_user:
                    s_otp_in = st.text_input("🔢 Enter OTP", key="signup_otp_input", max_chars=6, placeholder="6-digit OTP")
                    if st.button("✅ Verify OTP", key="btn_verify_signup_otp"):
                        if s_otp_in.strip() == st.session_state.signup_otp:
                            st.session_state.signup_otp_verified = True
                            st.success("✅ OTP verified. Set your password to complete registration.")
                        else:
                            st.error("❌ Invalid OTP.")

                if st.session_state.signup_otp_verified and st.session_state.signup_otp_email == s_user:
                    s_pass = st.text_input("🔑 Create Password", type="password", key="signup_pass", placeholder="Create your password")
                    s_confirm = st.text_input("🔒 Confirm Password", type="password", key="signup_confirm", placeholder="Re-enter your password")

                    if st.button("COMPLETE SIGN UP ✨", key="btn_signup"):
                        if is_account_already_registered(s_user):
                            st.error("❌ This Google/Email account is already registered and cannot be submitted again.")
                        elif not s_pass:
                            st.error("❌ Please enter a password.")
                        elif s_pass != s_confirm:
                            st.error("❌ Passwords do not match.")
                        else:
                            created_entry = db_create_user(s_user, s_pass)
                            created_sheet_url = init_user_sheet_on_signup(s_user)
                            st.session_state.signup_otp = None
                            st.session_state.signup_otp_email = ""
                            st.session_state.signup_otp_verified = False
                            refresh_user_sheet_cache()
                            if created_sheet_url:
                                st.success(f"✅ നിങ്ങളുടെ സ്വന്തം Google Sheet തയ്യാറായി: {created_sheet_url}")
                            st.info("📌 Add this entry to `USERS_DATA` in Secrets to keep the account across reboots:")
                            st.code(json.dumps(created_entry, indent=2), language="json")
                            set_persistent_login(s_user)
                            st.rerun()

        st.markdown('</div>', unsafe_allow_html=True)

else:
    ensure_user_flags(st.session_state.user)
    RUNTIME_CTRL["active_users"][st.session_state.user] = datetime.now(GST).strftime("%d %b %Y %H:%M:%S")
    user_flags = get_user_flags(st.session_state.user)

    st.markdown(f"""
        <div class="app-top-header">
            <span class="app-brand-title">💎 PAICHI EXPENSES</span>
            <span class="app-user-pill">👤 {format_display_name(st.session_state.user)}</span>
        </div>
    """, unsafe_allow_html=True)

    df = load_data(DIRECT_CSV_URL, current_user=st.session_state.user, sheet_enabled=user_flags["sheet_enabled"])
    t_in, t_out = (df['Credit'].sum(), df['Debit'].sum()) if not df.empty else (0.0, 0.0)
    bal = float(t_in - t_out)
    st.session_state.current_balance = bal

    user_sheet_link = get_user_sheet_url(st.session_state.user)

    st.sidebar.caption(f"👤 {format_display_name(st.session_state.user)}")
    if user_sheet_link:
        st.sidebar.link_button("📊 Open My Google Sheet", user_sheet_link, use_container_width=True)

    st.session_state.compact_mode = st.sidebar.toggle("📱 Compact Mobile View", value=st.session_state.compact_mode)

    if is_admin_user(st.session_state.user):
        with st.sidebar.expander("👑 Admin: Users, AI & Sheet Control", expanded=False):
            st.caption("Active Users:")
            if RUNTIME_CTRL["active_users"]:
                for u_name, seen_dt in RUNTIME_CTRL["active_users"].items():
                    st.write(f"• **{u_name}** — `{seen_dt}`")
            else:
                st.write("No active users recorded yet.")

            st.markdown("---")
            st.caption("Control AI & Sheet per user:")
            for target_u in list(RUNTIME_CTRL["user_flags"].keys()):
                if is_admin_user(target_u):
                    continue
                st.markdown(f"**{target_u}**")
                c_ai, c_sh = st.columns(2)
                ai_val = c_ai.checkbox(
                    "AI ON",
                    value=RUNTIME_CTRL["user_flags"][target_u]["ai_enabled"],
                    key=f"adm_ai_{target_u}"
                )
                sh_val = c_sh.checkbox(
                    "Sheet ON",
                    value=RUNTIME_CTRL["user_flags"][target_u]["sheet_enabled"],
                    key=f"adm_sh_{target_u}"
                )
                RUNTIME_CTRL["user_flags"][target_u]["ai_enabled"] = ai_val
                RUNTIME_CTRL["user_flags"][target_u]["sheet_enabled"] = sh_val

    with st.sidebar.expander("⚙️ Settings"):
        if st.button("🔄 Sync Data"):
            refresh_user_sheet_cache()
            st.rerun()

        if user_sheet_link:
            st.caption("Your Personal Google Sheet:")
            st.code(user_sheet_link, language="text")

        st.session_state.custom_alert_text = st.text_area("Alert Message", value=st.session_state.custom_alert_text)
        st.session_state.low_limit = st.number_input("Low Balance Limit (₹)", value=st.session_state.low_limit)

    menu = ["🏠 Dashboard", "💰 Add Entry", "📅 Calendar", "📊 Report", "🔍 History", "🤝 Debt Tracker", "🤖 AI Chat", "🧠 My AI Buddy"]

    if st.session_state.compact_mode:
        quick_pages = ["🏠 Dashboard", "💰 Add Entry", "📅 Calendar", "📊 Report", "🤖 AI Chat"]
        q_cols = st.columns(len(quick_pages))
        for idx, q_item in enumerate(quick_pages):
            short_lbl = q_item.split(" ")[0]
            is_curr = (st.session_state.active_page == q_item)
            with q_cols[idx]:
                with st.container():
                    if is_curr:
                        st.markdown('<span class="active-qnav-marker" style="display:none;"></span>', unsafe_allow_html=True)
                    if st.button(short_lbl, key=f"qnav_{idx}", help=q_item):
                        st.session_state.active_page = q_item
                        st.rerun()
        page = st.sidebar.radio("Menu", menu, index=menu.index(st.session_state.active_page))
        st.session_state.active_page = page
    else:
        page = st.sidebar.radio("Menu", menu, index=menu.index(st.session_state.active_page))
        st.session_state.active_page = page

    if st.sidebar.button("Logout"):
        clear_persistent_login()
        st.rerun()

    # --- DASHBOARD ---
    if page == "🏠 Dashboard":
        if not user_flags["sheet_enabled"]:
            st.markdown('<div class="alert-banner">🚫 Sheet access is turned off by Admin for this account.</div>', unsafe_allow_html=True)
        elif bal < st.session_state.low_limit:
            st.markdown(f'<div class="alert-banner">⚠️ Low Balance Alert: {st.session_state.custom_alert_text} (₹{bal:,.2f})!</div>', unsafe_allow_html=True)

        if st.session_state.get("compact_mode", True):
            st.markdown(f"""
                <div class="balance-banner" style="padding:16px;">
                    <div style="font-size:13px; color:#E0B0FF; letter-spacing:1px;">AVAILABLE BALANCE</div>
                    <div style="font-size:34px; color:#FFD700; font-family:monospace; margin:4px 0;">₹{bal:,.2f}</div>
                    <div style="display:flex; justify-content:space-around; border-top:1px solid rgba(255,255,255,0.15); padding-top:8px; margin-top:6px; font-size:14px;">
                        <span style="color:#00FF00;">➕ Credit: ₹{t_in:,.2f}</span>
                        <span style="color:#FF3131;">➖ Debit: ₹{t_out:,.2f}</span>
                    </div>
                </div>
            """, unsafe_allow_html=True)
            if user_sheet_link:
                st.link_button("📊 Open My Google Sheet", user_sheet_link, use_container_width=True)
        else:
            st.markdown(f'<div class="balance-banner"><span style="font-size:22px; color:#E0B0FF; letter-spacing: 2px;">AVAILABLE BALANCE</span><br><span style="font-size:50px; color:#FFD700; font-family: monospace;">₹{bal:,.2f}</span></div>', unsafe_allow_html=True)
            if user_sheet_link:
                st.link_button("📊 എന്റെ Google Sheet തുറക്കുക (My Google Sheet)", user_sheet_link, use_container_width=True)
            st.title("Financial Overview")
            st.markdown(f'<div class="glass-card"><h2 style="color:#00FF00;">Credit: ₹{t_in:,.2f}</h2><h2 style="color:#FF3131;">Debit: ₹{t_out:,.2f}</h2></div>', unsafe_allow_html=True)

        if not df.empty and 'Item' in df.columns:
            df['Cat'] = df['Item'].apply(categorize_item_label)
            cats = df.groupby('Cat')['Debit'].sum().to_dict()
            cat_icons = {
                "Food": "🍔",
                "Shop": "🛒",
                "Fish": "🐟",
                "Travel": "⛽",
                "Rent": "🏠",
                "Others": "📦"
            }
            col_count = 2 if st.session_state.get("compact_mode", True) else 3
            cols = st.columns(col_count)
            for idx, (c_name, c_amt) in enumerate(cats.items()):
                if c_amt > 0:
                    icon = cat_icons.get(c_name, "💳")
                    with cols[idx % col_count]:
                        st.markdown(f"""
                            <div class="category-box">
                                <div style="font-size:20px; margin-bottom:2px;">{icon}</div>
                                <span style="color:#94A3B8; font-size:12px;">{c_name}</span><br>
                                <span style="font-size:19px; font-weight:700; color:#FFF;">₹{c_amt:,.2f}</span>
                            </div>
                        """, unsafe_allow_html=True)

    # --- ADD ENTRY ---
    elif page == "💰 Add Entry":
        st.title("Smart Voice Entry 🎙️")

        if "preset_desc" not in st.session_state:
            st.session_state.preset_desc = ""
        if "preset_amt" not in st.session_state:
            st.session_state.preset_am