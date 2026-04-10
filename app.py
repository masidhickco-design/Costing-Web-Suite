import streamlit as st
import pandas as pd
import sqlite3
import json
from fpdf import FPDF
from datetime import datetime
import io

# Professional Charting
try:
    import plotly.express as px
    import plotly.graph_objects as go
except ImportError:
    st.error("Please install plotly: pip install plotly")

# --- 1. DATABASE & MIGRATION LOGIC ---
DB_PATH = 'LFE_Costing_Data.db'
st.set_page_config(page_title="LFE Enterprise Costing Suite", layout="wide", page_icon="🏢")

def get_db_connection():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

@st.cache_resource
def init_db():
    with get_db_connection() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS companies (id INTEGER PRIMARY KEY, name TEXT, address TEXT, gstin TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS product_master (id INTEGER PRIMARY KEY, company_id INTEGER, p_code TEXT, p_name TEXT, p_variety TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS monthly_overheads (id INTEGER PRIMARY KEY, company_id INTEGER, month_year TEXT, total_budgeted_oh REAL, UNIQUE(company_id, month_year))")
        conn.execute("""CREATE TABLE IF NOT EXISTS costing_records (
            id INTEGER PRIMARY KEY, company_id INTEGER, product_id INTEGER, product_name TEXT, 
            unit TEXT, rm_qty REAL, rm_cost REAL, normal_loss REAL, freight REAL, 
            packing_details_json TEXT, oh_type TEXT, oh_val REAL, mrp REAL, 
            dealer_disc REAL, chain_store_disc REAL, gst_rate REAL, 
            cust_name TEXT, order_no TEXT, sales_qty REAL, 
            prepared_by TEXT, approved_by TEXT, timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)""")
        
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(costing_records)")
        cols = [c[1] for c in cursor.fetchall()]
        for col in ['chain_store_disc', 'prepared_by', 'approved_by']:
            if col not in cols:
                conn.execute(f"ALTER TABLE costing_records ADD COLUMN {col} {'REAL DEFAULT 0.0' if 'disc' in col else 'TEXT'}")

init_db()

# --- 2. AUTHENTICATION ---
if 'auth_co' not in st.session_state:
    st.session_state.auth_co = None

if not st.session_state.auth_co:
    st.title("🛡️ LFE Enterprise Access")
    with get_db_connection() as conn:
        cos = pd.read_sql("SELECT * FROM companies", conn)
    
    t_log, t_reg = st.tabs(["🔒 Business Login", "📋 Register New Unit"])
    with t_log:
        sel = st.selectbox("Select Business Entity", [""] + cos['name'].tolist())
        if st.button("Enter Suite") and sel:
            st.session_state.auth_co = cos[cos['name'] == sel].iloc[0].to_dict()
            st.rerun()
    with t_reg:
        with st.form("reg"):
            n, a, g = st.text_input("Name"), st.text_area("Address"), st.text_input("GSTIN")
            if st.form_submit_button("Register"):
                with get_db_connection() as conn:
                    conn.execute("INSERT INTO companies (name, address, gstin) VALUES (?,?,?)", (n, a, g))
                st.success("Unit Registered Successfully!")
    st.stop()

co = st.session_state.auth_co

# --- 3. GLOBAL DATA ENGINE ---
m_curr = datetime.now().strftime("%Y-%m")
with get_db_connection() as conn:
    df_raw = pd.read_sql(f"SELECT * FROM costing_records WHERE company_id={co['id']}", conn)
    df_oh = pd.read_sql(f"SELECT * FROM monthly_overheads WHERE company_id={co['id']} ORDER BY month_year DESC", conn)
    
    if not df_raw.empty:
        df_raw['timestamp'] = pd.to_datetime(df_raw['timestamp'])
        df_raw['net_real'] = ((df_raw['mrp'] * (1 - (df_raw['dealer_disc'] + df_raw['chain_store_disc'].fillna(0))/100))) / (1 + df_raw['gst_rate'] / 100)
        df_raw['abs_val'] = df_raw.apply(lambda r: r['oh_val'] * r['sales_qty'] if r['oh_type'] == "Per Unit" else (r['oh_val']/100 * r['net_real']) * r['sales_qty'], axis=1)
        curr_abs_total = df_raw[df_raw['timestamp'].dt.strftime('%Y-%m') == m_curr]['abs_val'].sum()
    else:
        curr_abs_total = 0.0
    
    target_budget = df_oh[df_oh['month_year'] == m_curr]['total_budgeted_oh'].sum() if not df_oh.empty else 0.0

# --- 4. NAVIGATION ---
st.sidebar.title(f"🏢 {co['name']}")
menu = st.sidebar.radio("Navigation Menu", [
    "🏠 Home Dashboard", 
    "📦 Product Master", 
    "💰 Overhead Ledger", 
    "📝 Cost Sheet Creator", 
    "🗂️ Records & Print", 
    "📊 Advanced Analytics",
    "⚙️ Business Settings"
])

# (Sections Home Dashboard, Product Master, Overhead Ledger, Cost Sheet Creator remain exactly as before)
if menu == "🏠 Home Dashboard":
    st.header("Executive Summary")
    st.markdown(f"""
        <div style="background: linear-gradient(135deg, #1e3a8a 0%, #3b82f6 100%); padding: 30px; border-radius: 15px; color: white; margin-bottom: 25px;">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <div><h1 style='color:white; margin:0;'>₹{ (df_raw['net_real'] * df_raw['sales_qty']).sum() if not df_raw.empty else 0:,.2f}</h1><p>Total Net Realization</p></div>
                <div style='text-align:right;'><h2 style='color:white; margin:0;'>{df_raw['sales_qty'].sum() if not df_raw.empty else 0:,.0f}</h2><p>Total Units Sold</p></div>
            </div>
            <hr style='opacity:0.3;'>
            <div style="display: flex; justify-content: space-around; text-align: center;">
                <div><b>₹{target_budget:,.2f}</b><br><small>Monthly Budget</small></div>
                <div><b>₹{curr_abs_total:,.2f}</b><br><small>Current Absorption</small></div>
                <div><b style='color:#fbbf24;'>₹{max(0, target_budget - curr_abs_total):,.2f}</b><br><small>Absorption Gap</small></div>
            </div>
        </div>
    """, unsafe_allow_html=True)
    if not df_raw.empty:
        c1, c2 = st.columns(2)
        with c1:
            fig1 = px.bar(df_raw, x='product_name', y='sales_qty', title="Volume Distribution", color='product_name', color_discrete_sequence=px.colors.qualitative.Bold)
            st.plotly_chart(fig1, use_container_width=True)
        with c2:
            fig2 = px.scatter(df_raw, x='mrp', y='net_real', size='sales_qty', color='product_name', title="MRP vs Realization")
            st.plotly_chart(fig2, use_container_width=True)

elif menu == "📦 Product Master":
    st.header("Global Product Catalog")
    with st.form("p_master"):
        c1, c2, c3 = st.columns(3)
        code, name, var = c1.text_input("Product Code"), c2.text_input("Name"), c3.text_input("Variety/Size")
        if st.form_submit_button("Add Product"):
            with get_db_connection() as conn:
                conn.execute("INSERT INTO product_master (company_id, p_code, p_name, p_variety) VALUES (?,?,?,?)", (co['id'], code, name, var))
            st.rerun()
    with get_db_connection() as conn:
        plist = pd.read_sql(f"SELECT * FROM product_master WHERE company_id={co['id']}", conn)
    for _, r in plist.iterrows():
        col1, col2 = st.columns([6,1])
        col1.markdown(f"**{r['p_code']}** — {r['p_name']} ({r['p_variety']})")
        if col2.button("🗑️ Delete", key=f"p_{r['id']}"):
            with get_db_connection() as conn:
                conn.execute("DELETE FROM product_master WHERE id=?", (int(r['id']),))
            st.rerun()

elif menu == "💰 Overhead Ledger":
    st.header("Month-wise Overhead Budgeting")
    with st.form("oh_entry"):
        c1, c2 = st.columns(2)
        m_val = c1.date_input("Select Month", value=datetime.now()).strftime("%Y-%m")
        b_val = c2.number_input("Budgeted Overhead Value (₹)", min_value=0.0)
        if st.form_submit_button("Record Monthly Budget"):
            with get_db_connection() as conn:
                conn.execute("INSERT OR REPLACE INTO monthly_overheads (company_id, month_year, total_budgeted_oh) VALUES (?,?,?)", (co['id'], m_val, b_val))
            st.rerun()
    st.subheader("Overhead History")
    for _, r in df_oh.iterrows():
        col1, col2, col3 = st.columns([3,3,1])
        col1.write(f"📅 **{r['month_year']}**")
        col2.write(f"Budget: **₹{r['total_budgeted_oh']:,.2f}**")
        if col3.button("🗑️", key=f"oh_{r['id']}"):
            with get_db_connection() as conn:
                conn.execute("DELETE FROM monthly_overheads WHERE id=?", (int(r['id']),))
            st.rerun()

elif menu == "📝 Cost Sheet Creator":
    st.header("Dynamic Costing Input")
    with get_db_connection() as conn:
        prods = pd.read_sql(f"SELECT * FROM product_master WHERE company_id={co['id']}", conn)
    if prods.empty:
        st.warning("Add products in Product Master first.")
    else:
        with st.form("main_costing"):
            p_list = prods.apply(lambda x: f"{x['p_name']} ({x['p_variety']})", axis=1).tolist()
            p_sel = st.selectbox("Select Product", p_list)
            c1, c2, c3 = st.columns(3)
            cust, ono, sqty = c1.text_input("Customer/Store"), c2.text_input("Order No"), c3.number_input("Order Qty", min_value=1.0)
            cc1, cc2, cc3, cc4 = st.columns(4)
            rm_q, rm_c, loss, fr_c = cc1.number_input("RM Qty/Unit"), cc2.number_input("RM Rate"), cc3.number_input("Loss %"), cc4.number_input("Freight/Unit")
            pk_list = []
            pk_cols = st.columns(5)
            pk_names = ["Jar/Bottle", "Cap", "Label", "Carton", "Shrink/Other"]
            for i in range(5):
                with pk_cols[i]:
                    n = st.text_input(f"Item {i+1}", value=pk_names[i], key=f"n{i}")
                    v = st.number_input(f"Rate", key=f"v{i}")
                    pk_list.append({"item": n, "cost": v})
            p1, p2, p3, p4 = st.columns(4)
            mrp, d_disc, c_disc, gst = p1.number_input("MRP"), p2.number_input("Dealer Disc %"), p3.number_input("Chain Store Disc %"), p4.number_input("GST %")
            oh_t = st.selectbox("Overhead Allocation", ["Per Unit", "% on Net Sales Realization"])
            oh_v = st.number_input("Value")
            prep, appr = st.text_input("Prepared By"), st.text_input("Approved By")
            if st.form_submit_button("💾 Save Cost Sheet"):
                with get_db_connection() as conn:
                    conn.execute("""INSERT INTO costing_records (company_id, product_id, product_name, rm_qty, rm_cost, normal_loss, freight, packing_details_json, oh_type, oh_val, mrp, dealer_disc, chain_store_disc, gst_rate, cust_name, order_no, sales_qty, prepared_by, approved_by) 
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (co['id'], int(prods.iloc[p_list.index(p_sel)]['id']), p_sel, rm_q, rm_c, loss, fr_c, json.dumps(pk_list), oh_t, oh_v, mrp, d_disc, c_disc, gst, cust, ono, sqty, prep, appr))
                st.rerun()

# --- MODIFIED: RECORDS & PRINT (Includes Overhead Indications) ---
elif menu == "🗂️ Records & Print":
    st.header("Transaction History")
    if df_raw.empty:
        st.info("No records found.")
    else:
        for _, r in df_raw.iterrows():
            with st.expander(f"📄 {r['order_no']} | {r['cust_name']} | {r['product_name']}"):
                qty = r['sales_qty']
                rm_eff = (r['rm_qty'] * r['rm_cost']) / (1 - r['normal_loss']/100) if r['normal_loss'] < 100 else (r['rm_qty'] * r['rm_cost'])
                pk_data = json.loads(r['packing_details_json'])
                sum_pk = sum(i['cost'] for i in pk_data)
                net_real = ((r['mrp'] * (1 - (r['dealer_disc'] + r['chain_store_disc'])/100))) / (1 + r['gst_rate'] / 100)
                
                # Absorption Indication for THIS specific sheet
                abs_this_sheet = r['oh_val'] * qty if r['oh_type'] == "Per Unit" else (r['oh_val']/100 * net_real) * qty
                balance_to_absorb = max(0, target_budget - curr_abs_total)

                # UI Indicators
                ind_col1, ind_col2 = st.columns(2)
                ind_col1.metric("Overhead Absorbed (This Order)", f"₹{abs_this_sheet:,.2f}")
                ind_col2.metric("Remaining Monthly Balance", f"₹{balance_to_absorb:,.2f}", delta_color="inverse")

                landed = rm_eff + r['freight'] + sum_pk + (abs_this_sheet / qty)

                if st.button("Generate Pro PDF", key=f"pdf_{r['id']}"):
                    pdf = FPDF()
                    pdf.add_page()
                    pdf.set_font("Arial", 'B', 16); pdf.cell(0, 10, "LFE PRODUCT COST SHEET", ln=True, align='C')
                    pdf.set_font("Arial", 'B', 11); pdf.cell(0, 6, co['name'], ln=True, align='C')
                    pdf.set_font("Arial", '', 8); pdf.multi_cell(0, 4, co['address'], align='C'); pdf.ln(5)

                    pdf.set_fill_color(240, 240, 240); pdf.set_font("Arial", 'B', 9)
                    pdf.cell(95, 7, f" Product: {r['product_name']}", 1, 0, 'L', True); pdf.cell(95, 7, f" Order Qty: {qty} Nos", 1, 1, 'L', True)
                    pdf.cell(95, 7, f" Customer: {r['cust_name']}", 1, 0, 'L'); pdf.cell(95, 7, f" Order No: {r['order_no']}", 1, 1, 'L'); pdf.ln(4)

                    pdf.set_fill_color(230, 230, 230)
                    pdf.cell(100, 7, " Description", 1, 0, 'L', True); pdf.cell(45, 7, " Rate/Unit", 1, 0, 'R', True); pdf.cell(45, 7, " Total", 1, 1, 'R', True)

                    pdf.set_font("Arial", '', 9)
                    pdf.cell(100, 6, " RM (Effective)", 1); pdf.cell(45, 6, f"{rm_eff:.2f}", 1, 0, 'R'); pdf.cell(45, 6, f"{rm_eff*qty:.2f}", 1, 1, 'R')
                    pdf.cell(100, 6, " Freight", 1); pdf.cell(45, 6, f"{r['freight']:.2f}", 1, 0, 'R'); pdf.cell(45, 6, f"{r['freight']*qty:.2f}", 1, 1, 'R')
                    for p in pk_data:
                        if p['cost'] > 0:
                            pdf.cell(100, 6, f" Packing: {p['item']}", 1); pdf.cell(45, 6, f"{p['cost']:.2f}", 1, 0, 'R'); pdf.cell(45, 6, f"{p['cost']*qty:.2f}", 1, 1, 'R')

                    pdf.set_font("Arial", 'B', 9)
                    pdf.cell(100, 7, " Overheads Absorbed", 1); pdf.cell(45, 7, f"{(abs_this_sheet/qty):.2f}", 1, 0, 'R'); pdf.cell(45, 7, f"{abs_this_sheet:.2f}", 1, 1, 'R')
                    
                    pdf.set_fill_color(214, 255, 214)
                    pdf.cell(100, 8, " TOTAL LANDED COST", 1, 0, 'L', True); pdf.cell(45, 8, f"{landed:.2f}", 1, 0, 'R', True); pdf.cell(45, 8, f"{landed*qty:.2f}", 1, 1, 'R', True)
                    
                    pdf.set_fill_color(200, 220, 255)
                    pdf.cell(145, 8, " TOTAL ORDER PROFIT", 1, 0, 'L', True); pdf.cell(45, 8, f"{(net_real - landed)*qty:.2f}", 1, 1, 'R', True)
                    
                    # NEW INDICATIONS AT BOTTOM OF PDF
                    pdf.ln(5); pdf.set_font("Arial", 'B', 9)
                    pdf.cell(0, 6, f"Monthly Budgeted OH: Rs. {target_budget:,.2f}", ln=True)
                    pdf.cell(0, 6, f"OH Absorbed till date: Rs. {curr_abs_total:,.2f}", ln=True)
                    pdf.set_text_color(200, 0, 0) # Red color for visibility
                    pdf.cell(0, 6, f"BALANCE TO BE ABSORBED: Rs. {balance_to_absorb:,.2f}", ln=True)
                    pdf.set_text_color(0, 0, 0)
                    pdf.ln(2); pdf.set_font("Arial", 'I', 8)
                    pdf.cell(0, 5, f"Prep by: {r['prepared_by']} | Appr by: {r['approved_by']}", ln=True)

                    st.download_button("📥 Download PDF", pdf.output(dest='S').encode('latin-1'), f"LFE_{r['order_no']}.pdf")

                if st.button("🗑️ Permanent Delete", key=f"rec_{r['id']}"):
                    with get_db_connection() as conn:
                        conn.execute("DELETE FROM costing_records WHERE id=?", (int(r['id']),))
                    st.rerun()

# (Analytics and Settings sections remain exactly as before)
elif menu == "📊 Advanced Analytics":
    st.header("Profitability Analysis")
    if not df_raw.empty:
        fig_pie = px.pie(df_raw, values='abs_val', names='product_name', title="Overhead Recovery by Product SKU", color_discrete_sequence=px.colors.qualitative.Pastel)
        st.plotly_chart(fig_pie, use_container_width=True)
    else:
        st.info("Insufficient data for analytics.")

elif menu == "⚙️ Business Settings":
    st.header("Company Profile")
    with st.form("co_settings"):
        new_name = st.text_input("Edit Company Name", value=co['name'])
        new_addr = st.text_area("Edit Address", value=co['address'])
        new_gst = st.text_input("Edit GSTIN", value=co['gstin'])
        if st.form_submit_button("Update Profile"):
            with get_db_connection() as conn:
                conn.execute("UPDATE companies SET name=?, address=?, gstin=? WHERE id=?", (new_name, new_addr, new_gst, co['id']))
            st.session_state.auth_co = {"id": co['id'], "name": new_name, "address": new_addr, "gstin": new_gst}
            st.rerun()
    if st.button("🚪 Logout"):
        st.session_state.auth_co = None
        st.rerun()