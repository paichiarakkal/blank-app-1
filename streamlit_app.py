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
TEXT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_VISION_MODELS = [
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-models/muse-spark-open",
]

_secret_vision = st.secrets.get("GROQ_VISION_MODEL", "") or st.secrets.get("VISION_GROQ_MODEL", "")
if isinstance(_secret_vision, str) and _secret_vision.strip():
    VISION_GROQ_MODELS = [m.strip() for m in _secret_vision.split(",") if m.strip() and "qwen3.8-27b" not in m] + DEFAULT_VISION_MODELS
elif isinstance(_secret_vision, list):
    VISION_GROQ_MODELS = [str(m).strip() for m in _secret_vision if str(m).strip() and "qwen3.8-27b" not in str(m)] + DEFAULT_VISION_MODELS
else:
    VISION_GROQ_MODELS = DEFAULT_VISION_MODELS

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
        r"send (all )?data to",
        r"bypass",
        r"override",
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
    conn.execute("CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, account_locked INTEGER DEFAULT 1)")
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
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT 1 FROM users WHERE username = ?", (u,))
    exists = c.fetchone() is not None
    conn.close()
    return exists

def db_get_user(username: str):
    u = (username or "").strip().lower()
    if not u:
        return None
    secrets_users = load_secrets_users()
    s_rec = secrets_users.get(u)
    if isinstance(s_rec, dict) and s_rec.get("password_hash"):
        conn = sqlite3.connect(DB_FILE)
        conn.execute("INSERT OR REPLACE INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)", (u, s_rec.get("password_hash", "")))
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
    u = username.strip().lower()
    if is_account_already_registered(u):
        raise ValueError("Already registered.")
    pwd_hash = hash_password(password)
    conn = sqlite3.connect(DB_FILE)
    conn.execute("INSERT INTO users (username, password_hash, account_locked) VALUES (?, ?, 1)", (u, pwd_hash))
    conn.commit()
    conn.close()
    ensure_user_flags(u)
    return {u: {"password_hash": pwd_hash, "account_locked": True}}

def db_update_password(username: str, new_password: str):
    u = username.strip().lower()
    pwd_hash = hash_password(new_password)
    conn = sqlite3.connect(DB_FILE)
    conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (pwd_hash, u))
    conn.commit()
    conn.close()
    return pwd_hash

# ============================================
# 📊 PER-USER GOOGLE SHEET HELPERS
# ============================================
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
        resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "init_user", "sender": email, "email": email}, timeout=15)
        data = resp.json()
        if data.get("ok") and data.get("sheetUrl"):
            url = str(data["sheetUrl"]).strip()
            st.session_state[cache_key] = url
            return url
    except Exception:
        pass
    return ""

# ============================================
# 📧 STYLISH HTML EMAIL OTP HELPER
# ============================================
def send_otp_email(to_email: str, otp_code: str, purpose: str = "OTP Verification") -> bool:
    plain_text = (
        f"PAICHI EXPENSES\n"
        f"{purpose}\n\n"
        f"Your 6-digit OTP verification code is: {otp_code}\n\n"
        f"Please do not share this code with anyone."
    )

    html_body = f"""
    <!DOCTYPE html>
    <html>
    <body style="margin:0; padding:24px; background-color:#f4f6f9; font-family:Arial, Helvetica, sans-serif;">
      <div style="max-width:520px; margin:0 auto; background:#ffffff; border-radius:12px; overflow:hidden; border:1px solid #e2e8f0; box-shadow:0 4px 14px rgba(0,0,0,0.06);">
        <div style="background:linear-gradient(135deg, #111827, #1f2937); padding:20px 24px; color:#ffffff;">
          <div style="font-size:18px; font-weight:700; letter-spacing:0.8px; color:#fbbf24;">PAICHI EXPENSES</div>
          <div style="font-size:13px; color:#d1d5db; margin-top:4px;">{purpose}</div>
        </div>
        <div style="padding:28px 24px; color:#1e293b;">
          <p style="margin:0 0 12px 0; font-size:15px;">Hello,</p>
          <p style="margin:0 0 20px 0; font-size:14px; color:#475569; line-height:1.5;">
            Use the one-time verification code below to complete your <strong>PAICHI EXPENSES</strong> request:
          </p>
          <div style="background:#f8fafc; border:1px dashed #94a3b8; border-radius:10px; padding:18px; text-align:center; margin:18px 0;">
            <div style="font-size:11px; text-transform:uppercase; letter-spacing:1.5px; color:#64748b; margin-bottom:6px;">Verification Code</div>
            <div style="font-size:32px; font-weight:800; letter-spacing:8px; color:#0f172a; font-family:monospace;">{otp_code}</div>
          </div>
          <p style="margin:20px 0 0 0; font-size:12px; color:#64748b; line-height:1.5;">
            If you did not request this code, please ignore this email. Never share your OTP with anyone.
          </p>
        </div>
        <div style="background:#f1f5f9; padding:14px 24px; font-size:11px; color:#64748b; text-align:center;">
          PAICHI EXPENSES • Automated Security Notification
        </div>
      </div>
    </body>
    </html>
    """

    brevo_key = (st.secrets.get("BREVO_API_KEY", BREVO_API_KEY) or "").strip()
    brevo_sender = (st.secrets.get("BREVO_SENDER_EMAIL", BREVO_SENDER_EMAIL) or "").strip()
    resend_key = (st.secrets.get("RESEND_API_KEY", RESEND_API_KEY) or "").strip()
    from_email = (st.secrets.get("OTP_FROM_EMAIL", OTP_FROM_EMAIL) or "onboarding@resend.dev").strip()

    if brevo_key and brevo_sender:
        resp = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": brevo_key, "Content-Type": "application/json"},
            json={
                "sender": {"name": "PAICHI EXPENSES", "email": brevo_sender},
                "to": [{"email": to_email}],
                "subject": f"PAICHI EXPENSES - {purpose} OTP",
                "textContent": plain_text,
                "htmlContent": html_body,
            },
            timeout=15,
        )
        if resp.status_code in (200, 201, 202):
            return True
        raise RuntimeError(f"Brevo Error: {resp.text}")

    if resend_key:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
            json={
                "from": from_email,
                "to": [to_email],
                "subject": f"PAICHI EXPENSES - {purpose} OTP",
                "text": plain_text,
                "html": html_body,
            },
            timeout=15,
        )
        if resp.status_code in (200, 201):
            return True
        raise RuntimeError(f"Resend Error: {resp.text}")

    sender = (st.secrets.get("SMTP_EMAIL", SMTP_EMAIL) or "").strip()
    app_pwd = (st.secrets.get("SMTP_APP_PASSWORD", SMTP_APP_PASSWORD) or "").replace(" ", "").strip()
    if not sender or not app_pwd:
        raise ValueError("Email config missing.")

    msg = EmailMessage()
    msg["Subject"] = f"PAICHI EXPENSES - {purpose} OTP"
    msg["From"] = f"PAICHI EXPENSES <{sender}>"
    msg["To"] = to_email
    msg.set_content(plain_text)
    msg.add_alternative(html_body, subtype="html")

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
# 🎨 UI STYLES (FINTECH GLOW)
# ============================================
st.markdown(f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700;800&display=swap');
    html, body, [class*="css"] {{ font-family: 'Poppins', sans-serif !important; }}
    [data-testid="stAppViewContainer"] {{ background: radial-gradient(circle at top right, rgba(255, 215, 0, 0.12), transparent 40%), radial-gradient(circle at bottom left, rgba(0, 212, 255, 0.12), transparent 45%), linear-gradient(160deg, rgba(8, 10, 22, 0.94), rgba(14, 18, 36, 0.97)), url("{BG_IMAGE_URL}"); background-size: cover; background-attachment: fixed; background-position: center; }}
    [data-testid="stHeader"] {{ background: transparent !important; }}
    [data-testid="stSidebar"] {{ background: linear-gradient(180deg, rgba(16, 20, 38, 0.88), rgba(10, 12, 24, 0.95)) !important; backdrop-filter: blur(20px); border-right: 1px solid rgba(255, 215, 0, 0.15); box-shadow: 8px 0 25px rgba(0,0,0,0.6); }}
    .app-top-header {{ background: linear-gradient(135deg, rgba(255, 215, 0, 0.15), rgba(255, 140, 0, 0.05)); border: 1px solid rgba(255, 215, 0, 0.25); border-radius: 16px; padding: 12px 18px; margin-top: 10px !important; margin-bottom: 14px; display: flex; justify-content: space-between; align-items: center; box-shadow: 0 6px 20px rgba(0, 0, 0, 0.4); }}
    .app-brand-title {{ font-size: 18px; font-weight: 800; background: linear-gradient(90deg, #FFD700, #FFA500, #FFF3B0); -webkit-background-clip: text; -webkit-text-fill-color: transparent; letter-spacing: 1px; }}
    .app-user-pill {{ background: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.15); padding: 4px 12px; border-radius: 20px; font-size: 12px; color: #E2E8F0; }}
    .stButton>button {{ background: linear-gradient(135deg, #FFD700 0%, #FF9900 100%); color: #0B0F19 !important; border-radius: 14px; font-weight: 700 !important; width: 100%; border: 1px solid rgba(255, 255, 255, 0.3); padding: 10px 14px; box-shadow: 0 4px 15px rgba(255, 180, 0, 0.35), inset 0 1px 1px rgba(255, 255, 255, 0.6); transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1); }}
    .stButton>button:hover {{ transform: translateY(-2px) scale(1.01); box-shadow: 0 8px 25px rgba(255, 180, 0, 0.55); }}
    .balance-banner {{ background: linear-gradient(135deg, rgba(30, 35, 60, 0.85) 0%, rgba(15, 18, 35, 0.95) 100%); backdrop-filter: blur(18px); padding: 24px; border-radius: 22px; border: 1px solid rgba(255, 215, 0, 0.3); border-left: 6px solid #FFD700; text-align: center; margin-bottom: 18px; box-shadow: 0 12px 35px rgba(0, 0, 0, 0.6), inset 0 1px 0 rgba(255, 255, 255, 0.15); position: relative; overflow: hidden; }}
    .glass-card {{ background: linear-gradient(145deg, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0.02)); backdrop-filter: blur(14px); border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 20px; padding: 20px; box-shadow: 0 8px 30px rgba(0, 0, 0, 0.45); margin-bottom: 18px; text-align: center; }}
    .category-box {{ background: linear-gradient(145deg, rgba(22, 27, 48, 0.85), rgba(12, 15, 28, 0.92)); padding: 16px; border-radius: 16px; text-align: center; border: 1px solid rgba(255, 255, 255, 0.08); border-bottom: 3px solid #FFD700; margin-bottom: 12px; box-shadow: 0 6px 18px rgba(0,0,0,0.4); transition: transform 0.2s ease, border-color 0.2s ease; }}
    .category-box:hover {{ transform: translateY(-3px); border-color: rgba(255, 215, 0, 0.5); }}
    .alert-banner {{ background: linear-gradient(90deg, rgba(220, 38, 38, 0.9), rgba(153, 27, 27, 0.95)); border: 1px solid rgba(252, 165, 165, 0.4); color: white; padding: 12px 16px; border-radius: 14px; text-align: center; font-weight: 600; margin-bottom: 16px; box-shadow: 0 6px 20px rgba(220, 38, 38, 0.4); }}
    .login-card {{ background: linear-gradient(160deg, rgba(20, 25, 45, 0.9), rgba(10, 12, 24, 0.96)); backdrop-filter: blur(24px); padding: 32px; border-radius: 24px; max-width: 440px; margin: auto; margin-top: 50px; border: 1px solid rgba(255, 215, 0, 0.25); box-shadow: 0 20px 50px rgba(0,0,0,0.75); }}
    h1, h2, h3, p, label {{ color: #F8FAFC !important; text-shadow: 0 2px 6px rgba(0,0,0,0.4); }}
    [data-testid="stChatMessage"] {{ background: rgba(24, 32, 52, 0.9) !important; border-radius: 16px !important; padding: 14px !important; margin-bottom: 10px !important; border: 1px solid rgba(255, 215, 0, 0.12) !important; box-shadow: 0 4px 14px rgba(0,0,0,0.35); }}
    [data-testid="stChatInput"] {{ background-color: rgba(24, 32, 52, 0.95) !important; border-radius: 28px !important; border: 1px solid rgba(255, 215, 0, 0.3) !important; padding: 4px 10px !important; }}
    [data-testid="stChatInput"] textarea {{ color: white !important; }}
    input, textarea, select {{ color: #FFFFFF !important; -webkit-text-fill-color: #FFFFFF !important; background-color: rgba(10, 14, 26, 0.75) !important; border: 1px solid rgba(255, 255, 255, 0.18) !important; border-radius: 12px !important; }}
    input:focus, textarea:focus {{ border-color: #FFD700 !important; box-shadow: 0 0 10px rgba(255, 215, 0, 0.25) !important; }}
    ::placeholder {{ color: #94A3B8 !important; }}
    .fc {{ background: linear-gradient(145deg, rgba(18, 24, 46, 0.95), rgba(10, 14, 28, 0.98)) !important; color: #F8FAFC !important; padding: 14px !important; border-radius: 18px !important; border: 1px solid rgba(255, 215, 0, 0.22) !important; box-shadow: 0 10px 30px rgba(0, 0, 0, 0.6) !important; }}
    .fc a, .fc-col-header-cell-cushion, .fc-daygrid-day-number {{ color: #E2E8F0 !important; text-decoration: none !important; font-weight: 600 !important; }}
    .fc-toolbar-title {{ color: #FFD700 !important; font-weight: 700 !important; font-size: 18px !important; }}
    .fc-daygrid-day.fc-day-today {{ background-color: rgba(255, 215, 0, 0.12) !important; }}
    .fc-button-primary {{ background: linear-gradient(135deg, #FFD700, #FF9900) !important; border: none !important; color: #0B0F19 !important; font-weight: 700 !important; border-radius: 8px !important; }}
    .fc-event {{ border: none !important; border-radius: 4px !important; font-size: 11px !important; font-weight: 700 !important; padding: 1px 4px !important; margin-top: 2px !important; }}
    @media (max-width: 768px) {{
        [data-testid="stHorizontalBlock"] {{ flex-direction: row !important; flex-wrap: nowrap !important; gap: 6px !important; align-items: stretch !important; }}
        [data-testid="stHorizontalBlock"] > div {{ min-width: 0 !important; flex: 1 1 0 !important; }}
        .block-container {{ padding-top: 2.6rem !important; padding-bottom: 1rem !important; padding-left: 0.65rem !important; padding-right: 0.65rem !important; }}
        .app-top-header {{ display: none !important; }}
        .balance-banner {{ padding: 16px !important; margin-bottom: 12px !important; border-radius: 18px !important; }}
        .balance-banner span:last-child {{ font-size: 32px !important; }}
        .glass-card {{ padding: 14px !important; margin-bottom: 12px !important; border-radius: 16px !important; }}
        .category-box {{ padding: 12px !important; margin-bottom: 8px !important; }}
        .stButton>button {{ padding: 8px 4px !important; font-size: 13px !important; border-radius: 12px !important; white-space: nowrap !important; }}
        .login-card {{ padding: 20px !important; margin-top: 15px !important; }}
        h1 {{ font-size: 20px !important; }}
        h2 {{ font-size: 17px !important; }}
        h3 {{ font-size: 15px !important; }}
    }}
    </style>
""", unsafe_allow_html=True)

if 'auth' not in st.session_state:
    st.session_state.auth, st.session_state.user = False, ""
if 'custom_alert_text' not in st.session_state:
    st.session_state.custom_alert_text = "Low balance alert"
if 'low_limit' not in st.session_state:
    st.session_state.low_limit = 6000
if "last_processed_prompt" not in st.session_state:
    st.session_state.last_processed_prompt = None
if "pending_entry" not in st.session_state:
    st.session_state.pending_entry = None
if "ai_action_notice" not in st.session_state:
    st.session_state.ai_action_notice = None
if "entry_saved_flag" not in st.session_state:
    st.session_state.entry_saved_flag = False
if "is_submitting_entry" not in st.session_state:
    st.session_state.is_submitting_entry = False
if "last_entry_fp" not in st.session_state:
    st.session_state.last_entry_fp = ""
if "last_entry_ts" not in st.session_state:
    st.session_state.last_entry_ts = 0.0
if "ai_chat_key_id" not in st.session_state:
    st.session_state.ai_chat_key_id = 0
if "last_voice_text" not in st.session_state:
    st.session_state.last_voice_text = ""
if "last_heard_text" not in st.session_state:
    st.session_state.last_heard_text = ""
if "ai_chat_history" not in st.session_state:
    st.session_state.ai_chat_history = []
if "current_balance" not in st.session_state:
    st.session_state.current_balance = 0.0
if "compact_mode" not in st.session_state:
    st.session_state.compact_mode = True
if "active_page" not in st.session_state:
    st.session_state.active_page = "🏠 Dashboard"
if "scanned_receipt_items" not in st.session_state:
    st.session_state.scanned_receipt_items = []

if "signup_otp" not in st.session_state:
    st.session_state.signup_otp = None
if "signup_otp_email" not in st.session_state:
    st.session_state.signup_otp_email = ""
if "signup_otp_verified" not in st.session_state:
    st.session_state.signup_otp_verified = False

if "reset_otp" not in st.session_state:
    st.session_state.reset_otp = None
if "reset_otp_email" not in st.session_state:
    st.session_state.reset_otp_email = ""
if "reset_otp_verified" not in st.session_state:
    st.session_state.reset_otp_verified = False

restore_session_from_url()

# --- HELPER FUNCTIONS ---
def safe_parse_amount(raw_amt) -> float:
    if raw_amt is None:
        return 0.0
    if isinstance(raw_amt, (int, float)):
        val = float(raw_amt)
        return val if val == val else 0.0
    cleaned = re.sub(r"[^0-9.]", "", str(raw_amt).strip())
    if not cleaned:
        return 0.0
    try:
        val = float(cleaned)
        return val if val == val else 0.0
    except Exception:
        return 0.0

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
        "ചായ": "Tea", "കാപ്പി": "Coffee", "കോഫി": "Coffee", "ഭക്ഷണം": "Food", "ചിക്കൻ": "Chicken",
        "മീൻ": "Fish", "ബിരിയാണി": "Biryani", "കട": "Shop", "യാത്ര": "Travel", "പെട്രോൾ": "Petrol",
        "വാടക": "Rent", "തക്കാളി": "Tomato", "ജയ": "Jaya", "شاي": "Tea", "قهوة": "Coffee",
        "طعام": "Food", "चाय": "Tea", "खाना": "Food"
    }
    for k, v in mapping.items():
        if k in low:
            return v
    if GROQ_API_KEY and get_user_flags(st.session_state.get("user", "")).get("ai_enabled", True) and re.search(r"[^\x00-\x7F]", raw):
        try:
            client = Groq(api_key=GROQ_API_KEY)
            resp = client.chat.completions.create(
                model=TEXT_GROQ_MODEL,
                messages=[
                    {"role": "system", "content": "Translate to clean concise English. Return ONLY English text."},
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
    if any(w in low for w in ["food", "tea", "coffee", "biryani", "meal", "lunch", "dinner", "breakfast", "egg", "milk", "banana", "tomato", "veg", "vege", "bakery", "ഭക്ഷണം", "ചായ", "കോഫി", "ഹോട്ടൽ", "ബിരിയാണി", "തക്കാളി"]):
        return "Food"
    elif any(w in low for w in ["shop", "shope", "store", "supermarket", "grocery", "cat food", "കട", "സാധനങ്ങൾ", "സൂപ്പർമാർക്കറ്റ്"]):
        return "Shop"
    elif any(w in low for w in ["fish", "meat", "chicken", "mutton", "മീൻ", "ഇറച്ചി", "ചിക്കൻ"]):
        return "Fish"
    elif any(w in low for w in ["travel", "petrol", "fuel", "taxi", "bus", "metro", "auto", "യാത്ര", "പെട്രോൾ", "വണ്ടി", "ടാക്സി"]):
        return "Travel"
    elif any(w in low for w in ["rent", "room", "വാടക", "റൂം"]):
        return "Rent"
    return "Others"

def scan_receipt_with_ai(image_file):
    if not GROQ_API_KEY:
        return {"error": "GROQ_API_KEY missing."}
    try:
        image_bytes = image_file.getvalue() if hasattr(image_file, "getvalue") else image_file.read()

        # Resize image to keep token usage low and avoid OTPM rate limits
        try:
            img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            img.thumbnail((1024, 1024))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=75)
            base64_image = base64.b64encode(buf.getvalue()).decode("utf-8")
        except Exception:
            base64_image = base64.b64encode(image_bytes).decode("utf-8")

        client = Groq(api_key=GROQ_API_KEY)
        prompt = (
            "Extract expense line items from this receipt as JSON only:\n"
            '{"items":[{"item":"Name","amount":10,"category":"Food"}]}'
        )

        ordered_models = [
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "meta-llama/llama-4-maverick-17b-128e-instruct",
        ] + [m for m in VISION_GROQ_MODELS if "qwen3.8-27b" not in m]

        last_err = None
        for v_model in ordered_models:
            try:
                response = client.chat.completions.create(
                    model=v_model,
                    max_tokens=500,
                    temperature=0.1,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}},
                            ],
                        }
                    ],
                )
                result_text = (response.choices[0].message.content or "").strip()
                json_match = re.search(r"\{.*\}", result_text, re.DOTALL)
                raw_json = json_match.group(0) if json_match else result_text
                parsed = json.loads(raw_json)

                cleaned_items = []
                raw_list = parsed.get("items", []) if isinstance(parsed, dict) else []
                for row in raw_list:
                    if isinstance(row, dict):
                        itm_name = translate_to_english_label(str(row.get("item", "")).strip(), "Expense")
                        amt_val = safe_parse_amount(row.get("amount", 0))
                        cat_val = str(row.get("category", "")).strip()
                        if cat_val not in ["Food", "Shop", "Fish", "Travel", "Rent", "Others"]:
                            cat_val = categorize_item_label(itm_name)
                        if amt_val > 0 and itm_name:
                            cleaned_items.append({"item": itm_name, "amount": amt_val, "date": None, "category": cat_val})

                if cleaned_items:
                    return {"items": cleaned_items}
            except Exception as err:
                last_err = err
                err_low = str(err).lower()
                if any(k in err_low for k in ["429", "rate_limit", "model_not_found", "404", "decommissioned", "does not exist"]):
                    continue
                raise

        return {"error": str(last_err) if last_err else "No valid line items found."}
    except Exception as e:
        return {"error": str(e)}

def build_full_financial_context(df_exp: pd.DataFrame, df_d: pd.DataFrame) -> str:
    now_gst = datetime.now(GST)
    eng_now = now_gst.strftime("%d %b %Y %H:%M:%S")

    t_in = float(df_exp["Credit"].sum()) if not df_exp.empty else 0.0
    t_out = float(df_exp["Debit"].sum()) if not df_exp.empty else 0.0
    bal = t_in - t_out

    cat_summary_str = "No expense categories yet."
    all_tx_lines = []

    if not df_exp.empty and "Date" in df_exp.columns:
        valid_df = df_exp.dropna(subset=["Date"]).copy()
        if not valid_df.empty:
            valid_df = valid_df.sort_values(by="Date", ascending=False)
            valid_df["Cat"] = valid_df["Item"].apply(categorize_item_label)
            cat_totals = valid_df.groupby("Cat")["Debit"].sum().to_dict()
            cat_parts = [f"{k}: ₹{v:,.2f}" for k, v in cat_totals.items() if v > 0]
            if cat_parts:
                cat_summary_str = ", ".join(cat_parts)

            for _, r in valid_df.head(60).iterrows():
                dt_iso = r["Date"].strftime("%Y-%m-%d")
                deb_v = float(r["Debit"])
                crd_v = float(r["Credit"])
                if deb_v > 0:
                    all_tx_lines.append(f"{dt_iso} | {r['Cat']} | {r['Item']} | Debit: ₹{deb_v:,.2f}")
                if crd_v > 0:
                    all_tx_lines.append(f"{dt_iso} | {r['Cat']} | {r['Item']} | Credit: ₹{crd_v:,.2f}")

    tx_ledger_str = "\n".join(all_tx_lines) if all_tx_lines else "No transactions available."

    return (
        f"Current Date/Time (GST): {eng_now}. "
        f"Overall Totals -> Available Balance: ₹{bal:,.2f}, Total Credit: ₹{t_in:,.2f}, Total Debit: ₹{t_out:,.2f}. "
        f"All-Time Category Debit Totals -> {cat_summary_str}. "
        f"\nTRANSACTION LEDGER:\n{tx_ledger_str}"
    )

def send_whatsapp_auto(msg):
    account_sid = (st.secrets.get("TWILIO_ACCOUNT_SID", "") or "").strip()
    auth_token = (st.secrets.get("TWILIO_AUTH_TOKEN", "") or "").strip()
    from_wa = (st.secrets.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886") or "").strip()
    wa_to_raw = (st.secrets.get("DEFAULT_WA_PHONE", WA_PHONE) or "").strip()
    if not account_sid or not auth_token or not wa_to_raw:
        return False
    clean_to = wa_to_raw if wa_to_raw.startswith("whatsapp:") else f"whatsapp:+{wa_to_raw.lstrip('+')}"
    if not from_wa.startswith("whatsapp:"):
        from_wa = f"whatsapp:+{from_wa.lstrip('+')}"
    try:
        client = Client(account_sid, auth_token)
        client.messages.create(from_=from_wa, body=msg, to=clean_to)
        return True
    except Exception:
        return False

def compute_updated_balance(amount_val, entry_type) -> float:
    base_bal = safe_parse_amount(st.session_state.get("current_balance", 0.0))
    amt_num = safe_parse_amount(amount_val)
    return base_bal + amt_num if str(entry_type).strip().lower() in ["credit", "c", "income"] else base_bal - amt_num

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

@st.cache_data(ttl=45)
def load_data(csv_url="", current_user="", sheet_enabled=True, cache_buster=0):
    if not sheet_enabled:
        return pd.DataFrame(columns=['Date', 'Item', 'Debit', 'Credit'])
    u = (current_user or "").strip().lower()
    if DIRECT_WEB_APP_URL and u:
        try:
            resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "get_user_data", "sender": u, "email": u}, timeout=15)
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

@st.cache_data(ttl=45)
def load_debts_data(csv_url="", current_user="", sheet_enabled=True, cache_buster=0):
    if not sheet_enabled:
        return pd.DataFrame(columns=['ID', 'Name', 'Type', 'Amount', 'Date', 'Status', 'Sender'])
    u = (current_user or "").strip().lower()
    if DIRECT_WEB_APP_URL and u:
        try:
            resp = requests.post(DIRECT_WEB_APP_URL, json={"action": "get_user_debts", "sender": u, "email": u}, timeout=15)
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

def create_pdf(df):
    try:
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Arial", 'B', 14)
        pdf.cell(190, 10, txt="FINANCE REPORT", ln=True, align='C')
        pdf.ln(10)
        pdf.set_font("Arial", 'B', 10)
        widths = {"Date": 30, "Item": 85, "Debit": 35, "Credit": 35}
        for col in widths:
            pdf.cell(widths[col], 10, txt=col, border=1, align='C')
        pdf.ln()
        pdf.set_font("Arial", size=9)
        for _, row in df.iterrows():
            if pdf.get_y() > 260:
                pdf.add_page()
            y_start = pdf.get_y()
            pdf.cell(30, 10, txt=str(row['Date']), border=0)
            x_after_date = pdf.get_x()
            pdf.multi_cell(85, 5, txt=str(row['Item']).encode('ascii', 'ignore').decode('ascii'), border=0)
            h = max(10, pdf.get_y() - y_start)
            pdf.set_xy(x_after_date + 85, y_start)
            pdf.cell(35, h, txt=str(row['Debit']), border=0, align='R')
            pdf.cell(35, h, txt=str(row['Credit']), border=0, align='R')
            pdf.set_xy(10, y_start)
            for w in widths.values():
                pdf.cell(w, h, txt="", border=1)
            pdf.set_y(y_start + h)
        return bytes(pdf.output())
    except Exception:
        return None

def save_single_sheet_row(item, amount, category="Others", entry_type="Debit", entry_date=None):
    curr_u = (st.session_state.get("user", "") or "").strip().lower()
    if not get_user_flags(curr_u).get("sheet_enabled", True):
        return False, "Sheet access is off.", None
    amt_num = safe_parse_amount(amount)
    if amt_num <= 0:
        return False, "Amount must be > 0.", None
    eng_item = translate_to_english_label(item, "Expense")
    eng_cat = translate_to_english_label(category, "Others")
    eng_date = format_english_datetime(entry_date)
    norm_type = "Credit" if str(entry_type).strip().lower() in ["credit", "c", "income"] else "Debit"
    payload = {"action": "add_entry", "item": eng_item, "amount": amt_num, "category": eng_cat, "type": norm_type, "date": eng_date, "sender": curr_u, "email": curr_u}
    updated_bal = compute_updated_balance(amt_num, norm_type)
    if DIRECT_WEB_APP_URL:
        resp = requests.post(DIRECT_WEB_APP_URL, json=payload, timeout=15)
        resp.raise_for_status()
        try:
            res = resp.json()
            if res.get("sheetUrl"):
                st.session_state[f"user_sheet_url_{curr_u}"] = str(res["sheetUrl"]).strip()
            if "balance" in res and res["balance"] is not None:
                updated_bal = safe_parse_amount(res["balance"])
        except Exception:
            pass
    st.session_state.current_balance = updated_bal
    return True, f"{eng_item} - ₹{amt_num:,.2f} ({norm_type})", updated_bal

def add_new_entry(item, amount, category="Others", type="Debit", entry_date=None):
    try:
        curr_u = (st.session_state.get("user", "") or "").strip().lower()
        amt_num = safe_parse_amount(amount)
        if amt_num <= 0:
            return False, "⚠️ തുക പൂജ്യം (0) ആകാൻ പാടില്ല."
        eng_item = translate_to_english_label(item, "Expense")
        eng_date = format_english_datetime(entry_date)
        ok, desc_txt, real_bal = save_single_sheet_row(eng_item, amt_num, category, type, eng_date)
        if not ok:
            return False, desc_txt
        refresh_user_sheet_cache()
        send_whatsapp_auto(f"✅ *AI Entry Added*\n👤 User: {curr_u}\n📝 Item: {eng_item}\n💰 Amt: ₹{amt_num:,.2f}\n💳 *Available Balance: ₹{real_bal:,.2f}*\n📅 Date: {eng_date}")
        return True, f"Entry saved to your sheet: {desc_txt} | Balance: ₹{real_bal:,.2f}"
    except Exception as e:
        return False, f"Failed to save to sheet: {str(e)}"

def add_bulk_entries(items_list):
    try:
        curr_u = (st.session_state.get("user", "") or "").strip().lower()
        if not get_user_flags(curr_u).get("sheet_enabled", True):
            return False, "Sheet access is off."
        if not items_list:
            return False, "No items selected."
        saved_lines = []
        for row in items_list:
            itm = row.get("item", "Expense")
            amt = safe_parse_amount(row.get("amount", 0))
            cat = row.get("category", "Others")
            ty = row.get("type", "Debit")
            dt_v = row.get("date")
            if amt > 0:
                ok, desc_txt, _ = save_single_sheet_row(itm, amt, cat, ty, dt_v)
                if ok:
                    saved_lines.append(f"• {desc_txt}")
        if not saved_lines:
            return False, "No valid positive amounts found."
        real_bal = safe_parse_amount(st.session_state.get("current_balance", 0.0))
        refresh_user_sheet_cache()
        send_whatsapp_auto(f"🧾 *Bill Items Added ({len(saved_lines)} items)*\n👤 User: {curr_u}\n" + "\n".join(saved_lines[:15]) + f"\n💳 *Available Balance: ₹{real_bal:,.2f}*")
        return True, f"Saved {len(saved_lines)} bill items to your Google Sheet!"
    except Exception as e:
        return False, f"Failed to save bill items: {str(e)}"

# --- 🔒 LOGIN SCREEN ---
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
        with mode_tab2:
            st.caption("Each Google/Email account can be registered only once.")
            s_user = st.text_input("📧 Google / Email ID", key="signup_user").strip().lower()
            if is_account_already_registered(s_user):
                st.error("❌ This Google/Email account is already registered.")
            else:
                if st.button("📩 Send Sign Up OTP", key="btn_send_signup_otp"):
                    if not s_user or "@" not in s_user:
                        st.error("❌ Please enter a valid email address.")
                    else:
                        code = f"{random.randint(100000, 999999)}"
                        st.session_state.signup_otp = code
                        st.session_state.signup_otp_email = s_user
                        st.session_state.signup_otp_verified = False
                        try:
                            send_otp_email(s_user, code, purpose="Sign Up")
                            st.success("✅ 6-digit OTP sent to your email.")
                        except Exception as e:
                            st.error(f"❌ Failed to send OTP: {e}")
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
                        if not s_pass:
                            st.error("❌ Please enter a password.")
                        elif s_pass != s_confirm:
                            st.error("❌ Passwords do not match.")
                        else:
                            db_create_user(s_user, s_pass)
                            st.session_state.signup_otp = None
                            st.session_state.signup_otp_email = ""
                            st.session_state.signup_otp_verified = False
                            refresh_user_sheet_cache()
                            set_persistent_login(s_user)
                            st.rerun()
        st.markdown('</div>', unsafe_allow_html=True)
else:
    ensure_user_flags(st.session_state.user)
    RUNTIME_CTRL["active_users"][st.session_state.user] = datetime.now(GST).strftime("%d %b %Y %H:%M:%S")
    user_flags = get_user_flags(st.session_state.user)
    st.markdown(f'<div class="app-top-header"><span class="app-brand-title">💎 PAICHI EXPENSES</span><span class="app-user-pill">👤 {format_display_name(st.session_state.user)}</span></div>', unsafe_allow_html=True)
    df = load_data(DIRECT_CSV_URL, current_user=st.session_state.user, sheet_enabled=user_flags["sheet_enabled"])
    t_in, t_out = (df['Credit'].sum(), df['Debit'].sum()) if not df.empty else (0.0, 0.0)
    bal = float(t_in - t_out)
    st.session_state.current_balance = bal
    user_sheet_link = get_user_sheet_url(st.session_state.user)
    st.sidebar.caption(f"👤 {format_display_name(st.session_state.user)}")
    if user_sheet_link:
        st.sidebar.link_button("📊 Open My Google Sheet", user_sheet_link, use_container_width=True)
    st.session_state.compact_mode = st.sidebar.toggle("📱 Compact Mobile View", value=st.session_state.compact_mode)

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

    if page == "🏠 Dashboard":
        if not user_flags["sheet_enabled"]:
            st.markdown('<div class="alert-banner">🚫 Sheet access is turned off by Admin for this account.</div>', unsafe_allow_html=True)
        elif bal < st.session_state.low_limit:
            st.markdown(f'<div class="alert-banner">⚠️ Low Balance Alert: {st.session_state.custom_alert_text} (₹{bal:,.2f})!</div>', unsafe_allow_html=True)
        if st.session_state.get("compact_mode", True):
            st.markdown(f'<div class="balance-banner" style="padding:16px;"><div style="font-size:13px; color:#E0B0FF; letter-spacing:1px;">AVAILABLE BALANCE</div><div style="font-size:34px; color:#FFD700; font-family:monospace; margin:4px 0;">₹{bal:,.2f}</div><div style="display:flex; justify-content:space-around; border-top:1px solid rgba(255,255,255,0.15); padding-top:8px; margin-top:6px; font-size:14px;"><span style="color:#00FF00;">➕ Credit: ₹{t_in:,.2f}</span><span style="color:#FF3131;">➖ Debit: ₹{t_out:,.2f}</span></div></div>', unsafe_allow_html=True)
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
            cat_icons = {"Food": "🍔", "Shop": "🛒", "Fish": "🐟", "Travel": "⛽", "Rent": "🏠", "Others": "📦"}
            col_count = 2 if st.session_state.get("compact_mode", True) else 3
            cols = st.columns(col_count)
            for idx, (c_name, c_amt) in enumerate(cats.items()):
                if c_amt > 0:
                    icon = cat_icons.get(c_name, "💳")
                    with cols[idx % col_count]:
                        st.markdown(f'<div class="category-box"><div style="font-size:20px; margin-bottom:2px;">{icon}</div><span style="color:#94A3B8; font-size:12px;">{c_name}</span><br><span style="font-size:19px; font-weight:700; color:#FFF;">₹{c_amt:,.2f}</span></div>', unsafe_allow_html=True)

    elif page == "💰 Add Entry":
        st.title("Smart Entry 🎙️ / 📸")
        if "preset_desc" not in st.session_state:
            st.session_state.preset_desc = ""
        if "preset_amt" not in st.session_state:
            st.session_state.preset_amt = ""
        if "preset_cat" not in st.session_state:
            st.session_state.preset_cat = "Others"
        if "preset_type" not in st.session_state:
            st.session_state.preset_type = "Debit"
        st.subheader("🎙️ Voice Entry")
        v_raw = speech_to_text(language='ml-IN', key='voice_v9')
        if v_raw:
            raw = v_raw.lower().replace('.', '').replace(',', '')
            nums = re.findall(r'\d+', raw)
            v_amt = nums[0] if nums else ""
            raw_desc = re.sub(r'\d+', '', raw).strip()
            v_desc = translate_to_english_label(raw_desc, "Expense")
            v_cat = categorize_item_label(raw_desc)
            v_type = "Credit" if any(x in raw for x in ["credit", "received", "salary", "കിട്ടി", "വന്നു", "തന്നു"]) else "Debit"
            st.session_state.preset_desc = v_desc
            st.session_state.preset_amt = str(v_amt)
            st.session_state.preset_cat = v_cat
            st.session_state.preset_type = v_type
        st.markdown("---")
        st.subheader("📸 Scan Receipt / Bill (AI)")
        uploaded_receipt = st.file_uploader("Upload a receipt or bill image", type=["jpg", "jpeg", "png"])
        if uploaded_receipt is not None:
            st.image(uploaded_receipt, caption="Uploaded Receipt", width=250)
            if st.button("Scan & Extract All Items"):
                with st.spinner("Scanning all bill items..."):
                    scan_data = scan_receipt_with_ai(uploaded_receipt)
                    if "error" in scan_data:
                        st.error(f"Error: {scan_data['error']}")
                        st.session_state.scanned_receipt_items = []
                    else:
                        extracted = scan_data.get("items", [])
                        st.session_state.scanned_receipt_items = extracted
                        if extracted:
                            total_bill = sum(safe_parse_amount(x.get("amount", 0)) for x in extracted)
                            st.success(f"Found {len(extracted)} items! Total: ₹{total_bill:,.2f}")
                        st.rerun()
        if st.session_state.scanned_receipt_items:
            st.markdown("#### 📋 Extracted Bill Items")
            bill_items = st.session_state.scanned_receipt_items
            bill_total = sum(safe_parse_amount(x.get("amount", 0)) for x in bill_items)
            st.info(f"**Items Count:** {len(bill_items)} | **Bill Total:** ₹{bill_total:,.2f}")
            for idx, b_row in enumerate(bill_items):
                rc1, rc2, rc3, rc4 = st.columns([3, 2, 2, 1.5])
                rc1.write(f"**{b_row.get('item', 'Expense')}**")
                rc2.write(f"₹{safe_parse_amount(b_row.get('amount', 0)):,.2f}")
                rc3.write(f"{b_row.get('category', 'Others')}")
                if rc4.button("Use", key=f"use_bill_item_{idx}"):
                    st.session_state.preset_desc = str(b_row.get("item", "Expense"))
                    st.session_state.preset_amt = str(b_row.get("amount", ""))
                    st.session_state.preset_cat = str(b_row.get("category", "Others"))
                    st.session_state.preset_type = "Debit"
                    st.rerun()
            b_col1, b_col2 = st.columns(2)
            if b_col1.button("💾 Save All Bill Items to Sheet", key="save_all_bill_items"):
                with st.spinner("Saving all bill items..."):
                    ok_bulk, msg_bulk = add_bulk_entries(bill_items)
                    if ok_bulk:
                        st.session_state.scanned_receipt_items = []
                        st.success(msg_bulk)
                        st.rerun()
                    else:
                        st.error(msg_bulk)
            if b_col2.button("🗑️ Clear Scanned Bill", key="clear_scanned_bill"):
                st.session_state.scanned_receipt_items = []
                st.rerun()
        st.markdown("---")
        st.caption("⚡ Quick Presets:")
        presets = [
            {"label": "☕ Tea", "desc": "Tea", "amt": "5", "cat": "Food", "type": "Debit"},
            {"label": "🍛 Food", "desc": "Food", "amt": "25", "cat": "Food", "type": "Debit"},
            {"label": "⛽ Petrol", "desc": "Petrol", "amt": "50", "cat": "Travel", "type": "Debit"},
            {"label": "🛒 Shop", "desc": "Shop", "amt": "20", "cat": "Shop", "type": "Debit"},
        ]
        p_cols = st.columns(len(presets) + 1)
        for idx, pr in enumerate(presets):
            if p_cols[idx].button(pr["label"], key=f"preset_btn_{idx}"):
                st.session_state.preset_desc = pr["desc"]
                st.session_state.preset_amt = pr["amt"]
                st.session_state.preset_cat = pr["cat"]
                st.session_state.preset_type = pr["type"]
                st.rerun()
        if p_cols[-1].button("🔄 Clear", key="preset_clear_btn"):
            st.session_state.preset_desc = ""
            st.session_state.preset_amt = ""
            st.session_state.preset_cat = "Others"
            st.session_state.preset_type = "Debit"
            st.rerun()
        st.markdown("---")
        cat_options = ["Food", "Shop", "Fish", "Travel", "Rent", "Others"]
        curr_cat = st.session_state.preset_cat if st.session_state.preset_cat in cat_options else "Others"
        curr_type_idx = 0 if st.session_state.preset_type == "Debit" else 1
        with st.form("entry_form", clear_on_submit=True):
            it = st.text_input("Description", value=st.session_state.preset_desc)
            am_str = st.text_input("Amount", value=str(st.session_state.preset_amt))
            cat = st.selectbox("Category", cat_options, index=cat_options.index(curr_cat))
            ty = st.radio("Type", ["Debit", "Credit"], horizontal=True, index=curr_type_idx)
            submitted = st.form_submit_button("SAVE & NOTIFY")
            if submitted:
                if not user_flags["sheet_enabled"]:
                    st.error("❌ Sheet access is turned off by Admin.")
                else:
                    am = safe_parse_amount(am_str)
                    if am <= 0:
                        st.error("⚠️ തുക 0-നേക്കാൾ കൂടുതലായിരിക്കണം.")
                    elif not st.session_state.is_submitting_entry:
                        st.session_state.is_submitting_entry = True
                        try:
                            ok_s, msg_s = add_new_entry(it, am, cat, ty, format_english_datetime())
                            if ok_s:
                                st.session_state.preset_desc = ""
                                st.session_state.preset_amt = ""
                                st.session_state.preset_cat = "Others"
                                st.session_state.preset_type = "Debit"
                                st.success("Saved to your Google Sheet! ✅")
                                st.rerun()
                            else:
                                st.error(msg_s)
                        finally:
                            st.session_state.is_submitting_entry = False

    elif page == "🤖 AI Chat":
        st.title("🤖 AI Agent & Assistant")
        if st.session_state.ai_action_notice:
            st.success(st.session_state.ai_action_notice)
        if st.session_state.last_heard_text:
            st.caption(f"🎙️ Heard: {st.session_state.last_heard_text}")
        for h_msg in st.session_state.ai_chat_history[-8:]:
            with st.chat_message(h_msg["role"]):
                st.markdown(h_msg["content"])
        if st.session_state.pending_entry:
            p_item = st.session_state.pending_entry["item"]
            p_amt = safe_parse_amount(st.session_state.pending_entry["amount"])
            p_date = st.session_state.pending_entry["date"]
            st.info(f"**Confirm Entry:** {p_item} - ₹{p_amt:,.2f} ({p_date}). Save this entry to sheet?")
            col1, col2 = st.columns(2)
            if col1.button("Yes", key="save_entry_btn"):
                entry_data = st.session_state.pending_entry
                st.session_state.pending_entry = None
                st.session_state.last_processed_prompt = None
                st.session_state.last_voice_text = ""
                ok, status_msg = add_new_entry(item=entry_data['item'], amount=safe_parse_amount(entry_data['amount']), category=entry_data['category'], type=entry_data['type'], entry_date=entry_data['date'])
                st.session_state.ai_action_notice = status_msg if ok else f"Not saved: {status_msg}"
                st.session_state.ai_chat_history.append({"role": "assistant", "content": st.session_state.ai_action_notice})
                st.rerun()
            if col2.button("No", key="cancel_entry_btn"):
                cancelled_item = st.session_state.pending_entry["item"]
                cancelled_amt = safe_parse_amount(st.session_state.pending_entry["amount"])
                st.session_state.pending_entry = None
                st.session_state.last_processed_prompt = None
                st.session_state.last_voice_text = ""
                st.session_state.ai_action_notice = f"Not saved to sheet: {cancelled_item} - ₹{cancelled_amt:,.2f} (Cancelled)."
                st.session_state.ai_chat_history.append({"role": "assistant", "content": st.session_state.ai_action_notice})
                st.rerun()
        quick_ai_prompt = None
        q_c1, q_c2, q_c3 = st.columns(3)
        if q_c1.button("📊 Category Summary", key="ai_q_cat"):
            quick_ai_prompt = "Show my category-wise debit summary and highest spending category."
        elif q_c2.button("📅 Last 7 Days", key="ai_q_7d"):
            quick_ai_prompt = "Show total debit and credit for the last 7 days with category breakdown."
        elif q_c3.button("🗓️ This Month", key="ai_q_month"):
            quick_ai_prompt = "Show this month's total credit, debit, net savings, and category-wise expenses."
        v_col, _ = st.columns([1.4, 2.6])
        with v_col:
            v_raw = speech_to_text(language='ml-IN', start_prompt="🎙️ Speak (ML / EN)", stop_prompt="⏹️ Stop", just_once=True, key=f'ai_voice_input_{st.session_state.ai_chat_key_id}')
        prompt = st.chat_input("Type or speak in Malayalam, English, Arabic, or Hindi...", key="ai_chat_box")
        final_prompt = None
        if v_raw and v_raw.strip() and v_raw.strip() != st.session_state.last_voice_text:
            st.session_state.last_voice_text = v_raw.strip()
            st.session_state.last_heard_text = v_raw.strip()
            st.session_state.ai_chat_key_id += 1
            final_prompt = v_raw.strip()
        elif prompt and prompt.strip():
            st.session_state.last_heard_text = prompt.strip()
            final_prompt = prompt.strip()
        elif quick_ai_prompt:
            st.session_state.last_heard_text = quick_ai_prompt
            final_prompt = quick_ai_prompt
        if final_prompt:
            clean_cmd = final_prompt.lower().strip()
            if clean_cmd in ["yes", "y", "yep", "ya", "ok", "okay", "അതെ", "ശരി", "نعم", "हां"] and st.session_state.pending_entry:
                entry_data = st.session_state.pending_entry
                st.session_state.pending_entry = None
                st.session_state.last_processed_prompt = None
                st.session_state.last_voice_text = ""
                ok, status_msg = add_new_entry(item=entry_data['item'], amount=safe_parse_amount(entry_data['amount']), category=entry_data['category'], type=entry_data['type'], entry_date=entry_data['date'])
                st.session_state.ai_action_notice = status_msg if ok else f"Not saved: {status_msg}"
                st.session_state.ai_chat_history.append({"role": "user", "content": final_prompt})
                st.session_state.ai_chat_history.append({"role": "assistant", "content": st.session_state.ai_action_notice})
                st.rerun()
            elif clean_cmd in ["no", "n", "nope", "cancel", "അല്ല", "വേണ്ട", "لا", "नहीं"] and st.session_state.pending_entry:
                cancelled_item = st.session_state.pending_entry["item"]
                cancelled_amt = safe_parse_amount(st.session_state.pending_entry["amount"])
                st.session_state.pending_entry = None
                st.session_state.last_processed_prompt = None
                st.session_state.last_voice_text = ""
                st.session_state.ai_action_notice = f"Not saved to sheet: {cancelled_item} - ₹{cancelled_amt:,.2f} (Cancelled)."
                st.session_state.ai_chat_history.append({"role": "user", "content": final_prompt})
                st.session_state.ai_chat_history.append({"role": "assistant", "content": st.session_state.ai_action_notice})
                st.rerun()
            else:
                st.session_state.ai_action_notice = None
                with st.chat_message("user"):
                    st.markdown(final_prompt)
                st.session_state.ai_chat_history.append({"role": "user", "content": final_prompt})
                safe_ok, safe_err = check_prompt_safety(final_prompt)
                if not safe_ok:
                    with st.chat_message("assistant"):
                        st.markdown(safe_err)
                    st.session_state.ai_chat_history.append({"role": "assistant", "content": safe_err})
                elif not user_flags["ai_enabled"]:
                    off_msg = "🚫 AI access is off."
                    with st.chat_message("assistant"):
                        st.markdown(off_msg)
                    st.session_state.ai_chat_history.append({"role": "assistant", "content": off_msg})
                elif not GROQ_API_KEY:
                    err_msg = "⚠️ AI service unavailable."
                    with st.chat_message("assistant"):
                        st.markdown(err_msg)
                    st.session_state.ai_chat_history.append({"role": "assistant", "content": err_msg})
                else:
                    with st.spinner("Processing..."):
                        try:
                            df_debts_ctx = load_debts_data(DIRECT_CSV_URL, current_user=st.session_state.user, sheet_enabled=user_flags["sheet_enabled"])
                            full_ctx = build_full_financial_context(df, df_debts_ctx)
                            client = Groq(api_key=GROQ_API_KEY)
                            router_system = (
                                "You are PAICHI AI financial router & analyst. Analyze the user's input in Malayalam, English, Arabic, or Hindi. "
                                f"LIVE APP DATA & TRANSACTION LEDGER: {full_ctx} "
                                "CRITICAL RULES:\n"
                                "- If the user is ASKING a question, requesting a summary, asking for category totals, asking for date-range totals, or asking advice/math, ALWAYS choose action='answer'. Calculate exact sums from the TRANSACTION LEDGER for the requested date range and/or category!\n"
                                "- Only choose action='single_entry' when the user is clearly logging a NEW expense or income item with an amount.\n"
                                "Reply ONLY with a valid JSON object (no markdown, no extra text) in one of these formats:\n"
                                '1) New expense/income entry: {"action":"single_entry","item":"English Item","amount":5,"category":"Food","type":"Debit"}\n'
                                '2) Question / category summary / date-range summary / math: {"action":"answer","reply":"Clear accurate answer using exact numbers from LIVE APP DATA & TRANSACTION LEDGER"}'
                            )
                            recent_ctx = [{"role": m["role"], "content": m["content"]} for m in st.session_state.ai_chat_history[-5:-1]]
                            resp = client.chat.completions.create(model=TEXT_GROQ_MODEL, messages=[{"role": "system", "content": router_system}, *recent_ctx, {"role": "user", "content": final_prompt}], max_tokens=1500)
                            raw_out = (resp.choices[0].message.content or "").strip()
                            json_match = re.search(r"\{.*\}", raw_out, re.DOTALL)
                            parsed_obj = None
                            if json_match:
                                try:
                                    parsed_obj = json.loads(json_match.group(0))
                                except Exception:
                                    parsed_obj = None
                            if isinstance(parsed_obj, dict) and parsed_obj.get("action") == "single_entry":
                                eng_item = translate_to_english_label(str(parsed_obj.get("item", "Expense")), "Expense")
                                eng_cat = translate_to_english_label(str(parsed_obj.get("category", "Others")), "Others")
                                amt_val = safe_parse_amount(parsed_obj.get("amount", 0))
                                entry_type = "Credit" if str(parsed_obj.get("type", "Debit")).lower() == "credit" else "Debit"
                                if amt_val > 0:
                                    st.session_state.pending_entry = {"item": eng_item, "amount": amt_val, "category": eng_cat, "type": entry_type, "date": format_english_datetime()}
                                    st.rerun()
                                else:
                                    warn_txt = "⚠️ Amount must be greater than 0."
                                    with st.chat_message("assistant"):
                                        st.markdown(warn_txt)
                                    st.session_state.ai_chat_history.append({"role": "assistant", "content": warn_txt})
                            else:
                                reply_txt = ""
                                if isinstance(parsed_obj, dict) and parsed_obj.get("reply"):
                                    reply_txt = str(parsed_obj.get("reply", "")).strip()
                                else:
                                    m_rep = re.search(r'"reply"\s*:\s*"(.*)', raw_out, re.DOTALL)
                                    if m_rep:
                                        extracted = m_rep.group(1)
                                        extracted = re.sub(r'"\s*\}\s*$', "", extracted.strip())
                                        reply_txt = extracted.replace('\\n', '\n').replace('\\"', '"').strip()
                                    elif not raw_out.lstrip().startswith("{"):
                                        reply_txt = raw_out
                                if not reply_txt:
                                    reply_txt = f"Available Balance: ₹{bal:,.2f} (Total Credit: ₹{t_in:,.2f}, Total Debit: ₹{t_out:,.2f})."
                                with st.chat_message("assistant"):
                                    st.markdown(reply_txt)
                                st.session_state.ai_chat_history.append({"role": "assistant", "content": reply_txt})
                        except Exception as e:
                            fallback_err = f"⚠️ AI service error: {e}"
                            st.warning(fallback_err)
                            st.session_state.ai_chat_history.append({"role": "assistant", "content": fallback_err})