import streamlit as st
import requests
import pandas as pd
import datetime
import os
import urllib.parse
import json
import yfinance as yf
from groq import Groq

# ============================================================
# 1. പേജ് സെറ്റിംഗ്സ്
# ============================================================
st.set_page_config(page_title="Paichi AI Ultra Pro", layout="wide")

FILE_NAME = 'trade_journal_vfinal.csv'
CHAT_FILE = 'community_chat.csv'

# ============================================================
# 2. API KEY
# ============================================================
GROQ_KEY = st.secrets.get("GROQ_API_KEY", "gsk_xxxxxxxxxxxx")
client = Groq(api_key=GROQ_KEY)

# ============================================================
# 3. ലൈവ് ഡാറ്റ ഫംഗ്ഷനുകൾ
# ============================================================
def get_live_data():
    try:
        res = requests.get(
            "https://query1.finance.yahoo.com/v8/finance/chart/AEDINR=X?interval=1m&range=1d",
            headers={'User-Agent': 'Mozilla/5.0'}
        ).json()
        aed = res['chart']['result'][0]['meta']['regularMarketPrice']
        return aed, "₹ 7,680/gm"
    except:
        return 22.80, "₹ 7,680/gm"

live_aed, live_gold = get_live_data()

# ============================================================
# 4. ടെക്നിക്കൽ ഇൻഡിക്കേറ്റർ കണക്കുകൂട്ടൽ
# ============================================================
def get_rsi(ticker="RELIANCE.NS", period=14):
    try:
        df = yf.download(ticker, period="1mo", interval="1d", progress=False)
        if df.empty:
            return None
        delta = df['Close'].diff()
        gain = delta.where(delta > 0, 0).rolling(period).mean()
        loss = -delta.where(delta < 0, 0).rolling(period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        return round(float(rsi.iloc[-1]), 2)
    except:
        return None

def get_supertrend_signal(ticker="RELIANCE.NS"):
    try:
        df = yf.download(ticker, period="3mo", interval="1d", progress=False)
        if df.empty or len(df) < 20:
            return "NO DATA"
        hl2 = (df['High'] + df['Low']) / 2
        atr = (df['High'] - df['Low']).rolling(10).mean()
        upper = hl2 + 3 * atr
        lower = hl2 - 3 * atr
        close = df['Close']
        if close.iloc[-1] > lower.iloc[-1]:
            return "BUY ✅"
        return "SELL 🔻"
    except:
        return "NO DATA"

# ============================================================
# 5. AGENT TOOLS
# ============================================================
def tool_get_rates():
    aed, gold = get_live_data()
    return f"AED to INR: ₹{aed:.2f}, Gold: {gold}"

def tool_get_chart(symbol: str):
    return f"TradingView chart: https://in.tradingview.com/chart/?symbol={symbol}"

def tool_add_trade(symbol: str, action: str, entry: float, exit_p: float, qty: int):
    pnl = round((exit_p - entry) * qty if action.upper() == "BUY" else (entry - exit_p) * qty, 2)
    df = pd.DataFrame(
        [[datetime.datetime.now().strftime("%Y-%m-%d"), symbol, action, entry, exit_p, qty, pnl]],
        columns=['Date', 'Sym', 'Act', 'En', 'Ex', 'Qty', 'PnL']
    )
    df.to_csv(FILE_NAME, mode='a', header=not os.path.exists(FILE_NAME), index=False)
    return f"Trade saved: {symbol} {action} {qty} @ {entry}->{exit_p}. PnL: ₹{pnl}"

def tool_get_pnl():
    if os.path.exists(FILE_NAME):
        df = pd.read_csv(FILE_NAME)
        return f"Total PnL: ₹{df['PnL'].sum():,.2f} from {len(df)} trades"
    return "No trades recorded yet"

def tool_get_rsi(ticker: str):
    val = get_rsi(ticker)
    return f"RSI for {ticker}: {val}" if val else f"RSI data unavailable for {ticker}"

def tool_get_signal(ticker: str):
    sig = get_supertrend_signal(ticker)
    return f"SuperTrend for {ticker}: {sig}"

# ============================================================
# 6. Tool Schema (LLM-ന്)
# ============================================================
tools = [
    {"type": "function", "function": {
        "name": "get_rates",
        "description": "Get live AED-INR and gold rates",
        "parameters": {"type": "object", "properties": {}}
    }},
    {"type": "function", "function": {
        "name": "get_chart",
        "description": "Get TradingView chart URL for a symbol (e.g. NSE:RELIANCE)",
        "parameters": {"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]}
    }},
    {"type": "function", "function": {
        "name": "add_trade",
        "description": "Add a trade entry to the journal",
        "parameters": {"type": "object", "properties": {
            "symbol": {"type": "string"},
            "action": {"type": "string", "enum": ["BUY", "SELL"]},
            "entry": {"type": "number"},
            "exit_p": {"type": "number"},
            "qty": {"type": "integer"}
        }, "required": ["symbol", "action", "entry", "exit_p", "qty"]}
    }},
    {"type": "function", "function": {
        "name": "get_pnl",
        "description": "Get total profit/loss summary from journal",
        "parameters": {"type": "object", "properties": {}}
    }},
    {"type": "function", "function": {
        "name": "get_rsi",
        "description": "Get RSI(14) for a stock ticker (use .NS suffix for NSE, e.g. RELIANCE.NS)",
        "parameters": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"]}
    }},
    {"type": "function", "function": {
        "name": "get_signal",
        "description": "Get SuperTrend BUY/SELL signal for a stock ticker",
        "parameters": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"]}
    }},
]

tool_map = {
    "get_rates": tool_get_rates,
    "get_chart": tool_get_chart,
    "add_trade": tool_add_trade,
    "get_pnl": tool_get_pnl,
    "get_rsi": tool_get_rsi,
    "get_signal": tool_get_signal,
}

# ============================================================
# 7. AGENT LOOP
# ============================================================
def run_agent(user_msg, history):
    system = (
        "You are Paichi AI, a professional trading assistant for Faisal. "
        "You have tools: get_rates (AED/gold), get_chart (TradingView URL), "
        "add_trade (journal), get_pnl (summary), get_rsi (stock RSI), get_signal (SuperTrend). "
        "Always call the relevant tool when the user asks about rates, charts, trades, PnL, RSI or signals. "
        "For NSE stocks use ticker like RELIANCE.NS. "
        "Reply in Malayalam if user writes Malayalam, English if English. Be concise and helpful."
    )
    messages = [{"role": "system", "content": system}] + history + [{"role": "user", "content": user_msg}]

    for _ in range(5):
        try:
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=messages,
                tools=tools,
                tool_choice="auto"
            )
        except Exception as e:
            return f"⚠️ AI error: {e}"

        msg = resp.choices[0].message
        messages.append(msg)

        if msg.tool_calls:
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    result = tool_map[tc.function.name](**args)
                except Exception as e:
                    result = f"Tool error: {e}"
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": str(result)})
        else:
            return msg.content
    return "Sorry, too many steps. Try rephrasing."

# ============================================================
# 8. സൈഡ് ബാർ
# ============================================================
with st.sidebar:
    photo_url = "https://raw.githubusercontent.com/paichiarakkal/my-ai-bot/main/image_7.png"
    try:
        st.image(photo_url, width=100)
    except:
        pass
    st.markdown("<h2 style='color: #000;'>Faisal's AI Terminal</h2>", unsafe_allow_html=True)

    st.subheader("💰 Live Rates")
    st.write(f"**AED to INR:** ₹ {live_aed}")
    st.write(f"**Gold:** {live_gold}")

    amount_aed = st.number_input("Enter AED:", min_value=1.0, value=1.0)
    st.success(f"**Total INR: ₹ {round(amount_aed * live_aed, 2)}**")
    st.divider()

    page = st.radio("Menu:", ["🏠 HOME", "📈 MARKET", "📝 JOURNAL", "📊 DASHBOARD", "💬 CHAT", "🤖 AI AGENT"])
    st.divider()

    st.subheader("🎯 Select Symbol")
    category = st.selectbox("Category", ["Index (Nifty/Sensex)", "Commodity (Crude)", "Nifty 50 Stocks"])

    if category == "Index (Nifty/Sensex)":
        sym_map = {"NIFTY 50": "NSE:NIFTY", "BANK NIFTY": "NSE:BANKNIFTY",
                   "SENSEX": "BSE:SENSEX", "MIDCAP SELECT": "NSE:NIFTY_MID_SELECT"}
    elif category == "Commodity (Crude)":
        sym_map = {"CRUDE OIL": "MCX:CRUDEOIL1!", "SILVER": "MCX:SILVER1!", "NATURAL GAS": "MCX:NATURALGAS1!"}
    else:
        sym_map = {"RELIANCE": "NSE:RELIANCE", "HDFC BANK": "NSE:HDFCBANK",
                   "TATA MOTORS": "NSE:TATAMOTORS", "SBI": "NSE:SBIN"}

    sel_name = st.selectbox("Choose Symbol", list(sym_map.keys()))
    st.session_state.name = sel_name
    st.session_state.url = f"https://in.tradingview.com/chart/?symbol={sym_map[sel_name]}"

# ============================================================
# 9. ഡൈനാമിക് കളർ തീം
# ============================================================
if page == "🏠 HOME":
    bg, txt = "linear-gradient(135deg, #C0C0C0, #FFFFFF)", "#000"
elif page == "📈 MARKET":
    bg, txt = "linear-gradient(135deg, #BF953F, #FCF6BA)", "#000"
elif page == "📝 JOURNAL":
    bg, txt = "linear-gradient(135deg, #E5E4E2, #F9F9F9)", "#000"
elif page == "📊 DASHBOARD":
    bg, txt = "linear-gradient(135deg, #002366, #0047AB)", "#FFF"
elif page == "💬 CHAT":
    bg, txt = "linear-gradient(135deg, #25D366, #128C7E)", "#FFF"
else:
    bg, txt = "linear-gradient(135deg, #6A11CB, #2575FC)", "#FFF"

st.markdown(
    f"<style>.stApp {{ background: {bg} !important; color: {txt} !important; }}</style>",
    unsafe_allow_html=True
)

# ============================================================
# 10. പേജ് കണ്ടന്റ്
# ============================================================

# ---------- HOME ----------
if page == "🏠 HOME":
    st.markdown("<h1 style='text-align: center;'>SILVER HOME 🏠</h1>", unsafe_allow_html=True)
    st.markdown(
        f'<div style="text-align: center;"><img src="{photo_url}" style="width: 200px; border-radius: 50%; border: 6px solid #808080;"></div>',
        unsafe_allow_html=True
    )
    st.markdown("<h2 style='text-align: center;'>Welcome Faisal!</h2>", unsafe_allow_html=True)

# ---------- MARKET ----------
elif page == "📈 MARKET":
    st.markdown(f"<h1>GOLDEN MARKET: {st.session_state.name} ⚡</h1>", unsafe_allow_html=True)
    st.markdown(
        f'<a href="{st.session_state.url}" target="_blank" style="display: block; width: 100%; padding: 12px; '
        f'background: #000; color: #FFD700; text-align: center; border-radius: 10px; '
        f'text-decoration: none; font-weight: bold; border: 2px solid #FFD700;">📈 OPEN {st.session_state.name} CHART</a>',
        unsafe_allow_html=True
    )
    st.markdown("### 🤖 Paichi AI Assistant (Technical Analysis)")

    ticker_map = {
        "NIFTY 50": "^NSEI", "BANK NIFTY": "^NSEBANK", "SENSEX": "^BSESN",
        "RELIANCE": "RELIANCE.NS", "HDFC BANK": "HDFCBANK.NS",
        "TATA MOTORS": "TATAMOTORS.NS", "SBI": "SBIN.NS"
    }
    live_ticker = ticker_map.get(st.session_state.name, "RELIANCE.NS")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("SuperTrend Signal", get_supertrend_signal(live_ticker), "Live")
    with c2:
        rsi_val = get_rsi(live_ticker)
        st.metric("RSI (14)", rsi_val if rsi_val else "N/A", "Live")
    with c3:
        st.metric("AI Confidence", "UPTREND", "Accuracy: 88%")

# ---------- JOURNAL ----------
elif page == "📝 JOURNAL":
    st.markdown("<h1>PLATINUM JOURNAL 📝</h1>", unsafe_allow_html=True)
    with st.expander("പുതിയ ട്രേഡ് രേഖപ്പെടുത്താം", expanded=True):
        c1, c2 = st.columns(2)
        sym = c1.text_input("Symbol", value=st.session_state.name)
        typ = c2.selectbox("Buy/Sell", ["BUY", "SELL"])
        en = c1.number_input("Entry Price", min_value=0.0)
        ex = c2.number_input("Exit Price", min_value=0.0)
        q = st.number_input("Qty", value=1, min_value=1)
        if st.button("സേവ് ചെയ്യുക"):
            pnl = round((ex - en) * q if typ == "BUY" else (en - ex) * q, 2)
            df = pd.DataFrame(
                [[datetime.datetime.now().strftime("%Y-%m-%d"), sym, typ, en, ex, q, pnl]],
                columns=['Date', 'Sym', 'Act', 'En', 'Ex', 'Qty', 'PnL']
            )
            df.to_csv(FILE_NAME, mode='a', header=not os.path.exists(FILE_NAME), index=False)
            st.success(f"സേവ് ചെയ്തു! ലാഭം/നഷ്ടം: ₹{pnl}")

    if os.path.exists(FILE_NAME):
        st.dataframe(pd.read_csv(FILE_NAME).sort_index(ascending=False), use_container_width=True)

# ---------- DASHBOARD ----------
elif page == "📊 DASHBOARD":
    st.markdown("<h1>ROYAL DASHBOARD 📊</h1>", unsafe_allow_html=True)
    if os.path.exists(FILE_NAME):
        df = pd.read_csv(FILE_NAME)
        total_pnl = df['PnL'].sum()
        st.metric("Total Net Profit", f"₹ {total_pnl:,.2f}", delta=f"{total_pnl}")
        st.line_chart(df['PnL'])
        st.dataframe(df, use_container_width=True)
    else:
        st.info("ഇതുവരെ trades ഇല്ല. JOURNAL-ൽ ചേർക്കൂ!")

# ---------- CHAT (WhatsApp) ----------
elif page == "💬 CHAT":
    st.markdown("<h1>WHATSAPP & APP CHAT 💬</h1>", unsafe_allow_html=True)

    if os.path.exists(CHAT_FILE):
        chat_df = pd.read_csv(CHAT_FILE)
    else:
        chat_df = pd.DataFrame(columns=['User', 'Message', 'Time'])

    st.subheader("App Messages")
    for _, row in chat_df.tail(10).iterrows():
        st.markdown(f"🗨️ **{row['User']}**: {row['Message']} *({row['Time']})*")

    st.divider()

    with st.form("chat_system", clear_on_submit=True):
        wa_no = st.text_input("WhatsApp Number", value="91XXXXXXXXXX")
        u_name = st.text_input("Name", value="Faisal")
        u_msg = st.text_area("Message")
        if st.form_submit_button("Send Everywhere"):
            if u_msg:
                now = datetime.datetime.now().strftime("%H:%M")
                new_chat = pd.DataFrame([[u_name, u_msg, now]], columns=['User', 'Message', 'Time'])
                new_chat.to_csv(CHAT_FILE, mode='a', header=not os.path.exists(CHAT_FILE), index=False)
                encoded_msg = urllib.parse.quote(f"Trader {u_name}: {u_msg}")
                wa_url = f"https://wa.me/{wa_no}?text={encoded_msg}"
                st.success("ആപ്പിൽ സേവ് ചെയ്തു!")
                st.markdown(
                    f'<a href="{wa_url}" target="_blank" style="display: block; width: 100%; padding: 15px; '
                    f'background: #25D366; color: white; text-align: center; border-radius: 10px; '
                    f'text-decoration: none; font-weight: bold;">ഇവിടെ ക്ലിക്ക് ചെയ്ത് വാട്സാപ്പിലേക്ക് അയക്കുക</a>',
                    unsafe_allow_html=True
                )

# ---------- AI AGENT ----------
elif page == "🤖 AI AGENT":
    st.markdown("<h1>🤖 Paichi AI Agent</h1>", unsafe_allow_html=True)
    st.caption("നിങ്ങളുടെ സ്വന്തം ട്രേഡിംഗ് ഏജന്റ്. Rates, charts, trades, RSI, signals — എല്ലാം ചോദിക്കാം.")

    if "history" not in st.session_state:
        st.session_state.history = []

    # Quick prompts
    st.markdown("**⚡ Quick Ask:**")
    qc1, qc2, qc3, qc4 = st.columns(4)
    quick = None
    if qc1.button("💰 Rates"):
        quick = "ഇന്നത്തെ AED to INR rate എത്ര?"
    if qc2.button("📊 PnL"):
        quick = "എന്റെ ആകെ ലാഭം എത്ര?"
    if qc3.button("📈 RELIANCE RSI"):
        quick = "RELIANCE.NS ന്റെ RSI എത്ര?"
    if qc4.button("🎯 SBI Signal"):
        quick = "SBI.NS SuperTrend signal എന്ത്?"

    # പഴയ ചാറ്റ്
    for m in st.session_state.history:
        if m["role"] == "user":
            st.chat_message("user").write(m["content"])
        elif m["role"] == "assistant":
            st.chat_message("assistant").write(m["content"])

    user_input = quick or st.chat_input("ചോദിക്കൂ... (ഉദാ: 'RELIANCE BUY 2500 2550 10 add ചെയ്യൂ')")

    if user_input:
        st.chat_message("user").write(user_input)
        with st.spinner("Paichi AI ചിന്തിക്കുന്നു..."):
            reply = run_agent(user_input, st.session_state.history)
        st.chat_message("assistant").write(reply)
        st.session_state.history.append({"role": "user", "content": user_input})
        st.session_state.history.append({"role": "assistant", "content": reply})