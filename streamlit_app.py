import streamlit as st
import pandas as pd
import requests
from datetime import datetime
import random
import plotly.express as px

# --- CONFIG & SETTINGS ---
# 1. ഫിനാൻസ് ഷീറ്റ് വിവരങ്ങൾ (നിങ്ങളുടെ പഴയത്)
CSV_URL = "നിങ്ങളുടെ_പുതിയ_ഫിനാൻസ്_ഷീറ്റ്_CSV_ലിങ്ക്"
FORM_API = "നിങ്ങളുടെ_പുതിയ_ഫിനാൻസ്_ഫോം_API_ലിങ്ക്"

# 2. സ്റ്റോക്ക് ഷീറ്റ് വിവരങ്ങൾ (പുതിയത്)
STOCK_CSV_URL = "നിങ്ങളുടെ_സ്റ്റോക്ക്_ഷീറ്റ്_CSV_ലിങ്ക്"
STOCK_FORM_API = "നിങ്ങളുടെ_സ്റ്റോക്ക്_ഫോം_API_ലിങ്ക്"

USER_PINS = {
    "admin": "1234",
    "shop1": "1111"
}

# --- STREAMLIT UI SETUP ---
st.set_page_config(page_title="PAICHI BUSINESS", layout="wide")

if 'auth' not in st.session_state: st.session_state.auth, st.session_state.user = False, ""

# --- HELPER FUNCTIONS ---
@st.cache_data(ttl=10)
def load_finance_data():
    try:
        df = pd.read_csv(f"{CSV_URL}&r={random.randint(1,999)}")
        df.columns = df.columns.str.strip()
        df['Debit'] = pd.to_numeric(df['Debit'], errors='coerce').fillna(0)
        df['Credit'] = pd.to_numeric(df['Credit'], errors='coerce').fillna(0)
        return df
    except: 
        # ഡെമോ ഡാറ്റ
        data = {
            'Shop Name': ['Shop 1', 'Shop 2', 'Shop 1'], 
            'Item': ['Sales', 'Rent', 'Staff Salary'], 
            'Debit': [0, 5000, 2500], 
            'Credit': [1500, 0, 0]
        }
        return pd.DataFrame(data)

@st.cache_data(ttl=10)
def load_stock_data():
    try:
        df = pd.read_csv(f"{STOCK_CSV_URL}&r={random.randint(1,999)}")
        df.columns = df.columns.str.strip()
        df['Quantity'] = pd.to_numeric(df['Quantity'], errors='coerce').fillna(0)
        return df
    except:
        data = {'Item': ['Sugar', 'Milk', 'Tea Powder'], 'Quantity': [50, 20, 10], 'Type': ['Stock In', 'Stock In', 'Stock In']}
        return pd.DataFrame(data)

# --- 🔒 LOGIN SCREEN ---
if not st.session_state.auth:
    st.markdown('<div style="max-width:400px; margin:auto; margin-top:100px; background:rgba(0,0,0,0.8); padding:30px; border-radius:20px;">', unsafe_allow_html=True)
    st.subheader("🔐 PAICHI BUSINESS LOGIN")
    u = st.selectbox("👤 Select Role", ["admin", "shop1"]).lower()
    pin = st.text_input("🔑 Enter PIN", type="password", max_chars=4)
    if st.button("LOGIN"):
        if USER_PINS.get(u) == pin:
            st.session_state.auth, st.session_state.user = True, u
            st.rerun()
        else: 
            st.error("❌ Incorrect PIN!")
    st.markdown('</div>', unsafe_allow_html=True)

else:
    # മെനു ഓപ്ഷനുകൾ
    menu = ["📊 Dashboard", "💰 Add Finance Entry", "📦 Stock Management", "👨‍💼 Staff Salary"]
    page = st.sidebar.radio("Menu", menu)
    
    st.sidebar.title(f"👋 Welcome, {st.session_state.user.capitalize()}")
    if st.sidebar.button("Logout"):
        st.session_state.auth = False
        st.rerun()

    # --- 1. DASHBOARD ---
    if page == "📊 Dashboard":
        df = load_finance_data()
        t_in, t_out = df['Credit'].sum(), df['Debit'].sum()
        bal = t_in - t_out
        
        st.markdown(f'<div style="background:rgba(0,0,0,0.7); padding:25px; border-left:10px solid #00BFFF; text-align:center; margin-bottom:25px;"><span style="font-size:20px; color:#00BFFF;">Total Business Balance</span><br><span style="font-size:40px; color:#FFF;">₹{bal:,.2f}</span></div>', unsafe_allow_html=True)
        st.title("📊 Admin Dashboard")
        
        if not df.empty:
            shop_data = df.groupby('Shop Name')[['Credit', 'Debit']].sum().reset_index()
            fig = px.bar(shop_data, x='Shop Name', y=['Credit', 'Debit'], barmode='group', title="Shop-wise Performance")
            st.plotly_chart(fig, use_container_width=True)

    # --- 2. ADD FINANCE ENTRY ---
    elif page == "💰 Add Finance Entry":
        st.title("💰 Finance Entry")
        with st.form("finance_form", clear_on_submit=True):
            shop = st.selectbox("Select Shop", ["Shop 1", "Shop 2"])
            it = st.text_input("Description")
            am_str = st.text_input("Amount")
            ty = st.radio("Type", ["Debit (Expense)", "Credit (Sales)"], horizontal=True)
            
            if st.form_submit_button("SAVE ENTRY"):
                try:
                    am = float(am_str.strip().replace(',', ''))
                    payload = {
                        "entry.1044099436": datetime.now().strftime("%Y-%m-%d"), 
                        "entry.2013476337": f"[{shop}] {it}", 
                        "entry.1460982454": am if "Debit" in ty else 0, 
                        "entry.1221658767": 0 if "Debit" in ty else am
                    }
                    requests.post(FORM_API, data=payload, timeout=10)
                    st.success("Saved to Finance Sheet! ✅")
                except: 
                    st.error("Error! Valid amount required.")

    # --- 3. STOCK MANAGEMENT ---
    elif page == "📦 Stock Management":
        st.title("📦 Stock & Inventory Management")
        stock_df = load_stock_data()
        
        tab1, tab2 = st.tabs(["📊 Current Stock", "➕ Add Stock Entry"])
        
        with tab1:
            st.subheader("നിലവിലുള്ള സ്റ്റോക്ക്")
            if not stock_df.empty:
                stock_summary = stock_df.copy()
                stock_summary['Stock_In'] = stock_summary.apply(lambda x: x['Quantity'] if x['Type'] == 'Stock In' else 0, axis=1)
                stock_summary['Stock_Out'] = stock_summary.apply(lambda x: x['Quantity'] if x['Type'] == 'Stock Out' else 0, axis=1)
                
                final_stock = stock_summary.groupby('Item')[['Stock_In', 'Stock_Out']].sum().reset_index()
                final_stock['Available Stock'] = final_stock['Stock_In'] - final_stock['Stock_Out']
                
                st.dataframe(final_stock[['Item', 'Available Stock']], use_container_width=True)
            else:
                st.info("സ്റ്റോക്ക് വിവരങ്ങൾ ലഭ്യമല്ല.")

        with tab2:
            st.subheader("പുതിയ സ്റ്റോക്ക് ചേർക്കുക")
            with st.form("stock_form", clear_on_submit=True):
                item_name = st.text_input("സാധനത്തിന്റെ പേര് (Item Name)")
                qty = st.number_input("അളവ് (Quantity)", min_value=1.0)
                stock_type = st.radio("തരം", ["Stock In (വരവ്)", "Stock Out (ഉപയോഗം/വിൽപ്പന)"], horizontal=True)
                
                if st.form_submit_button("SAVE STOCK ENTRY"):
                    payload = {
                        "entry.1044099436": datetime.now().strftime("%Y-%m-%d"), 
                        "entry.2013476337": item_name, 
                        "entry.1460982454": qty, 
                        "entry.1221658767": "Stock In" if "In" in stock_type else "Stock Out"
                    }
                    requests.post(STOCK_FORM_API, data=payload, timeout=10)
                    st.success("Stock Updated! ✅")

    # --- 4. STAFF SALARY (പുതിയ പേജ്) ---
    elif page == "👨‍💼 Staff Salary":
        st.title("👨‍💼 Staff Salary Management")
        st.write("ഇവിടെ നിങ്ങളുടെ ജീവനക്കാർക്ക് ശമ്പളം നൽകാം. ഇത് Finance ഷീറ്റിലേക്ക് ഒരു ചെലവായി (Expense) ചേർക്കപ്പെടും.")
        
        with st.form("salary_form", clear_on_submit=True):
            shop = st.selectbox("Select Shop", ["Shop 1", "Shop 2"])
            employee_name = st.text_input("Employee Name")
            salary_amount = st.number_input("Salary Amount", min_value=1.0)
            salary_month = st.selectbox("Month", ["November 2026", "October 2026", "December 2026"])
            
            if st.form_submit_button("PAY SALARY"):
                # Finance ഫോമിലേക്ക് Debit ആയി അയക്കുന്നു
                payload = {
                    "entry.1044099436": datetime.now().strftime("%Y-%m-%d"), 
                    "entry.2013476337": f"[{shop}] Salary: {employee_name} ({salary_month})", 
                    "entry.1460982454": salary_amount, # Debit (Expense)
                    "entry.1221658767": 0 # Credit
                }
                requests.post(FORM_API, data=payload, timeout=10)
                st.success(f"✅ {employee_name}-ന്റെ ശമ്പളം വിജയകരമായി നൽകി!")