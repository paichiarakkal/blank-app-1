import streamlit as st
import pandas as pd
import requests
from datetime import datetime
import random
import plotly.express as px
from streamlit_mic_recorder import speech_to_text
import io

# 1. ലിങ്കുകളും ലോഗിൻ വിവരങ്ങളും
CSV_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRccfZch3jSdHqrScpqsR_j3FSd70NbELC1j6_nPi-MQXdrhVr3BPcKoI1nub4mQql727pQRPWYk9C-/pub?gid=1583146028&single=true&output=csv"
FORM_API = "https://docs.google.com/forms/d/e/1FAIpQLSfLySolQSiRXV0wELNPhUBlKJh77RnJKWc2-uqAM0TPNG3Q5A/formResponse"
USERS = {"faisal": "faisal123", "admin": "paichi786"}

st.set_page_config(page_title="PAICHI Home Finance v26.8", layout="wide")

# സ്റ്റേറ്റ് മാനേജ്‌മെന്റ്
if 'app_logs' not in st.session_state: st.session_state.app_logs = []
if 'auth' not in st.session_state: st.session_state.auth = False

def add_log(msg):
    now = datetime.now().strftime("%H:%M:%S")
    st.session_state.app_logs.insert(0, f"[{now}] {msg}")

# CSS - ഗോൾഡൻ തീം
st.markdown("""
    <style>
    .stApp { background: linear-gradient(135deg, #BF953F, #FCF6BA, #AA771C); color: #000; }
    .balance-box { background: #000; color: #00FF00; padding: 25px; border-radius: 15px; text-align: center; font-size: 30px; font-weight: bold; border: 3px solid #FFD700; margin-bottom: 20px; }
    .ai-box { background: rgba(0,0,0,0.85); color: #FFD700; padding: 20px; border-radius: 15px; border-left: 8px solid #FFD700; margin-bottom: 20px; font-weight: bold; }
    .log-container { background: #f0f2f6; padding: 10px; border-radius: 5px; height: 150px; overflow-y:auto; font-family:monospace; font-size: 11px; color: #333; }
    h1, h2, h3, label, p { color: black !important; font-weight: bold !important; }
    .stDataFrame { background: white; border-radius: 10px; }
    </style>
    """, unsafe_allow_html=True)

# --- 🔐 LOGIN SECTION ---
if not st.session_state.auth:
    st.title("🔐 PAICHI FINANCE LOGIN")
    c1, c2, c3 = st.columns([1,2,1])
    with c2:
        u = st.text_input("Username").lower()
        p = st.text_input("Password", type="password")
        if st.button("LOGIN"):
            if USERS.get(u) == p:
                st.session_state.auth, st.session_state.user = True, u.capitalize()
                add_log(f"Login success: {u}")
                st.rerun()
            else:
                st.error("Access Denied!")
                add_log(f"Failed login attempt: {u}")
else:
    @st.cache_data(ttl=1)
    def load_data():
        try:
            df = pd.read_csv(f"{CSV_URL}&r={random.randint(1,9999)}")
            df.columns = df.columns.str.strip()
            # കോളം ടൈപ്പ് ശരിയാക്കുന്നു
            for c in ['Debit', 'Credit']:
                if c in df.columns:
                    df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0)
            return df
        except Exception as e:
            st.error(f"Error loading data: {e}")
            return None

    df = load_data()
    st.sidebar.title(f"👤 {st.session_state.user}")
    page = st.sidebar.radio("Menu", ["🏠 Home Dashboard", "💰 Add Entry", "🤝 Debt Tracker", "📄 View Sheet Copy", "📊 Expense Report"])
    
    if st.sidebar.button("Log Out"): 
        st.session_state.auth = False
        st.rerun()

    # --- 🏠 HOME DASHBOARD ---
    if page == "🏠 Home Dashboard":
        st.title(f"Welcome, {st.session_state.user}!")
        if df is not None:
            total_credit = df['Credit'].sum() if 'Credit' in df.columns else 0
            total_debit = df['Debit'].sum() if 'Debit' in df.columns else 0
            balance = total_credit - total_debit
            
            st.markdown(f'<div class="balance-box">ബാക്കി തുക: ₹{balance:,.2f}</div>', unsafe_allow_html=True)
            
            st.subheader("🤖 AI Advisor Insights")
            st.markdown('<div class="ai-box">', unsafe_allow_html=True)
            ratio = (total_debit / total_credit * 100) if total_credit > 0 else 0
            if ratio > 80:
                st.write("⚠️ ഫൈസൽ, ഈ മാസത്തെ ചിലവ് വളരെ കൂടുതലാണ്. അത്യാവശ്യമല്ലാത്ത കാര്യങ്ങൾക്കായി പണം ചിലവാക്കുന്നത് നിയന്ത്രിക്കുക.")
            elif ratio < 40 and total_credit > 0:
                st.write("✅ മികച്ച സമ്പാദ്യശീലം! പണം ശരിയായ രീതിയിൽ കൈകാര്യം ചെയ്യാൻ നിങ്ങൾക്ക് സാധിക്കുന്നുണ്ട്.")
            else:
                st.write("📊 നിങ്ങളുടെ ഫിനാൻഷ്യൽ സ്റ്റാറ്റസ് ഇപ്പോൾ നോർമൽ ആണ്. ഇതേപോലെ തുടരുക.")
            st.markdown('</div>', unsafe_allow_html=True)

    # --- 💰 ADD ENTRY ---
    elif page == "💰 Add Entry":
        st.title("New Expense/Income")
        v = speech_to_text(language='ml', key='voice_input')
        with st.form("main_entry", clear_on_submit=True):
            it = st.text_input("Item Description (വിവരണം)", value=v if v else "")
            am = st.number_input("Amount (തുക)", value=None, step=1.0)
            ty = st.radio("Type", ["Debit (ചിലവ്)", "Credit (വരുമാനം)"], horizontal=True)
            if st.form_submit_button("SAVE DATA"):
                if it and am:
                    d, c = (am, 0) if "Debit" in ty else (0, am)
                    payload = {
                        "entry.1044099436": datetime.now().strftime("%Y-%m-%d"), 
                        "entry.2013476337": f"[{st.session_state.user}] {it}", 
                        "entry.1460982454": d, 
                        "entry.1221658767": c
                    }
                    try:
                        requests.post(FORM_API, data=payload)
                        add_log(f"Added Entry: {it} (₹{am})")
                        st.success("വിജയകരമായി സേവ് ചെയ്തു! ✅")
                        st.cache_data.clear()
                    except:
                        st.error("സേവ് ചെയ്യുന്നതിൽ പിശക് സംഭവിച്ചു!")

    # --- 🤝 DEBT TRACKER ---
    elif page == "🤝 Debt Tracker":
        st.title("Debt Management")
        with st.form("debt_f", clear_on_submit=True):
            n = st.text_input("ആളുടെ പേര്")
            a = st.number_input("തുക", value=None)
            t = st.selectbox("വിഭാഗം", ["Borrowed (വാങ്ങി)", "Lent (കൊടുത്തു)"])
            if st.form_submit_button("SAVE DEBT"):
                if n and a:
                    desc = f"DEBT: {t} - {n}"
                    d, c = (0, a) if "Borrowed" in t else (a, 0)
                    payload = {
                        "entry.1044099436": datetime.now().strftime("%Y-%m-%d"), 
                        "entry.2013476337": f"[{st.session_state.user}] {desc}", 
                        "entry.1460982454": d, 
                        "entry.1221658767": c
                    }
                    requests.post(FORM_API, data=payload)
                    add_log(f"Debt Recorded: {n} (₹{a})")
                    st.success("കടം വിവരങ്ങൾ രേഖപ്പെടുത്തി! ✅")
                    st.cache_data.clear()

    # --- 📄 VIEW SHEET COPY ---
    elif page == "📄 View Sheet Copy":
        st.title("Google Sheet Records")
        if df is not None:
            # പുതിയ എൻട്രികൾ മുകളിൽ കാണാൻ iloc[::-1] ഉപയോഗിച്ചു
            st.dataframe(df.iloc[::-1].head(50), use_container_width=True)
            
            buf = io.BytesIO()
            with pd.ExcelWriter(buf, engine='xlsxwriter') as wr: df.to_excel(wr, index=False)
            st.download_button("📥 Download Full Excel", buf.getvalue(), "Finance_History.xlsx")

    # --- 📊 EXPENSE REPORT ---
    elif page == "📊 Expense Report":
        st.title("Analysis Chart")
        if df is not None:
            sdf = df[df['Debit'] > 0].groupby('Item')['Debit'].sum().reset_index()
            if not sdf.empty:
                fig = px.pie(sdf, values='Debit', names='Item', hole=0.4, title="Expense Distribution")
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("ചിലവുകൾ ഒന്നും തന്നെ രേഖപ്പെടുത്തിയിട്ടില്ല.")

    # --- 📜 LOGS (SideBar) ---
    st.sidebar.markdown("---")
    st.sidebar.subheader("📜 Activity Logs")
    st.sidebar.markdown(f'<div class="log-container">{"<br>".join(st.session_state.app_logs)}</div>', unsafe_allow_html=True)