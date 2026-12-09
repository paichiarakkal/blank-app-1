import json
import math
import os
import re
import sqlite3
import urllib.parse
from datetime import datetime, time, timedelta, timezone
import random
import numpy as np
import xml.etree.ElementTree as ET

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf
from groq import Groq
from streamlit_autorefresh import st_autorefresh

# --- 1. CONFIG & SETTINGS ---
st.set_page_config(page_title="PAICHI AI TRADING v16.0", layout="wide")
st_autorefresh(interval=60000, key="auto_refresh")

GST = timezone(timedelta(hours=4))
IST = timezone(timedelta(hours=5, minutes=30))
DB_FILE = "paichi_terminal_v16.db"
NIFTY_LOT_SIZE = 75

WA_PHONE = st.secrets.get("WA_PHONE", "971551347989")
WA_API_KEY = st.secrets.get("WA_API_KEY", "7463030")
GROQ_API_KEY = st.secrets.get("GROQ_API_KEY", "")
TEXT_GROQ_MODEL = "openai/gpt-oss-120b"

USERS = st.secrets.get("TERMINAL_USERS", {
    "faisal": "faisal147",
    "shabana": "shabana123",
    "admin": "paichi786",
})


# --- 2. DATABASE & PERMANENT MEMORY ---
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS journal_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_date TEXT NOT NULL,
            user_name TEXT NOT NULL,
            asset TEXT NOT NULL,
            setup_model TEXT DEFAULT 'Manual / AI Setup',
            option_bias TEXT DEFAULT 'CE',
            entry_price REAL NOT NULL,
            sl_price REAL DEFAULT 0,
            target_price REAL DEFAULT 0,
            qty INTEGER DEFAULT 75,
            exit_price REAL,
            pnl REAL DEFAULT 0,
            followed_rules TEXT DEFAULT 'YES',
            status TEXT DEFAULT 'OPEN',
            notes TEXT DEFAULT ''
        )
    """)
    conn.commit()
    conn.close()


def add_journal_trade(user_name, asset, setup_model, option_bias, entry_price, sl_price, target_price, qty, followed_rules, notes):
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO journal_trades (
            trade_date, user_name, asset, setup_model, option_bias,
            entry_price, sl_price, target_price, qty, followed_rules, status, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
    """, (today_ist, user_name, asset, setup_model, option_bias, entry_price, sl_price, target_price, qty, followed_rules, notes))
    conn.commit()
    conn.close()


def close_journal_trade(trade_id: int, exit_price: float) -> float:
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT entry_price, qty FROM journal_trades WHERE id = ?", (trade_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return 0.0
    entry_p, qty = float(row[0]), int(row[1])
    pnl = (exit_price - entry_p) * qty
    cur.execute("""
        UPDATE journal_trades
        SET exit_price = ?, pnl = ?, status = 'CLOSED'
        WHERE id = ?
    """, (exit_price, pnl, trade_id))
    conn.commit()
    conn.close()
    return pnl


def get_journal_df() -> pd.DataFrame:
    conn = sqlite3.connect(DB_FILE)
    df = pd.read_sql_query("SELECT * FROM journal_trades ORDER BY id DESC", conn)
    conn.close()
    return df


def get_stored_signal(asset_name: str) -> str:
    filename = f"sig_{asset_name.replace(' ', '_')}.txt"
    if os.path.exists(filename):
        with open(filename, "r", encoding="utf-8") as f:
            return f.read().strip()
    return ""


def save_signal_to_file(asset_name: str, signal_text: str):
    filename = f"sig_{asset_name.replace(' ', '_')}.txt"
    with open(filename, "w", encoding="utf-8") as f:
        f.write(signal_text)


def get_kill_switch_status() -> bool:
    today_key = datetime.now(IST).strftime("%Y-%m-%d")
    return os.path.exists(f"killswitch_{today_key}.txt")


def set_kill_switch(active: bool):
    today_key = datetime.now(IST).strftime("%Y-%m-%d")
    fname = f"killswitch_{today_key}.txt"
    if active:
        with open(fname, "w", encoding="utf-8") as f:
            f.write("LOCKED")
    elif os.path.exists(fname):
        os.remove(fname)


# --- 3. SESSION & VOLATILITY FILTER ---
def get_market_session_status(now_ist: datetime, atr_val: float, spot_price: float) -> dict:
    t = now_ist.time()
    weekday = now_ist.weekday()
    atr_pct = (atr_val / spot_price * 100) if spot_price > 0 else 0.0

    if weekday >= 5:
        status = "Weekend / Market Closed"
        banner_type = "info"
        msg = "ഇന്ന് വീക്കെൻഡ് (ശനി/ഞായർ) ആയതിനാൽ മാർക്കറ്റ് അവധിയാണ്. അവസാന ഡാറ്റ വെച്ച് പഠനവും പ്രാക്ടീസും നടത്താം."
    elif time(9, 15) <= t <= time(9, 30):
        status = "Opening Volatility (9:15 - 9:30 AM)"
        banner_type = "warning"
        msg = "⚠️ ഓപ്പണിംഗ് വോളാറ്റിലിറ്റി സമയം: ആദ്യ 15 മിനിറ്റിൽ സ്പൈക്കുകൾ വരാം. കാൻഡിൽ ക്ലോസിംഗ് കാത്തിരിക്കുക."
    elif time(9, 30) < t <= time(15, 30):
        status = "Active Market Session"
        banner_type = "success"
        msg = "✅ മാർക്കറ്റ് സെഷൻ സജീവം: ലെവലുകളും Stop-Loss അച്ചടക്കവും കർശനമായി പാലിക്കുക."
    else:
        status = "After-Hours / Post-Market"
        banner_type = "info"
        msg = "🕒 മാർക്കറ്റ് സമയത്തിന് പുറത്താണ്. ഇന്നത്തെ ട്രേഡുകൾ ജേണലിൽ പരിശോധിച്ച് AI Mistake Reviewer ഉപയോഗിക്കാം."

    if atr_pct >= 0.25 and weekday < 5:
        msg += f" | 🔥 High Intraday ATR ({atr_val:.1f} pts / {atr_pct:.2f}%)"

    return {"status": status, "banner_type": banner_type, "message": msg}


# --- 4. PREMIUM FINTECH DESIGN ---
st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;600;700;800&display=swap');
    html, body, [class*="css"] { font-family: 'Poppins', sans-serif !important; }
    .stApp { background: linear-gradient(135deg, #120624, #260947, #0B0F19); color: #fff; }
    [data-testid="stSidebar"] { background: rgba(10, 12, 24, 0.92) !important; border-right: 1px solid rgba(255, 215, 0, 0.2); }
    .stButton>button {
        background: linear-gradient(135deg, #FFD700, #FF9900);
        color: #000 !important;
        border-radius: 12px;
        font-weight: 700 !important;
        width: 100%;
        height: 46px;
        font-size: 15px;
        border: none;
        box-shadow: 0 4px 15px rgba(255, 180, 0, 0.35);
    }
    .terminal-banner {
        background: linear-gradient(135deg, rgba(255, 215, 0, 0.14), rgba(138, 43, 226, 0.12));
        padding: 20px;
        border-radius: 18px;
        border: 1px solid rgba(255, 215, 0, 0.3);
        border-left: 8px solid #FFD700;
        margin-bottom: 18px;
        text-align: center;
    }
    .signal-card {
        background: linear-gradient(160deg, rgba(255, 255, 255, 0.08), rgba(255, 255, 255, 0.02));
        backdrop-filter: blur(14px);
        padding: 20px;
        border-radius: 20px;
        border: 2px solid rgba(255, 215, 0, 0.35);
        text-align: center;
        margin-bottom: 16px;
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);
    }
    .level-pill {
        display: inline-block;
        background: rgba(255, 255, 255, 0.08);
        padding: 4px 10px;
        border-radius: 8px;
        font-size: 12px;
        margin: 3px;
        color: #E2E8F0;
    }
    h1, h2, h3, p, label { color: white !important; }
    </style>
""", unsafe_allow_html=True)

if "auth" not in st.session_state:
    st.session_state.auth = False
if "user" not in st.session_state:
    st.session_state.user = ""
if "last_entry_plan" not in st.session_state:
    st.session_state.last_entry_plan = None


# --- 5. WHATSAPP & INDICATOR ENGINES ---
def send_callmebot_whatsapp(message_text: str) -> bool:
    if not WA_PHONE or not WA_API_KEY:
        return False
    url = (
        f"https://api.callmebot.com/whatsapp.php?phone={WA_PHONE}"
        f"&text={urllib.parse.quote(message_text)}&apikey={WA_API_KEY}"
    )
    try:
        resp = requests.get(url, timeout=10)
        return resp.status_code == 200
    except Exception:
        return False


def calculate_supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> pd.DataFrame:
    data = df.copy()
    data['H-L'] = data['High'] - data['Low']
    data['H-PC'] = (data['High'] - data['Close'].shift(1)).abs()
    data['L-PC'] = (data['Low'] - data['Close'].shift(1)).abs()
    data['TR'] = data[['H-L', 'H-PC', 'L-PC']].max(axis=1)
    
    data['ATR_ST'] = data['TR'].rolling(window=period).mean()
    data['Basic_Upper'] = (data['High'] + data['Low']) / 2 + (multiplier * data['ATR_ST'])
    data['Basic_Lower'] = (data['High'] + data['Low']) / 2 - (multiplier * data['ATR_ST'])
    
    data['Final_Upper'] = 0.0
    data['Final_Lower'] = 0.0
    data['SuperTrend'] = 0.0
    data['Trend'] = 1
    
    for i in range(1, len(data)):
        if data['Close'].iloc[i] > data['Final_Upper'].iloc[i-1]:
            data.loc[data.index[i], 'Trend'] = 1
        elif data['Close'].iloc[i] < data['Final_Lower'].iloc[i-1]:
            data.loc[data.index[i], 'Trend'] = -1
        else:
            data.loc[data.index[i], 'Trend'] = data['Trend'].iloc[i-1]
            
        if data['Trend'].iloc[i] == 1 and data['Basic_Lower'].iloc[i] > data['Final_Lower'].iloc[i-1]:
            data.loc[data.index[i], 'Final_Lower'] = data['Basic_Lower'].iloc[i]
        elif data['Trend'].iloc[i] == -1 and data['Basic_Upper'].iloc[i] < data['Final_Upper'].iloc[i-1]:
            data.loc[data.index[i], 'Final_Upper'] = data['Basic_Upper'].iloc[i]
            
        if data['Trend'].iloc[i] == 1:
            data.loc[data.index[i], 'SuperTrend'] = data['Final_Lower'].iloc[i]
        else:
            data.loc[data.index[i], 'SuperTrend'] = data['Final_Upper'].iloc[i]
            
    return data


def calculate_extra_indicators(df: pd.DataFrame) -> dict:
    data = df.copy()
    data["EMA9"] = data["Close"].ewm(span=9, adjust=False).mean()
    data["EMA21"] = data["Close"].ewm(span=21, adjust=False).mean()

    data['Typical_Price'] = (data['High'] + data['Low'] + data['Close']) / 3
    data['VWAP'] = (data['Typical_Price'] * data['Volume']).cumsum() / data['Volume'].cumsum()

    data = calculate_supertrend(data)

    sma20 = data["Close"].rolling(window=20).mean()
    std20 = data["Close"].rolling(window=20).std()
    data["BB_Upper"] = sma20 + (2 * std20)
    data["BB_Lower"] = sma20 - (2 * std20)

    high_low = data["High"] - data["Low"]
    high_close = (data["High"] - data["Close"].shift()).abs()
    low_close = (data["Low"] - data["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    data["ATR14"] = tr.rolling(window=14).mean()

    latest = data.iloc[-1]
    last_close = float(latest["Close"])
    return {
        "ema9": float(latest["EMA9"]) if pd.notna(latest["EMA9"]) else last_close,
        "ema21": float(latest["EMA21"]) if pd.notna(latest["EMA21"]) else last_close,
        "vwap": float(latest["VWAP"]) if pd.notna(latest["VWAP"]) else last_close,
        "supertrend": float(latest["SuperTrend"]) if pd.notna(latest["SuperTrend"]) else last_close,
        "trend": int(latest["Trend"]) if pd.notna(latest["Trend"]) else 1,
        "bb_upper": float(latest["BB_Upper"]) if pd.notna(latest["BB_Upper"]) else last_close,
        "bb_lower": float(latest["BB_Lower"]) if pd.notna(latest["BB_Lower"]) else last_close,
        "atr": float(latest["ATR14"]) if pd.notna(latest["ATR14"]) else 25.0,
        "df": data,
    }


def extract_first_number(text_val, fallback: float) -> float:
    if isinstance(text_val, (int, float)):
        return float(text_val)
    match = re.search(r"\d+(?:\.\d+)?", str(text_val).replace(",", ""))
    return float(match.group(0)) if match else float(fallback)


# --- 6. NEWS FEED ENGINE ---
@st.cache_data(ttl=300)
def get_market_news():
    try:
        url = "https://news.google.com/rss/search?q=Nifty+OR+Sensex+OR+Indian+Stock+Market&hl=en-IN&gl=IN&ceid=IN:en"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        root = ET.fromstring(response.content)
        news_items = []
        
        for item in root.findall('./channel/item')[:5]:
            title = item.find('title').text
            link = item.find('link').text
            pub_date = item.find('pubDate').text
            
            try:
                dt = pd.to_datetime(pub_date)
                pub_date_str = dt.strftime("%d %b %Y %I:%M %p")
            except:
                pub_date_str = pub_date
                
            news_items.append({
                "title": title,
                "link": link,
                "date": pub_date_str
            })
        return news_items
    except Exception as e:
        print(f"News Fetch Error: {e}")
        return []


def get_news_sentiment(news_list):
    if not news_list or not GROQ_API_KEY:
        return "Sentiment analysis unavailable."
        
    titles = "\n".join([f"- {n['title']}" for n in news_list])
    prompt = f"""
    Analyze the sentiment of these recent market news headlines:
    {titles}
    
    Reply in Malayalam with one short sentence: Is the overall market sentiment Positive, Negative, or Neutral? Why?
    """
    try:
        client = Groq(api_key=GROQ_API_KEY)
        resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=100
        )
        return resp.choices[0].message.content.strip()
    except:
        return "AI sentiment analysis error."


# --- 7. AI SIGNAL, ENTRY PLAN & MISTAKE REVIEWER ---
def get_ai_trading_signal(asset_name, last_price, rsi, pivot, s1, r1, prev_close, ind):
    if not GROQ_API_KEY:
        return None

    trend_txt = "Bullish (EMA9 > EMA21)" if ind["ema9"] > ind["ema21"] else "Bearish (EMA9 < EMA21)"
    prompt = f"""
    You are an expert Indian Stock Market & Options Analyst. Analyze {asset_name} for educational study only:
    - Current Price: {last_price:.2f}
    - Previous Close: {prev_close:.2f}
    - Pivot: {pivot:.2f} | S1: {s1:.2f} | R1: {r1:.2f}
    - RSI (14): {rsi:.1f} | {trend_txt} | EMA9: {ind['ema9']:.2f} | EMA21: {ind['ema21']:.2f} | ATR14: {ind['atr']:.1f}
    - VWAP: {ind['vwap']:.2f} | SuperTrend: {ind['supertrend']:.2f} (Trend: {'UP' if ind['trend'] == 1 else 'DOWN'})

    Decide signal: "BUY", "SELL", or "WAIT" (choose WAIT if sideways, unclear, or RSI > 78 overbought).
    Suggest realistic Stop-Loss (sl) and Target (target).
    Return ONLY valid JSON (no markdown):
    {{"signal": "WAIT", "sl": {s1:.2f}, "target": {r1:.2f}, "reason": "Short reason in Malayalam (max 12 words)"}}
    """
    try:
        client = Groq(api_key=GROQ_API_KEY)
        resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=160,
            temperature=0.2,
        )
        raw_out = (resp.choices[0].message.content or "").strip()
        json_match = re.search(r"\{.*\}", raw_out, re.DOTALL)
        if json_match:
            return json.loads(json_match.group(0))
    except Exception as e:
        print(f"AI Signal Error: {e}")
    return None


def get_ai_entry_plan(asset_name, spot_price, user_sup, user_res, pivot, rsi, ind, trade_dir):
    trend_txt = "Bullish (EMA9 > EMA21)" if ind["ema9"] > ind["ema21"] else "Bearish (EMA9 < EMA21)"

    if not GROQ_API_KEY:
        atr_buf = max(ind["atr"] * 0.75, 10.0)
        if trade_dir == "CE / Bullish Setup" or (trade_dir == "Auto (AI Decide)" and spot_price >= pivot and ind["ema9"] >= ind["ema21"]):
            return {
                "model": "Support Bounce / Bullish Continuation",
                "option_bias": "CE",
                "entry": f"{spot_price:.1f}",
                "sl": f"{spot_price - atr_buf:.1f}",
                "target": f"{user_res:.1f}",
                "checklist": "കാൻഡിൽ ക്ലോസിംഗ് കൺഫർമേഷൻ ഇല്ലാതെ എൻട്രി എടുക്കരുത്; 1-ട്രേഡ് നിയമം പാലിക്കുക.",
            }
        if trade_dir == "PE / Bearish Setup" or (trade_dir == "Auto (AI Decide)" and spot_price < pivot and ind["ema9"] < ind["ema21"]):
            return {
                "model": "Resistance Rejection / Bearish Breakdown",
                "option_bias": "PE",
                "entry": f"{spot_price:.1f}",
                "sl": f"{spot_price + atr_buf:.1f}",
                "target": f"{user_sup:.1f}",
                "checklist": "റെസിസ്റ്റൻസ് റിജക്ഷൻ ഉറപ്പാക്കിയ ശേഷം മാത്രം പരിഗണിക്കുക; SL കർശനമായി പാലിക്കുക.",
            }
        return {
            "model": "No-Trade / Sideways Range Wait",
            "option_bias": "WAIT",
            "entry": f"{spot_price:.1f}",
            "sl": f"{user_sup - atr_buf:.1f}",
            "target": f"{user_res:.1f}",
            "checklist": "സൈഡ്‌വേസ് റേഞ്ചിൽ തിടുക്കപ്പെട്ട് ട്രേഡ് എടുക്കരുത്; വ്യക്തമായ ബ്രേക്ക്/ബൗൺസ് കാത്തിരിക്കുക.",
        }

    prompt = f"""
    You are a disciplined Nifty Options study coach (educational analysis only, NOT financial advice).
    Analyze this setup:
    - Instrument: {asset_name} | Spot Price: {spot_price:.2f}
    - Manual Support: {user_sup:.2f} | Manual Resistance: {user_res:.2f} | Pivot: {pivot:.2f}
    - Indicators: {trend_txt}, EMA9={ind['ema9']:.2f}, EMA21={ind['ema21']:.2f}, RSI={rsi:.1f}, ATR14={ind['atr']:.1f}
    - VWAP: {ind['vwap']:.2f} | SuperTrend: {ind['supertrend']:.2f} ({'UP' if ind['trend'] == 1 else 'DOWN'})
    - Bollinger Range: {ind['bb_lower']:.2f} to {ind['bb_upper']:.2f}
    - Trader View: {trade_dir} | Rule: Max 1 trade per day, strict Stop-Loss.

    Suggest:
    1) Setup model name
    2) Option bias ("CE", "PE", or "WAIT")
    3) Entry level/zone
    4) Stop-Loss level & Target level
    5) Short Malayalam study checklist (max 15 words)

    Return ONLY valid JSON (no markdown):
    {{"model":"...", "option_bias":"WAIT", "entry":"...", "sl":"...", "target":"...", "checklist":"..."}}
    """
    try:
        client = Groq(api_key=GROQ_API_KEY)
        resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=200,
            temperature=0.2,
        )
        raw_out = (resp.choices[0].message.content or "").strip()
        json_match = re.search(r"\{.*\}", raw_out, re.DOTALL)
        if json_match:
            return json.loads(json_match.group(0))
    except Exception as e:
        print(f"AI Entry Plan Error: {e}")

    return {
        "model": "AI Fallback - Range Watch",
        "option_bias": "WAIT",
        "entry": f"{spot_price:.1f}",
        "sl": f"{user_sup - ind['atr']:.1f}",
        "target": f"{user_res:.1f}",
        "checklist": "ലെവലുകൾ കൃത്യമായി പരിശോധിച്ച് 1-ട്രേഡ് അച്ചടക്കം പാലിക്കുക.",
    }


def get_ai_mistake_review(trades_df: pd.DataFrame) -> str:
    if trades_df.empty:
        return "ഇതുവരെ ജേണലിൽ ട്രേഡുകളൊന്നുമില്ല. കുറച്ച് വെർച്വൽ ട്രേഡുകൾ രേഖപ്പെടുത്തിയ ശേഷം AI റിവ്യൂ നോക്കാം."

    sample_rows = trades_df.head(10)[
        ["trade_date", "asset", "setup_model", "option_bias", "entry_price", "sl_price", "target_price", "exit_price", "pnl", "followed_rules", "status", "notes"]
    ].to_dict(orient="records")

    if not GROQ_API_KEY:
        wins = int((trades_df["pnl"] > 0).sum())
        rule_yes = int((trades_df["followed_rules"] == "YES").sum())
        return (
            f"* **നല്ല കാര്യം:** {rule_yes} ട്രേഡുകളിൽ നിയമങ്ങൾ പാലിച്ചു; വിജയിച്ച ട്രേഡുകൾ: {wins}.\n"
            f"* **ശ്രദ്ധിക്കേണ്ടത്:** ഓരോ ട്രേഡിനും കൃത്യമായ Stop-Loss നിശ്ചയിച്ച് 1-ട്രേഡ് നിയമം തുടരുക."
        )

    prompt = f"""
    You are a strict, supportive trading coach reviewing virtual study trades in Malayalam.
    Recent trades data: {json.dumps(sample_rows, default=str)}

    Write a concise review in simple Malayalam with 3 bullet points:
    1) What went well / discipline strength
    2) Main mistake or risk to improve
    3) One concrete rule for the next session
    Keep it practical and under 120 words. No financial advice disclaimer needed in body.
    """
    try:
        client = Groq(api_key=GROQ_API_KEY)
        resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=260,
            temperature=0.3,
        )
        return (resp.choices[0].message.content or "").strip()
    except Exception as e:
        return f"AI റിവ്യൂ എടുക്കാൻ കഴിഞ്ഞില്ല: {e}"


def get_live_usd_rate_from_ai():
    if not GROQ_API_KEY:
        return 83.5
        
    try:
        client = Groq(api_key=GROQ_API_KEY)
        prompt = "What is the current approximate USD to INR exchange rate today? Reply with just the number (e.g., 83.5)."
        
        resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL, 
            messages=[{"role": "user", "content": prompt}],
            max_tokens=10
        )
        
        rate_text = resp.choices[0].message.content.strip()
        match = re.search(r"(\d+\.?\d*)", rate_text)
        if match:
            return float(match.group(1))
    except Exception as e:
        print(f"AI Rate Error: {e}")
        
    return 83.5


def run_ai_trading_team(asset_name, price, rsi, ind, news_sentiment):
    if not GROQ_API_KEY:
        return {"final_decision": "WAIT", "reason": "API Key Missing.", "analyst": "No API Key", "risk": "No API Key"}

    client = Groq(api_key=GROQ_API_KEY)
    
    try:
        # 1. Analyst Agent
        analyst_prompt = f"Analyze {asset_name} at price {price:.2f}. RSI is {rsi:.1f}. EMA9 is {ind['ema9']:.2f} and EMA21 is {ind['ema21']:.2f}. Give a 1-sentence technical trend view in Malayalam."
        analyst_resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL, 
            messages=[{"role":"user", "content": analyst_prompt}], 
            max_tokens=60
        )
        analyst_view = analyst_resp.choices[0].message.content.strip()

        # 2. Risk Manager Agent
        risk_prompt = f"Given RSI {rsi:.1f} for {asset_name}, is it safe to trade right now? (If RSI > 75, it's risky. If RSI < 30, it's oversold). Reply in 1 sentence in Malayalam."
        risk_resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL, 
            messages=[{"role":"user", "content": risk_prompt}], 
            max_tokens=60
        )
        risk_view = risk_resp.choices[0].message.content.strip()

        # 3. Trader Agent
        trader_prompt = f"""
        You are the Head Trader. Make a final decision (BUY, SELL, WAIT) for {asset_name}.
        Analyst View: {analyst_view}
        Risk Manager View: {risk_view}
        News Sentiment: {news_sentiment}
        
        Reply ONLY in JSON format: {{"decision": "BUY", "reason": "Short Malayalam reason"}}
        """
        trader_resp = client.chat.completions.create(
            model=TEXT_GROQ_MODEL, 
            messages=[{"role":"user", "content": trader_prompt}], 
            max_tokens=100
        )
        
        raw_out = (trader_resp.choices[0].message.content or "").strip()
        json_match = re.search(r"\{.*\}", raw_out, re.DOTALL)
        
        final_decision = "WAIT"
        final_reason = "AI could not decide."
        
        if json_match:
            try:
                parsed = json.loads(json_match.group(0))
                final_decision = parsed.get("decision", "WAIT")
                final_reason = parsed.get("reason", "No reason provided.")
            except:
                pass

        return {
            "analyst": analyst_view,
            "risk": risk_view,
            "final_decision": final_decision,
            "reason": final_reason
        }
        
    except Exception as e:
        return {
            "analyst": "Error analyzing trend.",
            "risk": "Error analyzing risk.",
            "final_decision": "ERROR",
            "reason": f"AI Error: {str(e)}"
        }


@st.cache_data(ttl=55)
def get_market_advisor(selected_symbols: dict) -> list:
    results = []
    usd_rate = get_live_usd_rate_from_ai()
    
    for name, sym in selected_symbols.items():
        try:
            df = yf.Ticker(sym).history(period="5d", interval="5m")
            if df.empty or len(df) < 22:
                continue

            last_p = float(df["Close"].iloc[-1])
            prev_close = float(df["Close"].iloc[-2])

            h = float(df["High"].tail(75).max())
            l = float(df["Low"].tail(75).min())
            pivot = (h + l + prev_close) / 3
            r1 = (2 * pivot) - l
            s1 = (2 * pivot) - h

            delta = df["Close"].diff()
            gain = delta.where(delta > 0, 0.0).rolling(window=14).mean()
            loss = (-delta.where(delta < 0, 0.0)).rolling(window=14).mean()
            last_loss = float(loss.iloc[-1])
            if last_loss == 0:
                rsi = 100.0
            else:
                rs = float(gain.iloc[-1]) / last_loss
                rsi = 100.0 - (100.0 / (1.0 + rs))

            ind = calculate_extra_indicators(df)
            ai_decision = get_ai_trading_signal(name, last_p, rsi, pivot, s1, r1, prev_close, ind)

            if isinstance(ai_decision, dict):
                signal = str(ai_decision.get("signal", "WAIT")).upper()
                if signal not in ["BUY", "SELL", "WAIT"]:
                    signal = "WAIT"
                reason = str(ai_decision.get("reason", "AI indicator & level check."))
                sl_val = float(ai_decision.get("sl", s1 if signal == "BUY" else r1))
                tgt_val = float(ai_decision.get("target", r1 if signal == "BUY" else s1))
            else:
                reason = "Rule-based EMA, RSI & Pivot check."
                if last_p > pivot and ind["ema9"] > ind["ema21"] and rsi > 55:
                    signal, sl_val, tgt_val = "BUY", s1, r1
                elif last_p < pivot and ind["ema9"] < ind["ema21"] and rsi < 45:
                    signal, sl_val, tgt_val = "SELL", r1, s1
                else:
                    signal, sl_val, tgt_val = "WAIT", s1, r1

            if signal == "BUY":
                color, icon = "#00FF88", "🚀"
            elif signal == "SELL":
                color, icon = "#FF4B4B", "📉"
            else:
                color, icon = "#FFD700", "⚖️"

            chg_pct = ((last_p - prev_close) / prev_close) * 100 if prev_close else 0.0
            
            # കറൻസി മാറ്റം (USD to INR)
            currency_symbol = "₹"
            if sym in ["CL=F", "BZ=F"]:
                last_p = last_p * usd_rate * 1.15
                sl_val = sl_val * usd_rate * 1.15
                tgt_val = tgt_val * usd_rate * 1.15
            elif sym in ["GC=F", "SI=F", "NG=F"]:
                last_p = last_p * usd_rate
                sl_val = sl_val * usd_rate
                tgt_val = tgt_val * usd_rate
            elif "^" in sym:
                currency_symbol = "" # ഇൻഡക്സുകൾക്ക് കറൻസി ചിഹ്നം വേണ്ട

            results.append({
                "name": name,
                "symbol": sym,
                "price": last_p,
                "chg_pct": chg_pct,
                "signal": signal,
                "reason": reason,
                "rsi": rsi,
                "pivot": pivot,
                "s1": s1,
                "r1": r1,
                "sl": sl_val,
                "target": tgt_val,
                "color": color,
                "icon": icon,
                "indicators": ind,
                "history": ind["df"].tail(60).reset_index(),
                "currency": currency_symbol
            })
        except Exception as e:
            print(f"Data Error ({name}): {e}")
    return results


# --- 8. NSE STOCK LIST ---
def get_nse_stock_list():
    return {
        "Reliance Industries": "RELIANCE.NS",
        "Tata Consultancy Services (TCS)": "TCS.NS",
        "HDFC Bank": "HDFCBANK.NS",
        "Infosys": "INFY.NS",
        "ICICI Bank": "ICICIBANK.NS",
        "State Bank of India (SBI)": "SBIN.NS",
        "Bharti Airtel": "BHARTIARTL.NS",
        "ITC Limited": "ITC.NS",
        "Larsen & Toubro (L&T)": "LT.NS",
        "Kotak Mahindra Bank": "KOTAKBANK.NS",
        "Axis Bank": "AXISBANK.NS",
        "Hindustan Unilever (HUL)": "HINDUNILVR.NS",
        "Bajaj Finance": "BAJFINANCE.NS",
        "Maruti Suzuki": "MARUTI.NS",
        "Sun Pharma": "SUNPHARMA.NS",
        "Titan Company": "TITAN.NS",
        "Asian Paints": "ASIANPAINT.NS",
        "Wipro": "WIPRO.NS",
        "HCL Technologies": "HCLTECH.NS",
        "Adani Enterprises": "ADANIENT.NS",
        "Tata Motors": "TATAMOTORS.NS",
        "Mahindra & Mahindra": "M&M.NS",
        "Power Grid": "POWERGRID.NS",
        "NTPC": "NTPC.NS",
        "UltraTech Cement": "ULTRACEMCO.NS",
        "Tata Steel": "TATASTEEL.NS",
        "JSW Steel": "JSWSTEEL.NS",
        "Bajaj Finserv": "BAJAJFINSV.NS",
        "Tech Mahindra": "TECHM.NS",
        "IndusInd Bank": "INDUSINDBK.NS",
        "Nestle India": "NESTLEIND.NS",
        "Dr. Reddy's Labs": "DRREDDY.NS",
        "Cipla": "CIPLA.NS",
        "Grasim Industries": "GRASIM.NS",
        "Hindalco": "HINDALCO.NS",
        "Coal India": "COALINDIA.NS",
        "Bharat Petroleum (BPCL)": "BPCL.NS",
        "Eicher Motors": "EICHERMOT.NS",
        "Hero MotoCorp": "HEROMOTOCO.NS",
        "Divi's Laboratories": "DIVISLAB.NS",
        "Britannia": "BRITANNIA.NS",
        "Apollo Hospitals": "APOLLOHOSP.NS",
        "Tata Consumer Products": "TATACONSUM.NS",
        "SBI Life Insurance": "SBILIFE.NS",
        "HDFC Life Insurance": "HDFCLIFE.NS",
        "Adani Ports": "ADANIPORTS.NS",
        "Bajaj Auto": "BAJAJ-AUTO.NS",
        "UPL": "UPL.NS",
        "Zomato": "ZOMATO.NS",
        "Paytm (One97 Communications)": "PAYTM.NS",
        "Nykaa (FSN E-Commerce)": "NYKAA.NS",
        "Policybazaar (PB Fintech)": "POLICYBZR.NS",
        "Adani Green Energy": "ADANIGREEN.NS",
        "Adani Total Gas": "ATGL.NS",
        "Vedanta": "VEDL.NS",
        "DLF": "DLF.NS",
        "Godrej Consumer": "GODREJCP.NS",
        "Dabur India": "DABUR.NS",
        "Marico": "MARICO.NS",
        "Siemens": "SIEMENS.NS",
        "ABB India": "ABB.NS",
        "Havells India": "HAVELLS.NS",
        "Pidilite Industries": "PIDILITIND.NS",
        "Berger Paints": "BERGEPAINT.NS",
        "IndiGo (InterGlobe Aviation)": "INDIGO.NS",
        "Indian Hotels (Taj)": "INDHOTEL.NS",
        "Punjab National Bank (PNB)": "PNB.NS",
        "Bank of Baroda": "BANKBARODA.NS",
        "Canara Bank": "CANBK.NS",
        "IRCTC": "IRCTC.NS",
        "HAL": "HAL.NS",
        "BEL": "BEL.NS",
        "BHEL": "BHEL.NS",
        "Trent (Westside)": "TRENT.NS",
        "Shree Cement": "SHREECEM.NS",
        "Ambuja Cements": "AMBUJACEM.NS",
        "Lupin": "LUPIN.NS",
        "Torrent Pharma": "TORNTPHARM.NS",
        "Zydus Lifesciences": "ZYDUSLIFE.NS",
        "SRF": "SRF.NS",
        "PI Industries": "PIIND.NS",
        "Cholamandalam Finance": "CHOLAFIN.NS",
        "Muthoot Finance": "MUTHOOTFIN.NS",
        "Bajaj Holdings": "BAJAJHLDNG.NS",
        "BOSCH": "BOSCHLTD.NS",
        "Jindal Steel": "JINDALSTEL.NS",
        "SAIL": "SAIL.NS",
        "NMDC": "NMDC.NS",
        "GAIL": "GAIL.NS",
        "Oil India": "OIL.NS",
        "Indian Oil (IOC)": "IOC.NS",
        "HPCL": "HINDPETRO.NS",
        "Bharat Forge": "BHARATFORG.NS",
        "Cummins India": "CUMMINSIND.NS",
        "Crude Oil (WTI)": "CL=F",
        "Brent Crude Oil": "BZ=F",
        "Gold Futures": "GC=F",
        "Silver Futures": "SI=F",
        "Natural Gas": "NG=F",
        "Nifty 50 Index": "^NSEI",
        "Bank Nifty Index": "^NSEBANK",
        "Nifty Next 50": "^NSMIDCP",
        "India VIX": "^INDIAVIX"
    }


# --- 9. MAIN APP ---
init_db()

if not st.session_state.auth:
    st.markdown('<div style="text-align:center; padding-top:50px;"><h1>🔐 PAICHI AI TRADING TERMINAL v16.0</h1></div>', unsafe_allow_html=True)
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        u = st.text_input("Username").strip().lower()
        p = st.text_input("Password", type="password")
        if st.button("LOGIN TO TERMINAL"):
            if USERS.get(u) == p:
                st.session_state.auth = True
                st.session_state.user = u
                st.rerun()
            else:
                st.error("Access Denied!")
else:
    curr_user = st.session_state.user
    now_ist = datetime.now(IST)
    now_gst = datetime.now(GST)
    ist_now = now_ist.strftime("%d %b %Y | %I:%M:%S %p IST")
    gst_now = now_gst.strftime("%I:%M %p GST")

    st.markdown(f"""
        <div class="terminal-banner">
            <span style="font-size:24px; color:#FFD700; font-weight:800;">🚀 PAICHI AI TRADING TERMINAL v16.0</span><br>
            <span style="font-size:13px; color:#E0B0FF;">Welcome, {curr_user.capitalize()} | 🕒 {ist_now} ({gst_now})</span>
        </div>
    """, unsafe_allow_html=True)

    # --- SIDEBAR MENU ---
    st.sidebar.subheader("📌 Navigation Menu")
    app_mode = st.sidebar.radio("Go to", ["📊 Market Signals", "📋 NSE Stock List", "🧠 AI Team Planner", "📈 Chart & Levels", "📝 Trading Journal", "⚙️ Settings"])
    
    # 🆕 Live News Feed in Sidebar
    st.sidebar.markdown("---")
    st.sidebar.subheader("📰 Live Market News")
    with st.sidebar:
        with st.spinner("Loading News..."):
            news_list = get_market_news()
            if news_list:
                for news in news_list:
                    st.markdown(f"""
                        <div style="background: rgba(255,255,255,0.05); padding: 8px; border-radius: 8px; margin-bottom: 8px; border-left: 3px solid #FFD700;">
                            <a href="{news['link']}" target="_blank" style="color: #00BFFF; text-decoration: none; font-size: 13px; font-weight: 600;">{news['title']}</a><br>
                            <span style="color: #aaa; font-size: 10px;">{news['date']}</span>
                        </div>
                    """, unsafe_allow_html=True)
            else:
                st.info("No news available right now.")

    # --- GLOBAL DATA FETCHING ---
    if app_mode == "📋 NSE Stock List":
        # സ്റ്റോക്ക് ലിസ്റ്റിൽ നിന്ന് തിരഞ്ഞെടുക്കുമ്പോൾ
        nse_stocks = get_nse_stock_list()
        
        st.sidebar.markdown("---")
        st.sidebar.subheader("🔍 Search & Select")
        search_query = st.sidebar.text_input("Search Stock:", "").strip().lower()
        
        if search_query:
            filtered_stocks = {k: v for k, v in nse_stocks.items() if search_query in k.lower()}
        else:
            filtered_stocks = nse_stocks
            
        if not filtered_stocks:
            st.sidebar.warning("No stocks found.")
            st.stop()
            
        selected_stock_name = st.sidebar.selectbox("Select a Stock", list(filtered_stocks.keys()))
        selected_ticker = filtered_stocks[selected_stock_name]
        symbols_map = {selected_stock_name: selected_ticker}
    else:
        symbols_map = {"Nifty 50": "^NSEI"}

    with st.spinner("Fetching Live Market Data..."):
        markets = get_market_advisor(symbols_map)

    if not markets:
        st.warning("No data found. Please try again.")
        st.stop()

    chosen = markets[0]
    chosen_ind = chosen["indicators"]
    hist_df = chosen["history"]
    time_col = "Datetime" if "Datetime" in hist_df.columns else hist_df.columns[0]
    curr_sym = chosen["currency"]

    # Market Session Status
    sess_info = get_market_session_status(now_ist, chosen_ind["atr"], chosen["price"])
    if sess_info["banner_type"] == "warning":
        st.warning(sess_info["message"])
    elif sess_info["banner_type"] == "success":
        st.success(sess_info["message"])
    else:
        st.info(sess_info["message"])

    # --- PAGES ROUTING ---

    # 1. MARKET SIGNALS PAGE
    if app_mode == "📊 Market Signals":
        st.subheader("📊 Live AI Market Signals")
        ind = chosen["indicators"]
        st.markdown(f"""
            <div class="signal-card" style="border-color: {chosen['color']} !important;">
                <h3 style="color:#E0B0FF !important; margin-bottom:4px;">{chosen["name"]}</h3>
                <div style="color:{chosen["color"]} !important; font-size:42px; font-weight:800; line-height:1.1;">{chosen["icon"]} {chosen["signal"]}</div>
                <div style="color:#FFD700 !important; font-size:32px; font-weight:700; margin:6px 0;">{curr_sym}{chosen["price"]:,.2f} <span style="font-size:15px;">({chosen["chg_pct"]:+.2f}%)</span></div>
                <div>
                    <span class="level-pill">S1: {curr_sym}{chosen["s1"]:,.1f}</span>
                    <span class="level-pill">Pivot: {curr_sym}{chosen["pivot"]:,.1f}</span>
                    <span class="level-pill">R1: {curr_sym}{chosen["r1"]:,.1f}</span>
                </div>
                <div style="margin-top:6px;">
                    <span class="level-pill">EMA9: {curr_sym}{ind["ema9"]:,.1f}</span>
                    <span class="level-pill">EMA21: {curr_sym}{ind["ema21"]:,.1f}</span>
                    <span class="level-pill">ATR14: {ind["atr"]:,.1f}</span>
                    <span class="level-pill">RSI: {chosen["rsi"]:.1f}</span>
                </div>
                <div style="margin-top:6px;">
                    <span class="level-pill">VWAP: {curr_sym}{ind['vwap']:,.1f}</span>
                    <span class="level-pill" style="color: {'#00FF88' if ind['trend'] == 1 else '#FF4B4B'};">ST: {curr_sym}{ind['supertrend']:,.1f}</span>
                </div>
                <div style="margin-top:6px;">
                    <span class="level-pill" style="color:#FF8080;">🛑 SL: {curr_sym}{chosen["sl"]:,.1f}</span>
                    <span class="level-pill" style="color:#80FFAA;">🎯 Target: {curr_sym}{chosen["target"]:,.1f}</span>
                </div>
                <p style="color:#FFD700; font-size:13px; font-style:italic; margin-top:10px;">🧠 {chosen["reason"]}</p>
            </div>
        """, unsafe_allow_html=True)

        if chosen["rsi"] >= 75:
            st.warning(f"⚠️ Overbought Caution (RSI: {chosen['rsi']:.1f}) — Pullback / Profit booking സാധ്യത ശ്രദ്ധിക്കുക.")
        elif chosen["rsi"] <= 25:
            st.warning(f"⚠️ Oversold Caution (RSI: {chosen['rsi']:.1f}) — Bounce സാധ്യത ശ്രദ്ധിക്കുക.")
        
        if news_list:
            sentiment = get_news_sentiment(news_list)
            st.info(f"🧠 **AI News Sentiment:** {sentiment}")
        
        if st.button("📲 Send WhatsApp Alert"):
            auto_msg = f"🚀 *PAICHI SIGNAL*\nAsset: {chosen['name']}\nSignal: {chosen['signal']}\nPrice: {curr_sym}{chosen['price']:.2f}"
            if send_callmebot_whatsapp(auto_msg):
                st.success("Alert Sent!")

    # 2. NSE STOCK LIST PAGE
    elif app_mode == "📋 NSE Stock List":
        st.subheader(f"📋 {chosen['name']} Analysis")
        st.write("താഴെ പറയുന്ന സ്റ്റോക്കുകളിൽ ഏതെങ്കിലും ഒന്ന് തിരഞ്ഞെടുത്ത് അതിന്റെ വിവരങ്ങൾ കാണാം.")
        
        # സെർച്ച് ബോക്സ്
        search_query = st.text_input("🔍 Search Stock (e.g., Reliance, TCS, Bank):", "").strip().lower()
        nse_stocks = get_nse_stock_list()
        
        if search_query:
            filtered_stocks = {k: v for k, v in nse_stocks.items() if search_query in k.lower()}
        else:
            filtered_stocks = nse_stocks
            
        if not filtered_stocks:
            st.warning("No stocks found matching your search.")
        else:
            # തിരഞ്ഞെടുത്ത സ്റ്റോക്കിന്റെ വിവരങ്ങൾ കാണിക്കുന്നു
            s = chosen
            ind = s["indicators"]
            
            st.markdown(f"""
                <div class="signal-card" style="border-color: {s['color']} !important;">
                    <h3 style="color:#E0B0FF !important;">{s["name"]}</h3>
                    <div style="color:{s["color"]} !important; font-size:42px; font-weight:800;">{s["icon"]} {s["signal"]}</div>
                    <div style="color:#FFD700 !important; font-size:32px; font-weight:700;">{curr_sym}{s["price"]:,.2f} <span style="font-size:15px;">({s["chg_pct"]:+.2f}%)</span></div>
                    <div>
                        <span class="level-pill">S1: {curr_sym}{s["s1"]:,.1f}</span>
                        <span class="level-pill">Pivot: {curr_sym}{s["pivot"]:,.1f}</span>
                        <span class="level-pill">R1: {curr_sym}{s["r1"]:,.1f}</span>
                    </div>
                    <div style="margin-top:6px;">
                        <span class="level-pill">EMA9: {curr_sym}{ind["ema9"]:,.1f}</span>
                        <span class="level-pill">EMA21: {curr_sym}{ind["ema21"]:,.1f}</span>
                        <span class="level-pill">RSI: {s["rsi"]:.1f}</span>
                    </div>
                    <div style="margin-top:6px;">
                        <span class="level-pill">VWAP: {curr_sym}{ind['vwap']:,.1f}</span>
                        <span class="level-pill" style="color: {'#00FF88' if ind['trend'] == 1 else '#FF4B4B'};">ST: {curr_sym}{ind['supertrend']:,.1f}</span>
                    </div>
                    <p style="color:#FFD700; font-size:13px; font-style:italic; margin-top:10px;">🧠 {s["reason"]}</p>
                </div>
            """, unsafe_allow_html=True)
            
            # ചാർട്ട് കാണിക്കുന്നു
            fig = go.Figure(data=[
                go.Candlestick(
                    x=hist_df[time_col], open=hist_df["Open"], high=hist_df["High"],
                    low=hist_df["Low"], close=hist_df["Close"], name=s["name"],
                )
            ])
            if "EMA9" in hist_df.columns:
                fig.add_trace(go.Scatter(x=hist_df[time_col], y=hist_df["EMA9"], mode="lines", name="EMA 9", line=dict(color="#00BFFF", width=1.2)))
            
            fig.update_layout(
                title=f"{s['name']} 5-Min Chart",
                xaxis_rangeslider_visible=False, template="plotly_dark",
                height=400, margin=dict(l=10, r=10, t=40, b=10),
            )
            st.plotly_chart(fig, use_container_width=True)

    # 3. AI TEAM PLANNER PAGE
    elif app_mode == "🧠 AI Team Planner":
        st.subheader("🤖 AI Setup & Entry Agent")
        
        # --- ഭാഗം 1: മാനുവൽ എൻട്രി പ്ലാനർ ---
        m_col1, m_col2, m_col3 = st.columns(3)
        with m_col1:
            user_sup = st.number_input("Your Chart Support Level", value=round(chosen["s1"], 1), step=5.0)
        with m_col2:
            user_res = st.number_input("Your Chart Resistance Level", value=round(chosen["r1"], 1), step=5.0)
        with m_col3:
            trade_dir = st.selectbox("Preferred Study View", ["Auto (AI Decide)", "CE / Bullish Setup", "PE / Bearish Setup"])

        if st.button("🧠 Generate AI Plan"):
            with st.spinner("Analyzing..."):
                st.session_state.last_entry_plan = get_ai_entry_plan(
                    asset_name=chosen["name"], spot_price=chosen["price"],
                    user_sup=float(user_sup), user_res=float(user_res),
                    pivot=chosen["pivot"], rsi=chosen["rsi"],
                    ind=chosen_ind, trade_dir=trade_dir,
                )

        if st.session_state.last_entry_plan:
            plan = st.session_state.last_entry_plan
            st.markdown(f"""
                <div class="signal-card" style="text-align:left;">
                    <h3 style="color:#FFD700 !important;">🧠 AI Plan</h3>
                    <p><b>Setup Model:</b> {plan.get('model', '-')} | <b>Option Bias:</b> {plan.get('option_bias', '-')}</p>
                    <p><b>Entry Zone:</b> <code>{plan.get('entry', '-')}</code></p>
                    <p><b>Stop-Loss (SL):</b> <code>{plan.get('sl', '-')}</code> | <b>Target:</b> <code>{plan.get('target', '-')}</code></p>
                    <p style="color:#E0B0FF;"><b>Checklist:</b> {plan.get('checklist', '-')}</p>
                </div>
            """, unsafe_allow_html=True)

        # --- ഭാഗം 2: Multi-Agent Trading Team (AI ഏജന്റ്) ---
        st.markdown("---")
        st.subheader("👥 Multi-Agent Trading Team Analysis")
        st.write("ഇവിടെ വിവിധ AI ഏജന്റുകൾ ചേർന്ന് ഒരു ടീമായി ട്രേഡിംഗ് തീരുമാനം എടുക്കുന്നു.")
        
        if st.button("🚀 Run AI Trading Team"):
            with st.spinner("AI ടീം വിശകലനം ചെയ്യുന്നു..."):
                news_list = get_market_news()
                sentiment = get_news_sentiment(news_list) if news_list else "Neutral"
                
                team_result = run_ai_trading_team(
                    chosen["name"], chosen["price"], chosen["rsi"], chosen_ind, sentiment
                )
                
                if "error" in team_result:
                    st.error(team_result["error"])
                else:
                    st.markdown(f"""
                    <div class="signal-card" style="text-align:left; border-color: #FFD700 !important;">
                        <h3 style="color:#FFD700 !important;">🧠 Final Team Decision: {team_result['final_decision']}</h3>
                        <p><b>📊 Analyst View:</b> {team_result['analyst']}</p>
                        <p><b>🛡️ Risk Manager View:</b> {team_result['risk']}</p>
                        <p><b>📰 News Sentiment:</b> {sentiment}</p>
                        <p style="color:#E0B0FF;"><b>💡 Final Reason:</b> {team_result['reason']}</p>
                    </div>
                    """, unsafe_allow_html=True)

    # 4. CHART & LEVELS PAGE
    elif app_mode == "📈 Chart & Levels":
        st.subheader(f"{chosen['name']} Chart & Levels")
        
        fig = go.Figure(data=[
            go.Candlestick(
                x=hist_df[time_col], open=hist_df["Open"], high=hist_df["High"],
                low=hist_df["Low"], close=hist_df["Close"], name=chosen["name"],
            )
        ])
        if "EMA9" in hist_df.columns:
            fig.add_trace(go.Scatter(x=hist_df[time_col], y=hist_df["EMA9"], mode="lines", name="EMA 9", line=dict(color="#00BFFF", width=1.2)))
        if "EMA21" in hist_df.columns:
            fig.add_trace(go.Scatter(x=hist_df[time_col], y=hist_df["EMA21"], mode="lines", name="EMA 21", line=dict(color="#FFA500", width=1.2)))
        
        if "VWAP" in hist_df.columns:
            fig.add_trace(go.Scatter(x=hist_df[time_col], y=hist_df["VWAP"], mode="lines", name="VWAP", line=dict(color="#FF00FF", width=1.5, dash='dot')))

        if "SuperTrend" in hist_df.columns:
            fig.add_trace(go.Scatter(x=hist_df[time_col], y=hist_df["SuperTrend"], mode="lines", name="SuperTrend", line=dict(color="#FFD700", width=2)))

        fig.add_hline(y=chosen["r1"], line_dash="dash", line_color="#00FF88", annotation_text="R1 Resistance")
        fig.add_hline(y=chosen["s1"], line_dash="dash", line_color="#FF4B4B", annotation_text="S1 Support")
        fig.add_hline(y=chosen["pivot"], line_dash="dot", line_color="#FFD700", annotation_text="Pivot")

        fig.update_layout(
            title=f"{chosen['name']} 5-Min Chart (EMA, VWAP, SuperTrend)",
            xaxis_rangeslider_visible=False, template="plotly_dark",
            height=500, margin=dict(l=10, r=10, t=40, b=10),
        )
        st.plotly_chart(fig, use_container_width=True)

    # 5. TRADING JOURNAL PAGE
    elif app_mode == "📝 Trading Journal":
        st.subheader("✅ Pre-Trade Checklist & Journal")
        c1, c2, c3, c4 = st.columns(4)
        chk1 = c1.checkbox("S/R marked")
        chk2 = c2.checkbox("SL set")
        chk3 = c3.checkbox("1-trade rule")
        chk4 = c4.checkbox("No FOMO")
        
        if chk1 and chk2 and chk3 and chk4:
            st.success("Ready to log trade.")
        else:
            st.warning("Complete checklist first.")

        with st.form("journal_entry_form"):
            j_model = st.text_input("Setup Model", value="Study Setup")
            j_entry = st.number_input("Entry Level", min_value=0.01, value=float(chosen["price"]), step=5.0)
            j_qty = st.number_input("Quantity", min_value=1, value=75, step=1)
            if st.form_submit_button("💾 Log Trade"):
                add_journal_trade(curr_user, chosen["name"], j_model, "CE", float(j_entry), 0.0, 0.0, int(j_qty), "YES", "")
                st.success("Logged!")
                st.rerun()

        j_df = get_journal_df()
        if not j_df.empty:
            st.dataframe(j_df, use_container_width=True)
            
        if st.button("🔍 Generate AI Review"):
             with st.spinner("Reviewing..."):
                st.markdown(get_ai_mistake_review(j_df))

    # 6. SETTINGS PAGE
    elif app_mode == "⚙️ Settings":
        st.subheader("⚙️ Terminal Controls")
        auto_wa_alerts = st.toggle("📲 Enable WhatsApp Signal Alerts", value=True)
        
        kill_locked = get_kill_switch_status()
        if kill_locked:
            st.error("🛑 Kill Switch ACTIVE")
            if st.button("🔓 Unlock"):
                set_kill_switch(False)
                st.rerun()
        else:
            if st.button("🛑 Activate Kill Switch"):
                set_kill_switch(True)
                st.rerun()

        if st.button("🔄 Refresh Market Data"):
            st.cache_data.clear()
            st.rerun()

        if st.button("Logout"):
            st.session_state.auth = False
            st.rerun()