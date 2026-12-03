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
    return pwd_hash# ============================================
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