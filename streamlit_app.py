import streamlit as st
import pandas as pd
import requests
from datetime import datetime, timezone, timedelta
import random
import hashlib
import plotly.express as px
from fpdf import FPDF
import json
import base64
import html
import os
import io
import re
import cv2
import tempfile
from PIL import Image
from groq import Groq
from streamlit_calendar import calendar

# --- STREAMLIT UI SETUP ---
st.set_page_config(page_title="PAICHI BUSINESS", layout="wide")

# --- CONFIG ---
WEB_APP_URL = (
    st.secrets.get("WEB_APP_URL")
    or st.secrets.get("FINANCE_FORM_API")
    or st.secrets.get("SHEET_WEB_APP_URL")
    or ""
).strip()

FINANCE_CSV_URL = (st.secrets.get("FINANCE_CSV_URL") or "").strip()
STOCK_CSV_URL = (st.secrets.get("STOCK_CSV_URL") or "").strip()

USER_PINS = {"admin": "1234", "shop1": "1111"}
GROQ_API_KEY = (st.secrets.get("GROQ_API_KEY") or "").strip()

AGENT_MODEL = (st.secrets.get("AGENT_MODEL") or "openai/gpt-oss-120b").strip()

VISION_MODELS = [
    (st.secrets.get("VISION_MODEL") or "").strip(),
    "qwen/qwen3.8-27b",
    "llama-3.2-11b-vision-preview",
    "llama-3.2-90b-vision-preview",
]
VISION_MODELS = [m for m in VISION_MODELS if m]

# --- 3D PURPLE MIX GLASS STYLING ---
st.markdown("""
    <style>
    .stApp {
        background: radial-gradient(circle at 15% 15%, #e9d5ff 0%, #f3e8ff 38%, #ddd6fe 75%, #c4b5fd 100%) !important;
        color: #1e1035 !important;
    }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, rgba(168, 85, 247, 0.35) 0%, rgba(109, 40, 217, 0.45) 100%) !important;
        backdrop-filter: blur(16px) !important;
        -webkit-backdrop-filter: blur(16px) !important;
        border-right: 1px solid rgba(255, 255, 255, 0.45) !important;
        box-shadow: 8px 0 28px rgba(76, 29, 149, 0.18) !important;
    }

    /* 3D Glossy Purple Buttons */
    div.stButton > button,
    div.stButton > button:focus {
        background: linear-gradient(180deg, #a855f7 0%, #6d28d9 100%) !important;
        color: #ffffff !important;
        border: 1px solid rgba(255, 255, 255, 0.45) !important;
        border-radius: 14px !important;
        padding: 10px 18px !important;
        font-weight: 800 !important;
        box-shadow: 0 6px 0 #4c1d95, 0 14px 24px rgba(109, 40, 217, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.5) !important;
        transform: translateY(0px);
        transition: all 0.14s ease !important;
    }
    div.stButton > button:hover {
        transform: translateY(-3px) scale(1.01) !important;
        box-shadow: 0 9px 0 #4c1d95, 0 18px 30px rgba(109, 40, 217, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.65) !important;
    }
    div.stButton > button:active {
        transform: translateY(4px) !important;
        box-shadow: 0 2px 0 #4c1d95, 0 6px 12px rgba(109, 40, 217, 0.25) !important;
    }

    /* 3D Violet-Purple Download Buttons */
    div.stDownloadButton > button,
    div.stDownloadButton > button:focus {
        background: linear-gradient(180deg, #c084fc 0%, #7e22ce 100%) !important;
        color: #ffffff !important;
        border: 1px solid rgba(255, 255, 255, 0.45) !important;
        border-radius: 14px !important;
        padding: 10px 18px !important;
        font-weight: 800 !important;
        box-shadow: 0 6px 0 #581c87, 0 14px 24px rgba(126, 34, 206, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.5) !important;
        transform: translateY(0px);
        transition: all 0.14s ease !important;
    }
    div.stDownloadButton > button:hover {
        transform: translateY(-3px) scale(1.01) !important;
        box-shadow: 0 9px 0 #581c87, 0 18px 30px rgba(126, 34, 206, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.65) !important;
    }
    div.stDownloadButton > button:active {
        transform: translateY(4px) !important;
        box-shadow: 0 2px 0 #581c87, 0 6px 12px rgba(126, 34, 206, 0.25) !important;
    }

    /* Purple Glass 3D Metric Cards */
    div[data-testid="stMetric"] {
        background: linear-gradient(155deg, rgba(255, 255, 255, 0.72) 0%, rgba(237, 233, 254, 0.65) 100%) !important;
        backdrop-filter: blur(14px) !important;
        -webkit-backdrop-filter: blur(14px) !important;
        padding: 18px 20px !important;
        border-radius: 20px !important;
        border: 1px solid rgba(255, 255, 255, 0.75) !important;
        border-bottom: 5px solid rgba(139, 92, 246, 0.45) !important;
        box-shadow: 0 14px 28px rgba(88, 28, 135, 0.14), inset 0 2px 2px rgba(255, 255, 255, 0.85) !important;
        transform: perspective(800px) rotateX(2deg);
        transition: transform 0.2s ease, box-shadow 0.2s ease !important;
    }
    div[data-testid="stMetric"]:hover {
        transform: perspective(800px) rotateX(0deg) translateY(-4px) !important;
        box-shadow: 0 20px 36px rgba(88, 28, 135, 0.22) !important;
    }

    /* Purple Glass 3D Hero Banner */
    .banner {
        background: linear-gradient(135deg, rgba(255, 255, 255, 0.78) 0%, rgba(221, 214, 254, 0.72) 55%, rgba(243, 232, 255, 0.78) 100%) !important;
        backdrop-filter: blur(18px) !important;
        -webkit-backdrop-filter: blur(18px) !important;
        padding: 30px 26px !important;
        border-radius: 24px !important;
        border-left: 12px solid #7c3aed !important;
        border-bottom: 7px solid rgba(109, 40, 217, 0.45) !important;
        border-top: 2px solid rgba(255, 255, 255, 0.9) !important;
        border-right: 1px solid rgba(255, 255, 255, 0.65) !important;
        text-align: center !important;
        margin-bottom: 24px !important;
        box-shadow: 0 20px 40px rgba(76, 29, 149, 0.18), inset 0 2px 6px rgba(255, 255, 255, 0.9) !important;
        transform: perspective(900px) rotateX(3deg);
        transition: transform 0.22s ease, box-shadow 0.22s ease !important;
    }
    .banner:hover {
        transform: perspective(900px) rotateX(0deg) translateY(-4px) !important;
        box-shadow: 0 26px 48px rgba(76, 29, 149, 0.24) !important;
    }

    /* Purple Glass Dataframes & Chat Messages */
    div[data-testid="stDataFrame"],
    div[data-testid="stChatMessage"] {
        background: linear-gradient(160deg, rgba(255, 255, 255, 0.76) 0%, rgba(245, 243, 255, 0.72) 100%) !important;
        backdrop-filter: blur(14px) !important;
        -webkit-backdrop-filter: blur(14px) !important;
        border-radius: 20px !important;
        padding: 12px !important;
        border: 1px solid rgba(255, 255, 255, 0.75) !important;
        border-bottom: 5px solid rgba(139, 92, 246, 0.35) !important;
        box-shadow: 0 14px 28px rgba(88, 28, 135, 0.12) !important;
    }

    h1, h2, h3, p, label, span { color: #1a0b2e !important; font-weight: bold !important; }
    .banner .b-label { color: #6d28d9 !important; font-size: 20px !important; letter-spacing: 0.5px; }
    .banner .b-value {
        color: #1e1035 !important;
        font-size: 44px !important;
        text-shadow: 0 3px 0 rgba(124, 58, 237, 0.18), 0 8px 16px rgba(76, 29, 149, 0.14);
    }
    </style>
""", unsafe_allow_html=True)

if "auth" not in st.session_state:
    st.session_state.auth, st.session_state.user = False, ""
if "messages" not in st.session_state:
    st.session_state.messages = []
if "scanned_bill_df" not in st.session_state:
    st.session_state.scanned_bill_df = None
if "pending_agent_actions" not in st.session_state:
    st.session_state.pending_agent_actions = []


def flash_success(msg):
    st.session_state["_flash"] = msg


def show_flash():
    msg = st.session_state.pop("_flash", None)
    if msg:
        st.success(msg)


def _has_valid_url(url: str) -> bool:
    return bool(url and "YOUR_" not in url and url.startswith("http"))


def _append_cache_buster(url: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}r={random.randint(1, 99999)}"


def _make_auth_token(role_name: str) -> str:
    secret_salt = (st.secrets.get("AUTH_SECRET") or GROQ_API_KEY or "paichi_default_salt").strip()
    pin_val = USER_PINS.get(role_name, "")
    raw = f"{role_name}:{pin_val}:{secret_salt}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


qp_user = str(st.query_params.get("u", "")).strip().lower()
qp_tok = str(st.query_params.get("tok", "")).strip()

if not st.session_state.auth and qp_user in USER_PINS and qp_tok == _make_auth_token(qp_user):
    st.session_state.auth = True
    st.session_state.user = qp_user


# --- GOOGLE APPS SCRIPT / SHEET HELPERS ---
def post_to_sheet(payload: dict) -> bool:
    if not _has_valid_url(WEB_APP_URL) or "/exec" not in WEB_APP_URL:
        st.error("❌ Secrets-ൽ ശരിയായ Apps Script Web App URL (.../exec) നൽകിയിട്ടില്ല.")
        return False
    try:
        r = requests.post(WEB_APP_URL, json=payload, timeout=20, allow_redirects=True)
        r.raise_for_status()
        res = r.json()
        if isinstance(res, dict) and res.get("ok"):
            return True
        st.error(f"❌ Sheet Error: {res.get('error', res) if isinstance(res, dict) else res}")
        return False
    except Exception as e:
        st.error(f"❌ Submission failed: {e}")
        return False


def _clean_finance_df(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["Date", "Shop", "Item", "Debit", "Credit"]
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    out = df.copy()
    out.columns = [str(c).strip() for c in out.columns]
    if "Shop Name" in out.columns and "Shop" not in out.columns:
        out.rename(columns={"Shop Name": "Shop"}, inplace=True)
    for c in cols:
        if c not in out.columns:
            out[c] = "" if c in ["Date", "Shop", "Item"] else 0.0
    out["Shop"] = out["Shop"].astype(str).str.strip().replace({"": "Shop 1", "nan": "Shop 1"})
    out["Debit"] = pd.to_numeric(out["Debit"], errors="coerce").fillna(0.0)
    out["Credit"] = pd.to_numeric(out["Credit"], errors="coerce").fillna(0.0)
    return out[cols]


def _clean_stock_df(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["Date", "Item", "Quantity", "Type"]
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    out = df.copy()
    out.columns = [str(c).strip() for c in out.columns]
    for c in cols:
        if c not in out.columns:
            out[c] = "" if c in ["Date", "Item", "Type"] else 0.0
    out["Quantity"] = pd.to_numeric(out["Quantity"], errors="coerce").fillna(0.0)
    return out[cols]


@st.cache_data(ttl=5)
def load_finance_data():
    cols = ["Date", "Shop", "Item", "Debit", "Credit"]
    err_msg = None

    if _has_valid_url(WEB_APP_URL) and "/exec" in WEB_APP_URL:
        try:
            r = requests.get(_append_cache_buster(WEB_APP_URL), params={"type": "finance"}, timeout=20, allow_redirects=True)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict) and data.get("ok"):
                return _clean_finance_df(pd.DataFrame(data.get("rows", []))), None
            err_msg = f"Apps Script error: {data.get('error', data) if isinstance(data, dict) else data}"
        except Exception as e:
            err_msg = f"Web App read error: {e}"
    else:
        err_msg = "WEB_APP_URL (.../exec) Secrets-ൽ സെറ്റ് ചെയ്തിട്ടില്ല."

    if _has_valid_url(FINANCE_CSV_URL) and "output=csv" in FINANCE_CSV_URL:
        try:
            df_csv = pd.read_csv(_append_cache_buster(FINANCE_CSV_URL))
            return _clean_finance_df(df_csv), None
        except Exception as e:
            err_msg = f"{err_msg} | CSV fallback error: {e}"

    return pd.DataFrame(columns=cols), err_msg


@st.cache_data(ttl=5)
def load_stock_data():
    cols = ["Date", "Item", "Quantity", "Type"]
    if _has_valid_url(WEB_APP_URL) and "/exec" in WEB_APP_URL:
        try:
            r = requests.get(_append_cache_buster(WEB_APP_URL), params={"type": "stock"}, timeout=20, allow_redirects=True)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict) and data.get("ok"):
                return _clean_stock_df(pd.DataFrame(data.get("rows", [])))
        except Exception:
            pass

    if _has_valid_url(STOCK_CSV_URL) and "output=csv" in STOCK_CSV_URL:
        try:
            return _clean_stock_df(pd.read_csv(_append_cache_buster(STOCK_CSV_URL)))
        except Exception:
            pass

    return pd.DataFrame(columns=cols)


def execute_add_finance(shop, item, amount, t_type):
    amt = float(amount)
    payload = {
        "action": "add_finance",
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "shop": shop,
        "item": item,
        "debit": amt if t_type == "Debit" else 0.0,
        "credit": 0.0 if t_type == "Debit" else amt,
    }
    if post_to_sheet(payload):
        load_finance_data.clear()
        return "Success"
    return "Failed"


def execute_add_stock(item_name, qty, stock_type):
    payload = {
        "action": "add_stock",
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "item": item_name,
        "quantity": float(qty),
        "type": stock_type,
    }
    if post_to_sheet(payload):
        load_stock_data.clear()
        return "Success"
    return "Failed"


def execute_add_feedback(shop, feedback, rating):
    payload = {
        "action": "add_feedback",
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "shop": shop,
        "feedback": feedback,
        "rating": int(rating),
    }
    return "Success" if post_to_sheet(payload) else "Failed"


# --- GROQ VISION HELPER WITH MODEL FALLBACK ---
def _call_groq_vision_with_fallback(client, content_list, max_tokens=900, temperature=0.1):
    if not VISION_MODELS:
        raise RuntimeError("No vision model configured.")
    last_err = None
    for model_name in VISION_MODELS:
        try:
            return client.chat.completions.create(
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": content_list}],
            )
        except Exception as e:
            last_err = e
            err_str = str(e).lower()
            if any(k in err_str for k in [
                "404", "400", "model_not_found", "does not exist",
                "decommissioned", "no longer supported", "invalid_request_error"
            ]):
                continue
            raise
    raise last_err


# --- MULTI-ITEM BILL SCANNER HELPER ---
def extract_bill_items_from_image(image_bytes: bytes, default_shop: str = "Shop 1", default_type: str = "Debit"):
    if not GROQ_API_KEY:
        return [], "Groq API Key ലഭ്യമല്ല!"
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img.thumbnail((1280, 1280))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        b64_img = base64.b64encode(buf.getvalue()).decode("utf-8")

        client = Groq(api_key=GROQ_API_KEY)
        prompt = (
            "Extract EVERY expense or sale line item from this bill/receipt/handwritten note image. "
            "Do NOT include grand total / subtotal / tax summary lines unless they are standalone items. "
            "Translate Malayalam or other language item names into clear English (keep concise). "
            "Return ONLY a valid JSON array (no markdown, no explanation) in this format:\n"
            '[{"item": "Sugar", "amount": 120, "type": "Debit"}]'
        )

        resp = _call_groq_vision_with_fallback(
            client,
            [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}},
            ],
            max_tokens=900,
            temperature=0.1,
        )

        raw_txt = (resp.choices[0].message.content or "").strip()
        match = re.search(r"\[.*\]", raw_txt, re.DOTALL)
        if not match:
            return [], "ബില്ലിൽ നിന്ന് ഐറ്റങ്ങൾ വേർതിരിക്കാൻ സാധിച്ചില്ല."

        arr = json.loads(match.group(0))
        cleaned = []
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        for row in arr:
            if not isinstance(row, dict):
                continue
            name = str(row.get("item", "")).strip()
            amt_raw = re.sub(r"[^0-9.]", "", str(row.get("amount", 0)))
            amt = float(amt_raw) if amt_raw else 0.0
            row_type = "Credit" if str(row.get("type", default_type)).strip().lower() == "credit" else "Debit"
            if default_type in ["Debit", "Credit"]:
                row_type = default_type
            if name and amt > 0:
                cleaned.append({
                    "Date": now_str,
                    "Shop": default_shop,
                    "Item": name,
                    "Amount": amt,
                    "Type": row_type,
                })
        return cleaned, None
    except Exception as e:
        return [], f"Bill Scan Error: {str(e)}"


# --- SAFE PDF OUTPUT HELPER ---
def _safe_pdf_bytes(pdf: FPDF) -> bytes:
    out = pdf.output()
    if isinstance(out, (bytes, bytearray)):
        return bytes(out)
    if isinstance(out, str):
        return out.encode("latin-1", errors="replace")
    return str(out).encode("utf-8", errors="replace")


# --- EXPORT & CALENDAR HELPERS ---
def _find_unicode_font():
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansMalayalam-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def generate_pdf(df, title, columns):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)
    font_path = _find_unicode_font()
    has_unicode = False
    if font_path:
        try:
            pdf.add_font("UFont", "", font_path)
            has_unicode = True
        except Exception:
            has_unicode = False

    pdf.set_font("UFont" if has_unicode else "Helvetica", size=14)
    pdf.cell(190, 10, txt=title, ln=True, align="C")
    pdf.ln(8)
    pdf.set_font("UFont" if has_unicode else "Helvetica", size=9)

    width_map = {"Date": 34, "Shop": 24, "Item": 72, "Debit": 30, "Credit": 30}
    col_widths = [width_map.get(col, 190 / len(columns)) for col in columns]

    for col, w in zip(columns, col_widths):
        pdf.cell(w, 10, txt=str(col), border=1, align="C")
    pdf.ln()
    pdf.set_font("UFont" if has_unicode else "Helvetica", size=8.5)

    def _safe(v):
        s = str(v)
        return s if has_unicode else s.encode("ascii", "ignore").decode("ascii")

    for _, row in df.iterrows():
        for col, w in zip(columns, col_widths):
            txt = _safe(row[col])
            if col == "Item" and len(txt) > 38:
                txt = txt[:35] + "..."
            pdf.cell(w, 9, txt=txt, border=1)
        pdf.ln()
    return _safe_pdf_bytes(pdf)


def generate_excel_bytes(df: pd.DataFrame, sheet_name: str = "Sheet1") -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name[:31])
    return buf.getvalue()


def generate_vision_pdf(report_text):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    font_path = _find_unicode_font()
    has_unicode = False
    if font_path:
        try:
            pdf.add_font("UFont", "", font_path)
            has_unicode = True
        except Exception:
            has_unicode = False

    pdf.set_font("UFont" if has_unicode else "Helvetica", size=14)
    pdf.cell(0, 10, txt="CCTV AI Vision Report", ln=True, align="C")
    pdf.ln(8)
    pdf.set_font("UFont" if has_unicode else "Helvetica", size=10)

    text_val = str(report_text or "")
    if not has_unicode:
        text_val = text_val.encode("ascii", "ignore").decode("ascii")

    try:
        pdf.multi_cell(0, 8, txt=text_val)
    except Exception:
        safe_fallback = text_val.encode("latin-1", "replace").decode("latin-1")
        pdf.set_font("Helvetica", size=10)
        pdf.multi_cell(0, 8, txt=safe_fallback)

    return _safe_pdf_bytes(pdf)


def build_ics_content(title: str, event_date, message: str = "") -> str:
    clean_title = re.sub(r"[\r\n]+", " ", (title or "Business Reminder").strip())
    clean_msg = (message or clean_title).replace("\\", "\\\\").replace("\r\n", "\\n").replace("\n", "\\n")
    parsed = pd.to_datetime(str(event_date).strip(), errors="coerce")
    base_date = parsed.date() if not pd.isna(parsed) else datetime.now().date()
    end_date = base_date + timedelta(days=1)
    uid = f"{base_date.strftime('%Y%m%d')}-{abs(hash(clean_title)) % 10**8}@paichibusiness.app"
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//PAICHI BUSINESS//Calendar//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"DTSTAMP:{dtstamp}\r\n"
        f"DTSTART;VALUE=DATE:{base_date.strftime('%Y%m%d')}\r\n"
        f"DTEND;VALUE=DATE:{end_date.strftime('%Y%m%d')}\r\n"
        f"SUMMARY:{clean_title}\r\n"
        f"DESCRIPTION:{clean_msg}\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )


# --- AI AGENT TOOLS & VISION ---
tools = [
    {
        "type": "function",
        "function": {
            "name": "add_finance",
            "description": "ഒരു പുതിയ സാമ്പത്തിക ഇടപാട് (Debit/Credit) ചേർക്കുക.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shop": {"type": "string", "enum": ["Shop 1", "Shop 2"]},
                    "item": {"type": "string"},
                    "amount": {"type": "number"},
                    "type": {"type": "string", "enum": ["Debit", "Credit"]},
                },
                "required": ["shop", "item", "amount", "type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_stock",
            "description": "സ്റ്റോക്കിൽ പുതിയ സാധനങ്ങൾ ചേർക്കുകയോ കുറയ്ക്കുകയോ ചെയ്യുക.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_name": {"type": "string"},
                    "qty": {"type": "number"},
                    "stock_type": {"type": "string", "enum": ["Stock In", "Stock Out"]},
                },
                "required": ["item_name", "qty", "stock_type"],
            },
        },
    },
]


def extract_frames_from_video(video_bytes, num_frames=3):
    try:
        tfile = tempfile.NamedTemporaryFile(delete=False, suffix=".mp4")
        tfile.write(video_bytes)
        tfile.close()

        cap = cv2.VideoCapture(tfile.name)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        frames = []

        if total_frames > 0:
            step = max(1, total_frames // num_frames)
            for i in range(0, total_frames, step):
                cap.set(cv2.CAP_PROP_POS_FRAMES, i)
                ret, frame = cap.read()
                if ret:
                    _, buffer = cv2.imencode(".jpg", frame)
                    frames.append(buffer.tobytes())
                if len(frames) >= num_frames:
                    break
        cap.release()
        os.unlink(tfile.name)
        return frames
    except Exception:
        return []


def analyze_images_with_groq(images_bytes_list):
    if not GROQ_API_KEY:
        return False, "Groq API Key missing!"
    try:
        client = Groq(api_key=GROQ_API_KEY)
        prompt_text = (
            "Analyze these shop/kitchen CCTV frames as a smart business & hygiene compliance AI. "
            "Provide a clear, structured report covering these 4 points:\n"
            "1. FOOTFALL & STAFF COUNT: Count how many customers and staff members are visible and what they are doing.\n"
            "2. HYGIENE & UNIFORM CHECK: Check every visible staff member for:\n"
            "   - Wearing a face mask properly\n"
            "   - Wearing clean uniform / apron\n"
            "   - Wearing head cover / hairnet / gloves (if handling food/items)\n"
            "   Clearly flag any violation (e.g., 'ALERT: Staff without mask/uniform') or confirm 'All clear'.\n"
            "3. STOCK / ITEMS: Identify visible products, ingredients, or stock levels on shelves.\n"
            "4. OVERALL SUMMARY: Give a brief status summary in English and Malayalam."
        )
        content_list = [{"type": "text", "text": prompt_text}]
        for img_bytes in images_bytes_list:
            b64_img = base64.b64encode(img_bytes).decode("utf-8")
            content_list.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
            })

        completion = _call_groq_vision_with_fallback(client, content_list, max_tokens=900, temperature=0.1)
        return True, completion.choices[0].message.content
    except Exception as e:
        return False, f"Vision Analysis Error: {str(e)}"


def get_ai_business_advice(report_text):
    if not GROQ_API_KEY:
        return "API Key missing."
    try:
        client = Groq(api_key=GROQ_API_KEY)
        prompt = (
            "Based on this CCTV report (including footfall, stock, and staff mask/uniform compliance), "
            "give 3 short, actionable business & hygiene tips in Malayalam. "
            "Do NOT use ** bold markers or cut sentences short.\n"
            f"{report_text}"
        )
        resp = client.chat.completions.create(
            model=AGENT_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=650,
        )
        txt = (resp.choices[0].message.content or "").strip()
        return txt.replace("**", "")
    except Exception as e:
        return f"Advice Error: {str(e)}"


def _parse_employee(item_str):
    try:
        if ":" not in item_str:
            return "Unknown"
        part = item_str.split(":", 1)[1]
        return part.split("(")[0].strip() or "Unknown"
    except Exception:
        return "Unknown"


# --- 🔒 LOGIN ---
if not st.session_state.auth:
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.subheader("🔐 PAICHI BUSINESS LOGIN")
        u = st.selectbox("👤 Select Role", ["admin", "shop1"]).lower()
        pin = st.text_input("🔑 Enter PIN", type="password", max_chars=4)
        if st.button("LOGIN"):
            if USER_PINS.get(u) == pin:
                st.session_state.auth, st.session_state.user = True, u
                st.query_params["u"] = u
                st.query_params["tok"] = _make_auth_token(u)
                st.rerun()
            else:
                st.error("❌ Incorrect PIN!")

else:
    st.sidebar.title(f"👋 Welcome, {st.session_state.user.capitalize()}")
    if st.sidebar.button("🔄 Refresh Sheet Data"):
        load_finance_data.clear()
        load_stock_data.clear()
        st.rerun()

    menu = [
        "📊 Dashboard",
        "💰 Add Finance",
        "📸 Bill Scanner",
        "📦 Stock Management",
        "👨‍💼 Staff Salary",
        "⭐ Feedback",
        "📅 Calendar",
        "🤖 AI Agent",
        "🎥 CCTV AI Vision",
        "📄 Smart Parser",
    ]
    page = st.sidebar.radio("Menu", menu)

    if st.sidebar.button("Logout"):
        st.session_state.auth = False
        st.session_state.user = ""
        st.session_state.messages = []
        st.session_state.pending_agent_actions = []
        st.query_params.clear()
        st.rerun()

    df_fin, fin_err = load_finance_data()
    df_stk = load_stock_data()
    t_in = float(df_fin["Credit"].sum()) if not df_fin.empty else 0.0
    t_out = float(df_fin["Debit"].sum()) if not df_fin.empty else 0.0
    bal = t_in - t_out

    # --- 1. DASHBOARD ---
    if page == "📊 Dashboard":
        if fin_err:
            st.warning(f"⚠️ {fin_err}")

        st.markdown(
            f'<div class="banner"><span class="b-label">Total Business Balance</span><br><span class="b-value">₹{bal:,.2f}</span></div>',
            unsafe_allow_html=True,
        )
        m1, m2, m3 = st.columns(3)
        m1.metric("💰 Balance", f"₹{bal:,.2f}")
        m2.metric("➕ Total Credit (Sales)", f"₹{t_in:,.2f}")
        m3.metric("➖ Total Debit (Expense)", f"₹{t_out:,.2f}")

        st.subheader("📈 Shop-wise Performance")
        if not df_fin.empty:
            shop_data = df_fin.groupby("Shop")[["Credit", "Debit"]].sum().reset_index()
            fig = px.bar(
                shop_data,
                x="Shop",
                y=["Credit", "Debit"],
                barmode="group",
                color_discrete_sequence=["#28a745", "#dc3545"],
            )
            fig.update_layout(
                paper_bgcolor="rgba(255,255,255,0.82)",
                plot_bgcolor="rgba(245,243,255,0.75)",
            )
            st.plotly_chart(fig, use_container_width=True)

            st.markdown("---")
            st.subheader("⚡ Quick Separate Shop Downloads (Shop 1 & Shop 2)")
            q1, q2 = st.columns(2)
            for idx, s_label in enumerate(["Shop 1", "Shop 2"]):
                s_sub = df_fin[df_fin["Shop"].astype(str).str.strip().str.lower() == s_label.lower()].copy()
                safe_s = re.sub(r"[^A-Za-z0-9_-]+", "_", s_label).strip("_")
                target_col = q1 if idx == 0 else q2
                with target_col:
                    st.markdown(f"**🏪 {s_label}** (Entries: {len(s_sub)})")
                    b_col1, b_col2 = st.columns(2)
                    with b_col1:
                        st.download_button(
                            label=f"📄 {s_label} CSV",
                            data=s_sub.to_csv(index=False).encode("utf-8-sig"),
                            file_name=f"{safe_s}_Sheet_{datetime.now().strftime('%Y%m%d')}.csv",
                            mime="text/csv",
                            key=f"quick_csv_{safe_s}",
                            use_container_width=True,
                        )
                    with b_col2:
                        st.download_button(
                            label=f"📑 {s_label} PDF",
                            data=generate_pdf(
                                s_sub,
                                f"Shop Finance Report: {s_label}",
                                ["Date", "Shop", "Item", "Debit", "Credit"],
                            ),
                            file_name=f"{safe_s}_Report_{datetime.now().strftime('%Y%m%d')}.pdf",
                            mime="application/pdf",
                            key=f"quick_pdf_{safe_s}",
                            use_container_width=True,
                        )

            st.markdown("---")
            st.subheader("📥 Download Shop-wise Sheet (CSV / Excel / PDF)")
            available_shops = ["All Shops"] + sorted(df_fin["Shop"].dropna().unique().tolist())
            selected_shop = st.selectbox("🏪 Select Shop to View & Download", available_shops, key="dash_shop_filter")

            filtered_fin = df_fin.copy() if selected_shop == "All Shops" else df_fin[df_fin["Shop"] == selected_shop].copy()

            s_crd = float(filtered_fin["Credit"].sum())
            s_deb = float(filtered_fin["Debit"].sum())
            s_bal = s_crd - s_deb

            sc1, sc2, sc3 = st.columns(3)
            sc1.metric(f"🏪 {selected_shop} Balance", f"₹{s_bal:,.2f}")
            sc2.metric("➕ Credit", f"₹{s_crd:,.2f}")
            sc3.metric("➖ Debit", f"₹{s_deb:,.2f}")

            st.dataframe(filtered_fin.iloc[::-1], use_container_width=True)

            safe_shop_name = re.sub(r"[^A-Za-z0-9_-]+", "_", selected_shop).strip("_") or "Shop"
            dl1, dl2, dl3 = st.columns(3)

            with dl1:
                csv_bytes = filtered_fin.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label=f"📄 Download {selected_shop} CSV",
                    data=csv_bytes,
                    file_name=f"{safe_shop_name}_Sheet_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    use_container_width=True,
                )

            with dl2:
                try:
                    xlsx_bytes = generate_excel_bytes(filtered_fin, sheet_name=selected_shop)
                    st.download_button(
                        label=f"📊 Download {selected_shop} Excel",
                        data=xlsx_bytes,
                        file_name=f"{safe_shop_name}_Sheet_{datetime.now().strftime('%Y%m%d')}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True,
                    )
                except Exception:
                    st.info("Excel ഡൗൺലോഡിനായി requirements.txt-ൽ openpyxl ചേർക്കുക.")

            with dl3:
                pdf_bytes = generate_pdf(
                    filtered_fin,
                    f"Shop Finance Report: {selected_shop}",
                    ["Date", "Shop", "Item", "Debit", "Credit"],
                )
                st.download_button(
                    label=f"📑 Download {selected_shop} PDF",
                    data=pdf_bytes,
                    file_name=f"{safe_shop_name}_Report_{datetime.now().strftime('%Y%m%d')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
        else:
            st.info("ഷീറ്റിൽ ഇതുവരെ എൻട്രികളൊന്നുമില്ല. '💰 Add Finance' വഴി ആദ്യ എൻട്രി ചേർക്കുക.")

    # --- 2. ADD FINANCE ---
    elif page == "💰 Add Finance":
        st.title("💰 Finance Entry")
        show_flash()
        with st.form("finance_form", clear_on_submit=True):
            shop = st.selectbox("Select Shop", ["Shop 1", "Shop 2"])
            it = st.text_input("Description")
            am_str = st.text_input("Amount")
            ty = st.radio("Type", ["Debit (Expense)", "Credit (Sales)"], horizontal=True)
            if st.form_submit_button("SAVE ENTRY"):
                clean = am_str.strip().replace(",", "")
                if clean and it.strip():
                    try:
                        am = float(clean)
                        if am <= 0:
                            st.error("❗ തുക 0-നേക്കാൾ കൂടുതലായിരിക്കണം.")
                        elif execute_add_finance(shop, it.strip(), am, "Debit" if "Debit" in ty else "Credit") == "Success":
                            flash_success("Saved to Google Sheet! ✅")
                            st.rerun()
                    except ValueError:
                        st.error("❗ Invalid amount.")
                else:
                    st.error("❗ Description-ഉം Amount-ഉം നൽകുക.")

    # --- 3. MULTI-ITEM BILL SCANNER ---
    elif page == "📸 Bill Scanner":
        st.title("📸 Multi-Item Bill & Photo Scanner")
        st.caption("ഒരുപാട് എൻട്രികളുള്ള ബില്ലിന്റെയോ ലിസ്റ്റിന്റെയോ ഫോട്ടോ അപ്‌ലോഡ് ചെയ്ത് എല്ലാ ഐറ്റങ്ങളും ഒന്നിച്ച് സേവ് ചെയ്യാം.")
        show_flash()

        b_shop = st.selectbox("🏪 Select Shop", ["Shop 1", "Shop 2"], key="bill_scan_shop")
        b_type = st.radio("📌 Default Entry Type", ["Debit", "Credit"], horizontal=True, key="bill_scan_type")

        tab_upload, tab_cam = st.tabs(["📁 Upload Bill Photo", "📷 Take Photo"])
        bill_bytes = None

        with tab_upload:
            up_img = st.file_uploader("Upload bill / receipt photo", type=["jpg", "jpeg", "png", "webp"])
            if up_img:
                st.image(up_img, caption="Uploaded Bill", use_container_width=True)
                bill_bytes = up_img.getvalue()

        with tab_cam:
            cam_img = st.camera_input("Capture bill photo")
            if cam_img:
                st.image(cam_img, caption="Captured Bill", use_container_width=True)
                bill_bytes = cam_img.getvalue()

        if bill_bytes and st.button("🔍 Scan All Items from Photo"):
            with st.spinner("ബില്ലിലെ എല്ലാ ഐറ്റങ്ങളും വായിക്കുന്നു..."):
                extracted, err = extract_bill_items_from_image(bill_bytes, default_shop=b_shop, default_type=b_type)
                if err:
                    st.error(f"❌ {err}")
                elif not extracted:
                    st.warning("⚠️ ഐറ്റങ്ങളൊന്നും കണ്ടെത്താൻ കഴിഞ്ഞില്ല. വ്യക്തമായ ഫോട്ടോ അപ്‌ലോഡ് ചെയ്യുക.")
                else:
                    st.session_state.scanned_bill_df = pd.DataFrame(extracted)
                    st.success(f"✅ {len(extracted)} ഐറ്റങ്ങൾ കണ്ടെത്തി! ആവശ്യമെങ്കിൽ താഴെയുള്ള പട്ടികയിൽ തിരുത്താം.")

        if st.session_state.scanned_bill_df is not None and not st.session_state.scanned_bill_df.empty:
            st.markdown("### ✏️ Review & Edit Extracted Items")
            edited_df = st.data_editor(
                st.session_state.scanned_bill_df,
                num_rows="dynamic",
                use_container_width=True,
                key="bill_items_editor",
            )

            total_scan_amt = pd.to_numeric(edited_df["Amount"], errors="coerce").fillna(0.0).sum()
            st.info(f"📊 **Items:** {len(edited_df)} | **Total Amount:** ₹{total_scan_amt:,.2f}")

            c_save, c_clear = st.columns(2)
            if c_save.button("💾 Save All Items to Google Sheet"):
                saved_count = 0
                for _, r in edited_df.iterrows():
                    item_val = str(r.get("Item", "")).strip()
                    amt_val = float(pd.to_numeric(r.get("Amount", 0), errors="coerce") or 0.0)
                    shop_val = str(r.get("Shop", b_shop)).strip() or b_shop
                    type_val = "Credit" if str(r.get("Type", b_type)).strip().lower() == "credit" else "Debit"
                    if item_val and amt_val > 0:
                        if execute_add_finance(shop_val, item_val, amt_val, type_val) == "Success":
                            saved_count += 1
                if saved_count > 0:
                    st.session_state.scanned_bill_df = None
                    flash_success(f"✅ {saved_count} എൻട്രികൾ Google Sheet-ലേക്ക് സേവ് ചെയ്തു!")
                    st.rerun()
                else:
                    st.error("❌ എൻട്രികൾ സേവ് ചെയ്യാൻ സാധിച്ചില്ല.")

            if c_clear.button("🗑️ Clear List"):
                st.session_state.scanned_bill_df = None
                st.rerun()

    # --- 4. STOCK MANAGEMENT ---
    elif page == "📦 Stock Management":
        st.title("📦 Stock & Inventory")
        show_flash()
        tab1, tab2, tab3 = st.tabs(["📊 Current Stock", "➕ Add Entry", "📄 Item History & PDF"])
        with tab1:
            if not df_stk.empty:
                s = df_stk.copy()
                s["In"] = s.apply(lambda x: x["Quantity"] if x["Type"] == "Stock In" else 0, axis=1)
                s["Out"] = s.apply(lambda x: x["Quantity"] if x["Type"] == "Stock Out" else 0, axis=1)
                final_stk = s.groupby("Item")[["In", "Out"]].sum().reset_index()
                final_stk["Available Stock"] = final_stk["In"] - final_stk["Out"]
                st.dataframe(final_stk[["Item", "In", "Out", "Available Stock"]], use_container_width=True)
            else:
                st.info("സ്റ്റോക്ക് വിവരങ്ങളൊന്നുമില്ല.")
        with tab2:
            with st.form("stock_form", clear_on_submit=True):
                item_name = st.text_input("Item Name")
                qty = st.number_input("Quantity", min_value=1.0, step=1.0)
                stock_type = st.radio("Type", ["Stock In", "Stock Out"], horizontal=True)
                if st.form_submit_button("SAVE STOCK"):
                    if item_name.strip():
                        if execute_add_stock(item_name.strip(), qty, stock_type) == "Success":
                            flash_success("Stock Updated in Sheet! ✅")
                            st.rerun()
                    else:
                        st.error("❗ Item Name നൽകുക.")
        with tab3:
            if not df_stk.empty:
                selected_item = st.selectbox("Select Item", df_stk["Item"].unique())
                item_history = df_stk[df_stk["Item"] == selected_item]
                st.dataframe(item_history[["Date", "Type", "Quantity"]], use_container_width=True)
                pdf_b = generate_pdf(item_history, f"Stock History: {selected_item}", ["Date", "Type", "Quantity"])
                st.download_button(f"📥 Download {selected_item} PDF", pdf_b, f"{selected_item}_Stock.pdf", "application/pdf")

    # --- 5. STAFF SALARY ---
    elif page == "👨‍💼 Staff Salary":
        st.title("👨‍💼 Staff Salary Management")
        show_flash()
        with st.expander("പുതിയ ശമ്പളം നൽകുക (Add New Salary)", expanded=True):
            with st.form("salary_form", clear_on_submit=True):
                shop = st.selectbox("Select Shop", ["Shop 1", "Shop 2"])
                emp_name = st.text_input("Employee Name")
                sal_amt = st.number_input("Salary Amount", min_value=1.0, step=100.0)
                sal_month = st.text_input("Month", value=datetime.now().strftime("%B %Y"))
                if st.form_submit_button("PAY SALARY"):
                    if emp_name.strip():
                        if execute_add_finance(shop, f"Salary: {emp_name.strip()} ({sal_month})", sal_amt, "Debit") == "Success":
                            flash_success(f"✅ {emp_name.strip()}-ന്റെ ശമ്പളം നൽകി!")
                            st.rerun()
                    else:
                        st.error("❗ Employee Name നൽകുക.")
        st.divider()
        if not df_fin.empty:
            sal_df = df_fin[df_fin["Item"].astype(str).str.contains("Salary", case=False, na=False)].copy()
            if not sal_df.empty:
                sal_df["Employee"] = sal_df["Item"].apply(_parse_employee)
                selected_emp = st.selectbox("Select Staff Member", sal_df["Employee"].unique())
                emp_history = sal_df[sal_df["Employee"] == selected_emp]
                st.dataframe(emp_history[["Date", "Shop", "Item", "Debit"]], use_container_width=True)
                pdf_b = generate_pdf(emp_history, f"Salary Report: {selected_emp}", ["Date", "Shop", "Debit"])
                st.download_button(f"📥 Download {selected_emp}'s Salary PDF", pdf_b, f"{selected_emp}_Salary.pdf", "application/pdf")

    # --- 6. CUSTOMER FEEDBACK ---
    elif page == "⭐ Feedback":
        st.title("⭐ Customer Feedback")
        show_flash()
        with st.form("feedback_form", clear_on_submit=True):
            f_shop = st.selectbox("Select Shop", ["Shop 1", "Shop 2"])
            f_text = st.text_area("Customer Feedback")
            f_rating = st.slider("Rating", 1, 5, 5)
            if st.form_submit_button("SAVE FEEDBACK"):
                if f_text.strip():
                    if execute_add_feedback(f_shop, f_text.strip(), f_rating) == "Success":
                        flash_success("Feedback Saved to Sheet! ✅")
                        st.rerun()
                else:
                    st.error("❗ Feedback എഴുതുക.")

    # --- 7. CALENDAR ---
    elif page == "📅 Calendar":
        st.title("📅 Business P&L Calendar")

        with st.expander("📌 Add Calendar Event / Reminder (.ics)", expanded=False):
            ec1, ec2 = st.columns([2, 1])
            ev_title = ec1.text_input("Event Title", placeholder="e.g. Stock Audit / Supplier Payment")
            ev_date = ec2.date_input("Date", value=datetime.now().date())
            ev_msg = st.text_input("Reminder Note", placeholder="Details to mark on Google Calendar...")
            ics_data = build_ics_content(ev_title or "Business Reminder", ev_date, ev_msg)
            st.download_button(
                label="📥 Download .ics Event (Add to Google Calendar)",
                data=ics_data.encode("utf-8"),
                file_name=f"business_event_{ev_date.strftime('%Y%m%d')}.ics",
                mime="text/calendar",
                use_container_width=True,
            )

        if df_fin.empty:
            st.info("കലണ്ടറിൽ കാണിക്കാൻ ഫിനാൻസ് ഡാറ്റയൊന്നും ഇതുവരെ ഇല്ല.")
        else:
            df_cal = df_fin.copy()
            df_cal["ParsedDate"] = pd.to_datetime(df_cal["Date"], errors="coerce")
            df_cal = df_cal.dropna(subset=["ParsedDate"]).copy()

            if df_cal.empty:
                st.info("ശരിയായ തീയതികളുള്ള എൻട്രികളൊന്നും കണ്ടെത്താനായില്ല.")
            else:
                cal_shop = st.selectbox(
                    "🏪 Filter Calendar by Shop",
                    ["All Shops"] + sorted(df_cal["Shop"].dropna().unique().tolist()),
                    key="cal_shop_filter",
                )
                if cal_shop != "All Shops":
                    df_cal = df_cal[df_cal["Shop"] == cal_shop].copy()

                df_cal["DayKey"] = df_cal["ParsedDate"].dt.strftime("%Y-%m-%d")
                df_cal["MonthKey"] = df_cal["ParsedDate"].dt.strftime("%Y-%m")
                df_cal["MonthLabel"] = df_cal["ParsedDate"].dt.strftime("%B %Y")

                month_pairs = (
                    df_cal[["MonthKey", "MonthLabel"]]
                    .drop_duplicates()
                    .sort_values(by="MonthKey", ascending=False)
                )
                month_keys = month_pairs["MonthKey"].tolist()
                month_labels = month_pairs["MonthLabel"].tolist()

                sel_m_label = st.selectbox("🗓️ Select Month", options=month_labels, index=0)
                sel_m_key = month_keys[month_labels.index(sel_m_label)]

                m_df = df_cal[df_cal["MonthKey"] == sel_m_key]
                m_crd = float(m_df["Credit"].sum())
                m_deb = float(m_df["Debit"].sum())
                m_net = m_crd - m_deb

                c1, c2, c3 = st.columns(3)
                c1.metric("➕ Month Credit", f"₹{m_crd:,.2f}")
                c2.metric("➖ Month Debit", f"₹{m_deb:,.2f}")
                c3.metric("💰 Month Net", f"₹{m_net:,.2f}")

                daily_sum = df_cal.groupby("DayKey", as_index=False).agg({"Debit": "sum", "Credit": "sum"})
                events = []
                for _, r in daily_sum.iterrows():
                    if r["Credit"] > 0:
                        events.append({
                            "title": f"+₹{r['Credit']:,.0f}",
                            "start": r["DayKey"],
                            "backgroundColor": "#28a745",
                            "borderColor": "#28a745",
                            "textColor": "#ffffff",
                        })
                    if r["Debit"] > 0:
                        events.append({
                            "title": f"-₹{r['Debit']:,.0f}",
                            "start": r["DayKey"],
                            "backgroundColor": "#dc3545",
                            "borderColor": "#dc3545",
                            "textColor": "#ffffff",
                        })

                cal_options = {
                    "headerToolbar": {
                        "left": "prev,next today",
                        "center": "title",
                        "right": "dayGridMonth",
                    },
                    "initialView": "dayGridMonth",
                    "initialDate": f"{sel_m_key}-01",
                    "height": "auto",
                    "dayMaxEvents": True,
                }

                cal_res = calendar(events=events, options=cal_options, key=f"biz_cal_{cal_shop}_{sel_m_key}")

                selected_day = None
                if cal_res:
                    if cal_res.get("callback") == "eventClick":
                        selected_day = cal_res.get("eventClick", {}).get("event", {}).get("start", "").split("T")[0]
                    elif cal_res.get("callback") == "dateClick":
                        selected_day = cal_res.get("dateClick", {}).get("date", "").split("T")[0]

                if selected_day:
                    st.markdown("---")
                    st.subheader(f"📋 Transactions on {selected_day}")
                    day_rows = df_cal[df_cal["DayKey"] == selected_day][["Date", "Shop", "Item", "Debit", "Credit"]]
                    if not day_rows.empty:
                        st.dataframe(day_rows, use_container_width=True)
                    else:
                        st.info("ഈ തീയതിയിൽ എൻട്രികളൊന്നുമില്ല.")

    # --- 8. AI AGENT (WITH CONFIRMATION / PREVIEW) ---
    elif page == "🤖 AI Agent":
        st.title("🤖 PAICHI Business AI Agent")
        show_flash()
        if not GROQ_API_KEY:
            st.error("Groq API Key ലഭ്യമല്ല!")

        for message in st.session_state.messages:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

        if st.session_state.pending_agent_actions:
            st.markdown("---")
            st.warning("⚠️ **Confirm Before Saving to Google Sheet:** താഴെ പറയുന്ന എൻട്രികൾ ഷീറ്റിലേക്ക് സേവ് ചെയ്യണോ എന്ന് ഉറപ്പാക്കുക.")

            for idx, act in enumerate(list(st.session_state.pending_agent_actions)):
                with st.container(border=True):
                    if act["kind"] == "finance":
                        st.markdown(
                            f"**💰 Finance Entry:** `{act['shop']}` | **Item:** `{act['item']}` | "
                            f"**Amount:** `₹{act['amount']:,.2f}` | **Type:** `{act['type']}`"
                        )
                    elif act["kind"] == "stock":
                        st.markdown(
                            f"**📦 Stock Entry:** **Item:** `{act['item_name']}` | "
                            f"**Qty:** `{act['qty']}` | **Type:** `{act['stock_type']}`"
                        )

                    b_ok, b_no = st.columns(2)
                    if b_ok.button("✅ Confirm & Save", key=f"confirm_act_{idx}", use_container_width=True):
                        if act["kind"] == "finance":
                            res = execute_add_finance(act["shop"], act["item"], act["amount"], act["type"])
                            msg = (
                                f"✅ Confirmed & Saved: {act['shop']} - '{act['item']}' (₹{act['amount']:,.2f}, {act['type']})"
                                if res == "Success"
                                else "❌ Google Sheet-ലേക്ക് സേവ് ചെയ്യാൻ സാധിച്ചില്ല."
                            )
                        else:
                            res = execute_add_stock(act["item_name"], act["qty"], act["stock_type"])
                            msg = (
                                f"✅ Confirmed & Saved Stock: {act['item_name']} ({act['qty']} - {act['stock_type']})"
                                if res == "Success"
                                else "❌ സ്റ്റോക്ക് സേവ് ചെയ്യാൻ സാധിച്ചില്ല."
                            )

                        st.session_state.pending_agent_actions.pop(idx)
                        st.session_state.messages.append({"role": "assistant", "content": msg})
                        flash_success(msg)
                        st.rerun()

                    if b_no.button("❌ Cancel", key=f"cancel_act_{idx}", use_container_width=True):
                        st.session_state.pending_agent_actions.pop(idx)
                        cancel_msg = "🚫 എൻട്രി ക്യാൻസൽ ചെയ്തു (ഷീറ്റിലേക്ക് സേവ് ചെയ്തിട്ടില്ല)."
                        st.session_state.messages.append({"role": "assistant", "content": cancel_msg})
                        st.rerun()

        if prompt := st.chat_input("Ask me to add finance, stock, or check balance..."):
            st.session_state.messages.append({"role": "user", "content": prompt})
            with st.chat_message("user"):
                st.markdown(prompt)
            with st.spinner("AI ആലോചിക്കുന്നു..."):
                try:
                    client = Groq(api_key=GROQ_API_KEY)
                    today_str = datetime.now().strftime("%Y-%m-%d")
                    yesterday_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
                    recent_records = (
                        df_fin.tail(80).to_dict(orient="records")
                        if not df_fin.empty
                        else []
                    )

                    system_instruction = (
                        f"നീ PAICHI BUSINESS-ന്റെ ഒരു സ്മാർട്ട് ബിസിനസ്സ് മാനേജർ AI ആണ്. "
                        f"ഇന്നത്തെ തീയതി: {today_str}, ഇന്നലത്തെ തീയതി: {yesterday_str}. "
                        f"മൊത്തം ബാലൻസ്: ₹{bal:,.2f} (Total Credit: ₹{t_in:,.2f}, Total Debit: ₹{t_out:,.2f}). "
                        f"ഷീറ്റിലെ ഇടപാടുകൾ (Date, Shop, Item, Debit, Credit): {json.dumps(recent_records, ensure_ascii=False)}. "
                        "ഉപയോക്താവ് ഇന്നലത്തെ, ഇന്നത്തെ, അല്ലെങ്കിൽ ഏതെങ്കിലും തീയതിയിലെയും ഷോപ്പിലെയും ബാലൻസോ കണക്കുകളോ ചോദിച്ചാൽ "
                        "മുകളിലെ ഷീറ്റ് ഡാറ്റയിലെ Date, Shop, Credit, Debit എന്നിവ നോക്കി കൃത്യമായി കണക്കാക്കി മലയാളത്തിൽ ഉത്തരം നൽകുക. "
                        "പുതിയ എൻട്രി ചേർക്കാൻ add_finance, add_stock ടൂളുകൾ ഉപയോഗിക്കുക."
                    )
                    messages_for_api = [{"role": "system", "content": system_instruction}] + [
                        {"role": m["role"], "content": m["content"]} for m in st.session_state.messages[-5:]
                    ]

                    response = client.chat.completions.create(
                        model=AGENT_MODEL,
                        messages=messages_for_api,
                        tools=tools,
                        tool_choice="auto",
                    )
                    response_message = response.choices[0].message
                    queued_any = False

                    if response_message.tool_calls:
                        preview_lines = []
                        for tool_call in response_message.tool_calls:
                            try:
                                args = json.loads(tool_call.function.arguments)
                            except Exception:
                                continue

                            if tool_call.function.name == "add_finance":
                                amt = float(args.get("amount", 0) or 0)
                                shop_val = str(args.get("shop", "Shop 1")).strip()
                                if shop_val not in ["Shop 1", "Shop 2"]:
                                    shop_val = "Shop 1"
                                type_val = "Credit" if str(args.get("type", "Debit")).strip().lower() == "credit" else "Debit"
                                item_val = str(args.get("item", "")).strip()

                                if item_val and amt > 0:
                                    st.session_state.pending_agent_actions.append({
                                        "kind": "finance",
                                        "shop": shop_val,
                                        "item": item_val,
                                        "amount": amt,
                                        "type": type_val,
                                    })
                                    queued_any = True
                                    preview_lines.append(
                                        f"📝 **Preview:** `{shop_val}`-ൽ **'{item_val}'** — `₹{amt:,.2f}` (`{type_val}`). "
                                        "താഴെ **Confirm & Save** അമർത്തി ഉറപ്പാക്കുക."
                                    )

                            elif tool_call.function.name == "add_stock":
                                qty_val = float(args.get("qty", 0) or 0)
                                item_name_val = str(args.get("item_name", "")).strip()
                                stk_type_val = "Stock Out" if str(args.get("stock_type", "Stock In")).strip().lower() == "stock out" else "Stock In"

                                if item_name_val and qty_val > 0:
                                    st.session_state.pending_agent_actions.append({
                                        "kind": "stock",
                                        "item_name": item_name_val,
                                        "qty": qty_val,
                                        "stock_type": stk_type_val,
                                    })
                                    queued_any = True
                                    preview_lines.append(
                                        f"📝 **Preview Stock:** **'{item_name_val}'** — `{qty_val}` (`{stk_type_val}`). "
                                        "താഴെ **Confirm & Save** അമർത്തി ഉറപ്പാക്കുക."
                                    )

                        ai_reply = "\n\n".join(preview_lines) if preview_lines else (response_message.content or "എൻട്രി വിവരങ്ങൾ പൂർണ്ണമല്ല.")
                    else:
                        ai_reply = response_message.content or ""

                    st.session_state.messages.append({"role": "assistant", "content": ai_reply})
                    with st.chat_message("assistant"):
                        st.markdown(ai_reply)
                    if queued_any:
                        st.rerun()
                except Exception as e:
                    st.error(f"AI Error: {str(e)}")

    # --- 9. CCTV AI VISION ---
    elif page == "🎥 CCTV AI Vision":
        st.title("🎥 CCTV AI Vision, Hygiene & Footfall Monitor")
        st.write("കടയിലെ/അടുക്കളയിലെ ഫോട്ടോയോ വീഡിയോയോ അപ്‌ലോഡ് ചെയ്ത് ഫൂട്ട്ഫാളും, സ്റ്റാഫ് മാസ്ക്/യൂണിഫോമും, സ്റ്റോക്കും പരിശോധിക്കാം.")

        if not GROQ_API_KEY:
            st.error("Groq API Key ലഭ്യമല്ല!")

        tab_img, tab_vid, tab_cam = st.tabs(["📸 Upload Photo", "🎬 Upload Video", "📷 Live Camera"])
        images_to_analyze = []

        with tab_img:
            img_file = st.file_uploader("Upload Shop / Kitchen Photo", type=["jpg", "jpeg", "png"])
            if img_file:
                st.image(img_file, caption="Uploaded Snapshot", use_container_width=True)
                images_to_analyze = [img_file.getvalue()]

        with tab_vid:
            vid_file = st.file_uploader("Upload Shop / Kitchen Video", type=["mp4", "avi", "mov"])
            if vid_file:
                st.video(vid_file)
                with st.spinner("വീഡിയോയിൽ നിന്ന് ഫ്രെയിമുകൾ എടുക്കുന്നു..."):
                    images_to_analyze = extract_frames_from_video(vid_file.getvalue(), num_frames=3)
                    if not images_to_analyze:
                        st.error("❌ വീഡിയോയിൽ നിന്ന് ഫ്രെയിമുകൾ എടുക്കാൻ സാധിച്ചില്ല.")
                    else:
                        st.success(f"✅ വീഡിയോയിൽ നിന്ന് {len(images_to_analyze)} ഫ്രെയിമുകൾ എടുത്തു.")

        with tab_cam:
            cam_img = st.camera_input("Take a live photo from your camera")
            if cam_img:
                st.image(cam_img, caption="Captured Photo", use_container_width=True)
                images_to_analyze = [cam_img.getvalue()]

        if st.button("🔍 Analyze with AI"):
            if images_to_analyze:
                with st.spinner("AI വിശകലനം ചെയ്യുന്നു..."):
                    ok, analysis_result = analyze_images_with_groq(images_to_analyze)
                    st.subheader("📊 AI Analysis Report")
                    if ok:
                        st.success(analysis_result)
                        st.session_state["last_vision_report"] = analysis_result
                        st.session_state.pop("last_vision_advice", None)
                    else:
                        st.error(analysis_result)

        if "last_vision_report" in st.session_state:
            st.markdown("---")
            c1, c2 = st.columns(2)
            with c1:
                pdf_bytes = generate_vision_pdf(st.session_state["last_vision_report"])
                st.download_button(
                    label="📥 Download PDF Report",
                    data=pdf_bytes,
                    file_name=f"CCTV_Report_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                    mime="application/pdf",
                )
            with c2:
                if st.button("🧠 Get AI Business Advice"):
                    with st.spinner("AI ഉപദേശം തയ്യാറാക്കുന്നു..."):
                        st.session_state["last_vision_advice"] = get_ai_business_advice(
                            st.session_state["last_vision_report"]
                        )

            if "last_vision_advice" in st.session_state:
                st.markdown(
                    f"""
                    <div style="
                        background: rgba(245, 243, 255, 0.92);
                        border-left: 6px solid #7c3aed;
                        border-radius: 16px;
                        padding: 18px 20px;
                        margin-top: 14px;
                        white-space: pre-wrap;
                        word-break: break-word;
                        line-height: 1.65;
                        color: #1a0b2e;
                    ">{html.escape(st.session_state["last_vision_advice"])}</div>
                    """,
                    unsafe_allow_html=True,
                )

    # --- 10. SMART PARSER ---
    elif page == "📄 Smart Parser":
        st.title("📄 Smart Document & Complaint Parser")
        st.write("ഒരു രേഖയുടെയോ പരാതിയുടെയോ ഫോട്ടോ അപ്‌ലോഡ് ചെയ്യുക. AI അതിൽ നിന്ന് പ്രധാന വിവരങ്ങൾ വേർതിരിച്ചെടുക്കും.")

        if not GROQ_API_KEY:
            st.error("Groq API Key ലഭ്യമല്ല!")
        else:
            uploaded_doc = st.file_uploader("Upload Document/Complaint Image", type=["jpg", "jpeg", "png"])

            if uploaded_doc is not None:
                st.image(uploaded_doc, caption="Uploaded Document", use_container_width=True)

                if st.button("🧠 Extract Information"):
                    with st.spinner("AI വിവരങ്ങൾ വേർതിരിക്കുന്നു..."):
                        try:
                            img_bytes = uploaded_doc.getvalue()
                            b64_img = base64.b64encode(img_bytes).decode("utf-8")

                            prompt = """
                            Analyze this document/complaint image. Extract the following information and return ONLY a valid JSON object:
                            {
                                "Name": "Customer/Person Name (if any)",
                                "Amount": "Total Amount (number only, if any)",
                                "Date": "Date mentioned (YYYY-MM-DD format, if any)",
                                "Category": "Type of issue (e.g., Complaint, Receipt, Note, etc.)",
                                "Summary": "A short 1-sentence summary of the content in Malayalam."
                            }
                            If a field is not found, put null.
                            """

                            client = Groq(api_key=GROQ_API_KEY)
                            response = _call_groq_vision_with_fallback(
                                client,
                                [
                                    {"type": "text", "text": prompt},
                                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}},
                                ],
                                max_tokens=300,
                                temperature=0.1,
                            )

                            raw_out = response.choices[0].message.content.strip()
                            json_match = re.search(r"\{.*\}", raw_out, re.DOTALL)

                            if json_match:
                                data = json.loads(json_match.group(0))

                                st.success("✅ Information Extracted Successfully!")
                                st.json(data)
                            else:
                                st.error("AI could not extract JSON data. Please try again.")

                        except Exception as e:
                            st.error(f"Error: {str(e)}")