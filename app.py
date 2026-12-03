import re
from tw_suffix_helper import fix_tw_ticker
import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import urllib.request
import json
import ssl
import sqlite3
import os
from datetime import datetime, timedelta

st.set_page_config(page_title="台股全方位量化分析儀表板", layout="wide")
st.title("📊 台股量化與籌碼分析系統")

ctx = ssl._create_unverified_context()

SECTOR_GROUPS = {
    "🌟 全部重點族群總覽": ["1303", "8046", "3037", "3189", "2368", "2313", "2383", "6274", "6213", "4979", "8358", "5469", "3081", "3363", "3450", "6442", "3163", "4908", "2345", "3234", "3491", "2382", "3231", "6669", "2356", "2308", "3017", "3324", "3653", "2421", "8996", "2330", "2454", "3711", "2449", "3131", "3583", "6187", "1560", "6789", "3680", "3105", "2455", "8086", "5388", "6285", "3596", "4906", "3704"],
    "🔌 PCB / 載板 / 銅箔基板": ["1303", "8046", "3037", "3189", "2368", "2313", "2383", "6274", "6213", "4979", "8358", "5469"],
    "💡 矽光子 / CPO 概念": ["3081", "3363", "3450", "4979", "6442", "3163", "4908", "2345", "3234", "3491"],
    "❄️ AI 伺服器 / 散熱": ["2382", "3231", "6669", "2356", "2308", "3017", "3324", "3653", "2421", "8996"],
    "🔬 半導體 / 先進封裝 CoWoS": ["2330", "2454", "3711", "2449", "3131", "3583", "6187", "1560", "6789", "3680"],
    "📡 PA 功率放大器 / 網通": ["3105", "2455", "8086", "2345", "5388", "6285", "3596", "4906", "3704"]
}

@st.cache_data(ttl=86400)
def get_tw_stock_names():
    name_map = {}
    for url, code_key, name_key in [
        ("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "公司代號", "公司簡稱"),
        ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", "SecuritiesCompanyCode", "CompanyAbbreviation")
    ]:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
                for item in json.loads(resp.read().decode('utf-8')):
                    c, n = str(item.get(code_key, "")).strip(), str(item.get(name_key, "")).strip()
                    if c and n: name_map[c] = n
        except Exception:
            pass
    return name_map

def get_institutional_data():
    inst_map = {}
    db_path = "tw_stock_cache.db"
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT MAX(trade_date) FROM inst_trades")
            row_date = cur.fetchone()
            latest_date = row_date[0] if row_date else None
            if latest_date:
                cur.execute("SELECT code, foreign_net, trust_net, total_net FROM inst_trades WHERE trade_date = ?", (latest_date,))
                for code, f_net, t_net, tot_net in cur.fetchall():
                    inst_map[code] = {"外資(張)": f_net, "投信(張)": t_net, "三大法人合計(張)": tot_net, "籌碼日期": f"{latest_date} (本機資料庫)"}
            conn.close()
        except Exception:
            pass
    return inst_map

@st.cache_data(ttl=300)
def load_tw_data(symbols):
    return yf.download([fix_tw_ticker(x) for x in symbols] if isinstance(symbols, (list, tuple, set)) else fix_tw_ticker(symbols), period="6mo", progress=False)

stock_names = get_tw_stock_names()
inst_data = get_institutional_data()

tab1, tab2, tab3, tab4 = st.tabs(["🎯 四象限與法人籌碼", "📡 重點族群轉強雷達", "🌎 美股夜間聯動速覽", "🎯 波段決策與主力診斷室"])

with tab1:
    import json
    st.sidebar.markdown("""
    <style>
    section[data-testid="stSidebar"] {
        background-color: #F8FAFC !important;
        border-right: 1px solid #E2E8F0 !important;
    }
    .sb-inst-header {
        background-color: #152834;
        padding: 12px 14px;
        border-radius: 6px;
        border-left: 3px solid #38B2AC;
        margin-bottom: 14px;
    }
    .sb-inst-sub {
        color: #4FD1C5;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1px;
    }
    .sb-inst-title {
        color: #FFFFFF;
        font-size: 15px;
        font-weight: 700;
        margin-top: 2px;
    }
    .sb-sec-label {
        font-size: 12px;
        font-weight: 700;
        color: #334155;
        margin: 10px 0 6px 0;
        letter-spacing: 0.3px;
    }
    /* 機構風極簡標籤（取代刺眼亮紅色 multiselect） */
    section[data-testid="stSidebar"] span[data-baseweb="tag"] {
        background-color: #FFFFFF !important;
        border: 1px solid #CBD5E1 !important;
        border-left: 3px solid #285B5A !important;
        border-radius: 4px !important;
        color: #152834 !important;
        font-size: 12px !important;
        font-weight: 600 !important;
        padding: 2px 6px !important;
        margin: 2px !important;
    }
    section[data-testid="stSidebar"] span[data-baseweb="tag"] svg {
        fill: #64748B !important;
    }
    section[data-testid="stSidebar"] span[data-baseweb="tag"] svg:hover {
        fill: #9F3542 !important;
    }
    /* 側邊欄按鈕統一為機構深海藍 */
    section[data-testid="stSidebar"] div.stButton > button {
        background-color: #152834 !important;
        color: #FFFFFF !important;
        border: none !important;
        border-radius: 5px !important;
        font-size: 12.5px !important;
        font-weight: 600 !important;
        height: 38px !important;
        transition: all 0.15s ease;
    }
    section[data-testid="stSidebar"] div.stButton > button:hover {
        background-color: #285B5A !important;
        color: #FFFFFF !important;
    }
    /* 滑桿與勾選框統一為深青綠 #285B5A */
    section[data-testid="stSidebar"] div[data-baseweb="slider"] div[role="slider"] {
        background-color: #285B5A !important;
        border-color: #285B5A !important;
    }
    section[data-testid="stSidebar"] div[data-baseweb="slider"] > div > div > div {
        background-color: #285B5A !important;
    }
    section[data-testid="stSidebar"] label[data-baseweb="checkbox"] span:first-child {
        border-color: #94A3B8 !important;
    }
    section[data-testid="stSidebar"] input:checked + div {
        background-color: #285B5A !important;
        border-color: #285B5A !important;
    }
    </style>
    <div class="sb-inst-header">
        <div class="sb-inst-sub">PARAMETERS & WATCHLIST</div>
        <div class="sb-inst-title">四象限參數與追蹤清單</div>
    </div>
    """, unsafe_allow_html=True)

    wl_file = "./watchlist.json"
    default_list = ["1303", "3105", "8046", "2368", "4989", "2313", "8358", "2330", "2308", "3017", "3324"]
    if os.path.exists(wl_file):
        try:
            with open(wl_file, "r", encoding="utf-8") as wf:
                saved_codes = json.load(wf)
            if not isinstance(saved_codes, list) or not saved_codes:
                saved_codes = default_list
        except Exception:
            saved_codes = default_list
    else:
        saved_codes = default_list
        with open(wl_file, "w", encoding="utf-8") as wf:
            json.dump(saved_codes, wf, ensure_ascii=False)

    st.sidebar.markdown("<div class='sb-sec-label'>新增追蹤標的</div>", unsafe_allow_html=True)
    c_add1, c_add2 = st.sidebar.columns([2.1, 1], gap="small")
    new_code_in = c_add1.text_input("輸入代號", placeholder="代號如 2454", label_visibility="collapsed")
    if c_add2.button("+ 新增", use_container_width=True):
        added = [x.strip() for x in new_code_in.replace("，", ",").split(",") if x.strip()]
        if added:
            for ac in added:
                if ac not in saved_codes:
                    saved_codes.append(ac)
            with open(wl_file, "w", encoding="utf-8") as wf:
                json.dump(saved_codes, wf, ensure_ascii=False)
            st.rerun()

    st.sidebar.markdown(f"<div class='sb-sec-label'>追蹤清單（共 {len(saved_codes)} 檔 · 點 × 移除）</div>", unsafe_allow_html=True)
    label_map = {f"{c} {stock_names.get(c, '')}".strip(): c for c in saved_codes}
    all_labels = list(label_map.keys())
    selected_labels = st.sidebar.multiselect(
        "追蹤清單",
        options=all_labels,
        default=all_labels,
        label_visibility="collapsed"
    )
    raw_codes = [label_map[lbl] for lbl in selected_labels]
    if raw_codes != saved_codes:
        with open(wl_file, "w", encoding="utf-8") as wf:
            json.dump(raw_codes, wf, ensure_ascii=False)
        st.rerun()

    st.sidebar.markdown("<hr style='border:none; border-top:1px solid #E2E8F0; margin:12px 0;'>", unsafe_allow_html=True)
    show_code = st.sidebar.checkbox("圖表標籤同時顯示代號", value=False)
    period_days = st.sidebar.selectbox("計算週期（交易日）", [5, 10, 20, 60], index=0)
    trail_days = st.sidebar.slider("多日軌跡連線天數", 1, 10, 5)

    st.sidebar.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
    if st.sidebar.button("🔄 強制重抓最新數據", use_container_width=True):
        st.rerun()
    if st.sidebar.button("立即更新數據並寄送日報", use_container_width=True):
        st.cache_data.clear()
        os.system("/usr/bin/python3 daily_fetch.py")
        st.rerun()
    all_symbols = ["^TWII"] + [c + ".TW" for c in raw_codes] + [c + ".TWO" for c in raw_codes]
    @st.cache_data(ttl=300)
    def fetch_market_data(syms):
        query_syms = list(dict.fromkeys(["^TWII", "0050.TW"] + syms))
        raw = yf.download(query_syms, period="6mo", progress=False, auto_adjust=True, prepost=True, threads=True)
        if isinstance(raw.columns, pd.MultiIndex):
            c_df = raw["Close"] if "Close" in raw.columns.get_level_values(0) else pd.DataFrame()
            v_df = raw["Volume"] if "Volume" in raw.columns.get_level_values(0) else pd.DataFrame()
        else:
            c_df = raw[["Close"]].rename(columns={"Close": query_syms[0]}) if "Close" in raw.columns else pd.DataFrame()
            v_df = raw[["Volume"]].rename(columns={"Volume": query_syms[0]}) if "Volume" in raw.columns else pd.DataFrame()
        return c_df, v_df

    close, volume = fetch_market_data(all_symbols)
    if "^TWII" in close.columns and not close["^TWII"].dropna().empty:
        mkt_close = close["^TWII"].dropna()
    elif "0050.TW" in close.columns and not close["0050.TW"].dropna().empty:
        mkt_close = close["0050.TW"].dropna()
    else:
        st.warning("⚠️ 盤中 Yahoo Finance 大盤報價暫時忙碌，請稍候幾秒按右上角重新整理。")
        st.stop()
    mkt_ret = mkt_close.pct_change(period_days).dropna() * 100
    latest_date_str = mkt_close.index[-1].strftime("%Y/%m/%d") if not mkt_close.empty else ""

    # --- 機構級深色頂部橫幅 + 純白卡片樣式 ---
    st.markdown(f"""
    <style>
    .inst-banner {{
        background-color: #152834;
        padding: 18px 24px;
        border-radius: 6px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 12px;
    }}
    .inst-banner-left {{
        border-left: 4px solid #38B2AC;
        padding-left: 14px;
    }}
    .inst-sub {{
        color: #4FD1C5;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1.2px;
        margin-bottom: 4px;
    }}
    .inst-title {{
        color: #FFFFFF;
        font-size: 24px;
        font-weight: 700;
        letter-spacing: 0.5px;
    }}
    .inst-banner-right {{
        text-align: right;
        line-height: 1.5;
    }}
    .inst-date {{
        color: #FFFFFF;
        font-size: 13px;
        font-weight: 600;
    }}
    .inst-ver {{
        color: #CBD5E1;
        font-size: 12px;
    }}
    .inst-conf {{
        color: #4FD1C5;
        font-size: 11px;
        font-weight: 600;
        letter-spacing: 0.8px;
    }}
    .inst-note {{
        color: #64748B;
        font-size: 13px;
        margin-bottom: 14px;
        padding-left: 2px;
    }}
    div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0 !important;
        border-radius: 6px !important;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
    }}
    </style>
    <div class="inst-banner">
        <div class="inst-banner-left">
            <div class="inst-sub">QUANTITATIVE MOMENTUM MONITOR · {period_days}D CYCLE</div>
            <div class="inst-title">板塊強弱與個股籌碼四象限</div>
        </div>
        <div class="inst-banner-right">
            <div class="inst-date">{latest_date_str} 盤勢基準</div>
            <div class="inst-ver">TW-RADAR-P{period_days}-T{trail_days}</div>
            <div class="inst-conf">REAL-TIME ANALYTICS</div>
        </div>
    </div>
    <div class="inst-note">橫軸為相對大盤報酬差（%），縱軸為 60 日標準化量能動能（OBV Z-Score）。右上淡紅區為強勢多頭，左下淡綠區為弱勢整理。</div>
    """, unsafe_allow_html=True)

    # --- 計算 10 大板塊族群數據 ---
    sector_groups = {
        "半導體權值": ["2330.TW", "2454.TW", "3711.TW", "2303.TW"],
        "AI伺服器": ["2317.TW", "2382.TW", "3231.TW", "6669.TW"],
        "CCL/PCB": ["1303.TW", "2383.TW", "2368.TW", "2313.TW"],
        "ABF載板": ["3037.TW", "8046.TW", "3189.TW"],
        "光通訊CPO": ["3081.TWO", "4979.TWO", "3163.TWO", "6442.TW", "2345.TW"],
        "散熱/電源": ["3017.TW", "3324.TWO", "2308.TW"],
        "CoWoS設備": ["3131.TWO", "3583.TW", "6187.TW", "3680.TWO"],
        "低軌衛星/PA": ["3105.TWO", "3491.TWO", "6285.TW"],
        "記憶體": ["2408.TW", "8299.TWO", "3260.TWO", "2344.TW"],
        "重電/金融": ["1519.TW", "1513.TW", "2881.TW", "2882.TW"]
    }
    sec_syms = list({s for lst in sector_groups.values() for s in lst if s not in close.columns})
    if sec_syms:
        try:
            sec_raw = yf.download(sec_syms, period="6mo", progress=False, auto_adjust=True, prepost=True, threads=True)
            sec_close = sec_raw["Close"] if isinstance(sec_raw.columns, pd.MultiIndex) else sec_raw
            sec_vol = sec_raw["Volume"] if isinstance(sec_raw.columns, pd.MultiIndex) else pd.DataFrame()
            all_c = pd.concat([close, sec_close], axis=1)
            all_c = all_c.loc[:, ~all_c.columns.duplicated()]
            all_v = pd.concat([volume, sec_vol], axis=1)
            all_v = all_v.loc[:, ~all_v.columns.duplicated()]
        except Exception:
            all_c, all_v = close, volume
    else:
        all_c, all_v = close, volume

    sec_points = []
    for s_name, members in sector_groups.items():
        rs_list, obv_list = [], []
        for m in members:
            if m in all_c.columns and m in all_v.columns:
                mc = all_c[m].dropna()
                if len(mc) > period_days + 5:
                    mv = all_v[m].reindex(mc.index).fillna(0)
                    mrs = (mc.pct_change(period_days) * 100 - mkt_ret.reindex(mc.index).ffill()).dropna()
                    mobv = (np.sign(mc.diff()) * mv).fillna(0).cumsum()
                    mobv_z = ((mobv - mobv.rolling(60).mean()) / mobv.rolling(60).std()).dropna()
                    if not mrs.empty and not mobv_z.empty:
                        rs_list.append(float(mrs.iloc[-1]))
                        obv_list.append(float(mobv_z.iloc[-1]))
        if rs_list and obv_list:
            avg_rs = sum(rs_list) / len(rs_list)
            avg_obv = sum(obv_list) / len(obv_list)
            sec_points.append({"name": s_name, "rs": avg_rs, "obv": avg_obv})

    # --- 計算追蹤個股數據 ---
    stock_trajectories = []
    strong_alerts, weak_alerts, summary_rows = [], [], []
    for code in raw_codes:
        sym = f"{code}.TW" if f"{code}.TW" in close.columns and not close[f"{code}.TW"].dropna().empty else (f"{code}.TWO" if f"{code}.TWO" in close.columns else None)
        if not sym or close[sym].dropna().empty:
            continue
        mkt_type = "上市" if sym.endswith(".TW") else "上櫃"
        c = close[sym].dropna()
        v = volume[sym].reindex(c.index).fillna(0)
        rs = (c.pct_change(period_days) * 100 - mkt_ret.reindex(c.index).ffill()).dropna()
        obv = (np.sign(c.diff()) * v).fillna(0).cumsum()
        obv_z = ((obv - obv.rolling(60).mean()) / obv.rolling(60).std()).dropna()
        df_stock = pd.DataFrame({"RS": rs, "OBV_Z": obv_z}).dropna()
        if len(df_stock) < trail_days:
            continue

        recent = df_stock.tail(trail_days)
        cname = stock_names.get(code, code)
        display_label = f"{code} {cname}" if (show_code and cname != code) else cname
        latest = recent.iloc[-1]
        stock_trajectories.append({"label": display_label, "recent": recent, "latest": latest})

        quadrant = "Q1 價強籌碼強" if latest["RS"] > 0 and latest["OBV_Z"] > 0 else "Q2 價弱籌碼強" if latest["RS"] <= 0 and latest["OBV_Z"] > 0 else "Q3 價弱籌碼弱" if latest["RS"] <= 0 and latest["OBV_Z"] <= 0 else "Q4 價強籌碼弱"
        def qnum(r, o):
            return 1 if r > 0 and o > 0 else 2 if r <= 0 and o > 0 else 3 if r <= 0 and o <= 0 else 4
        pn, cn = qnum(recent.iloc[0]["RS"], recent.iloc[0]["OBV_Z"]), qnum(latest["RS"], latest["OBV_Z"])
        shift = f"Q{pn} ➡️ Q{cn}" if pn != cn else f"持續在 Q{cn}"
        if pn in [3, 4] and cn in [1, 2]:
            strong_alerts.append(f"🟢 **{code} {cname}** ({shift})")
        elif pn in [1, 2] and cn in [3, 4]:
            weak_alerts.append(f"🔴 **{code} {cname}** ({shift})")
        elif pn == 3 and cn == 2:
            strong_alerts.append(f"🟡 **{code} {cname}** (Q3 ➡️ Q2 醞釀轉強)")

        chip = inst_data.get(code, {"外資(張)": 0, "投信(張)": 0, "三大法人合計(張)": 0})
        summary_rows.append({
            "代號": code, "名稱": cname, "市場": mkt_type,
            f"{period_days}日RS(%)": round(latest["RS"], 2),
            "OBV動能": round(latest["OBV_Z"], 2),
            "目前象限": quadrant, "軌跡變化": shift,
            "外資(張)": chip["外資(張)"], "投信(張)": chip["投信(張)"], "法人合計(張)": chip["三大法人合計(張)"]
        })

    # --- 共用機構極簡四象限樣式函式 ---
    def apply_inst_quadrant_style(fig_obj, x_vals, y_vals, q_counts):
        max_x = max([abs(float(v)) for v in x_vals] + [3.0]) * 1.25
        max_y = max([abs(float(v)) for v in y_vals] + [1.5]) * 1.25
        max_x = round(max_x, 1)
        max_y = round(max_y, 1)
        tot = sum(q_counts.values())

        # 僅右上淡粉紅、左下淡薄荷綠，其餘純白
        fig_obj.add_shape(type="rect", x0=0, x1=max_x, y0=0, y1=max_y, fillcolor="#F8E8EA", line_width=0, layer="below")
        fig_obj.add_shape(type="rect", x0=-max_x, x1=0, y0=-max_y, y1=0, fillcolor="#E8F1EE", line_width=0, layer="below")
        # 精緻外框線與中心十字軸
        fig_obj.add_shape(type="rect", x0=-max_x, x1=max_x, y0=-max_y, y1=max_y, line=dict(color="#CBD5E1", width=1), fillcolor="rgba(0,0,0,0)", layer="below")
        fig_obj.add_shape(type="line", x0=-max_x, x1=max_x, y0=0, y1=0, line=dict(color="#94A3B8", width=1.2), layer="below")
        fig_obj.add_shape(type="line", x0=0, x1=0, y0=-max_y, y1=max_y, line=dict(color="#94A3B8", width=1.2), layer="below")

        def fmt_q(label, cnt):
            pct = (cnt / tot * 100) if tot > 0 else 0.0
            return f"<b>{label}  {cnt} ( {pct:.1f}% )</b>"

        annotations = [
            (0.985, 0.97, "right", "top", fmt_q("價強籌碼強", q_counts[1]), "#1E293B"),
            (0.015, 0.97, "left", "top", fmt_q("價弱籌碼強", q_counts[2]), "#1E293B"),
            (0.015, 0.03, "left", "bottom", fmt_q("價弱籌碼弱", q_counts[3]), "#1E293B"),
            (0.985, 0.03, "right", "bottom", fmt_q("價強籌碼弱", q_counts[4]), "#1E293B"),
        ]
        for qx, qy, xa, ya, qtxt, qcol in annotations:
            fig_obj.add_annotation(
                xref="paper", yref="paper", x=qx, y=qy, xanchor=xa, yanchor=ya,
                text=qtxt, showarrow=False, font=dict(size=11.5, color=qcol),
                bgcolor="rgba(255,255,255,0.65)", borderpad=2
            )

        fig_obj.update_layout(
            height=460,
            plot_bgcolor="#FFFFFF",
            paper_bgcolor="#FFFFFF",
            margin=dict(l=38, r=16, t=12, b=32),
            showlegend=False,
            xaxis=dict(
                range=[-max_x, max_x],
                tickvals=[-max_x, 0, max_x],
                ticktext=[f"-{max_x:.1f}", "0.0", f"{max_x:.1f}"],
                tickfont=dict(size=11, color="#475569"),
                showgrid=False, zeroline=False, fixedrange=True
            ),
            yaxis=dict(
                range=[-max_y, max_y],
                tickvals=[-max_y, 0, max_y],
                ticktext=[f"-{max_y:.1f}", "0.0", f"{max_y:.1f}"],
                tickfont=dict(size=11, color="#475569"),
                showgrid=False, zeroline=False, fixedrange=True
            )
        )

    # --- 上下全寬純白卡片佈局 ---
    if True:
        with st.container(border=True):
            st.markdown("<div style='font-size:17px; font-weight:700; color:#1E293B; margin-bottom:2px;'>主流板塊 ｜ 相對大盤強弱分佈</div>", unsafe_allow_html=True)
            st.markdown("<div style='font-size:12px; color:#64748B; margin-bottom:6px;'>籌碼動能 (Z-Score)</div>", unsafe_allow_html=True)
            if sec_points:
                fig_sec = go.Figure()
                q_cnt_sec = {1: 0, 2: 0, 3: 0, 4: 0}
                for sp in sec_points:
                    if sp["rs"] > 0 and sp["obv"] > 0:
                        q_cnt_sec[1] += 1
                        dot_col = "#9F3542"
                    elif sp["rs"] <= 0 and sp["obv"] > 0:
                        q_cnt_sec[2] += 1
                        dot_col = "#285B5A"
                    elif sp["rs"] <= 0 and sp["obv"] <= 0:
                        q_cnt_sec[3] += 1
                        dot_col = "#285B5A"
                    else:
                        q_cnt_sec[4] += 1
                        dot_col = "#3B5B70"

                    fig_sec.add_trace(go.Scatter(
                        x=[sp["rs"]], y=[sp["obv"]],
                        mode="markers+text",
                        name=sp["name"],
                        customdata=[f"{period_days}日族群均值"],
                        hovertemplate="<b>%{fullData.name}</b><br>週期：%{customdata}<extra></extra>",
                        text=[sp["name"]],
                        textposition="top center",
                        textfont=dict(size=11, color="#334155"),
                        marker=dict(size=9, color=dot_col, line=dict(width=1, color="white"))
                    ))
                apply_inst_quadrant_style(fig_sec, [p["rs"] for p in sec_points], [p["obv"] for p in sec_points], q_cnt_sec)
                st.plotly_chart(fig_sec, use_container_width=True)
                st.markdown(f"<div style='display:flex; justify-content:space-between; font-size:12px; color:#64748B; margin-top:-6px;'><span>追蹤板塊 {len(sec_points)} 族 ｜ 強勢多頭 {q_cnt_sec[1]} 族</span><span>相對大盤報酬 (%)</span></div>", unsafe_allow_html=True)

    st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
    if True:
        with st.container(border=True):
            st.markdown(f"<div style='font-size:17px; font-weight:700; color:#1E293B; margin-bottom:2px;'>追蹤個股 ｜ {trail_days}日軌跡與籌碼動能</div>", unsafe_allow_html=True)
            st.markdown("<div style='font-size:12px; color:#64748B; margin-bottom:6px;'>籌碼動能 (Z-Score)</div>", unsafe_allow_html=True)
            if stock_trajectories:
                fig_stk = go.Figure()
                q_cnt_stk = {1: 0, 2: 0, 3: 0, 4: 0}
                all_x_stk, all_y_stk = [], []
                for item in stock_trajectories:
                    rec = item["recent"]
                    lat = item["latest"]
                    all_x_stk.extend(rec["RS"].tolist())
                    all_y_stk.extend(rec["OBV_Z"].tolist())
                    if lat["RS"] > 0 and lat["OBV_Z"] > 0:
                        q_cnt_stk[1] += 1
                        dot_col = "#9F3542"
                        line_col = "rgba(159, 53, 66, 0.35)"
                    elif lat["RS"] <= 0 and lat["OBV_Z"] > 0:
                        q_cnt_stk[2] += 1
                        dot_col = "#285B5A"
                        line_col = "rgba(40, 91, 90, 0.35)"
                    elif lat["RS"] <= 0 and lat["OBV_Z"] <= 0:
                        q_cnt_stk[3] += 1
                        dot_col = "#285B5A"
                        line_col = "rgba(40, 91, 90, 0.35)"
                    else:
                        q_cnt_stk[4] += 1
                        dot_col = "#3B5B70"
                        line_col = "rgba(59, 91, 112, 0.35)"

                    n_pts = len(rec)
                    m_sizes = [4] * (n_pts - 1) + [9] if n_pts > 1 else [9]
                    fig_stk.add_trace(go.Scatter(
                        x=rec["RS"], y=rec["OBV_Z"],
                        mode="lines+markers+text",
                        name=item["label"],
                        customdata=rec.index.strftime("%Y-%m-%d"),
                        hovertemplate="<b>%{fullData.name}</b><br>日期：%{customdata}<extra></extra>",
                        text=[""] * (n_pts - 1) + [item["label"]],
                        textposition="top center",
                        textfont=dict(size=11, color="#334155"),
                        marker=dict(size=m_sizes, color=dot_col, line=dict(width=1, color="white")),
                        line=dict(width=1.5, color=line_col)
                    ))
                apply_inst_quadrant_style(fig_stk, all_x_stk, all_y_stk, q_cnt_stk)
                st.plotly_chart(fig_stk, use_container_width=True)
                st.markdown(f"<div style='display:flex; justify-content:space-between; font-size:12px; color:#64748B; margin-top:-6px;'><span>追蹤個股 {len(stock_trajectories)} 檔 ｜ 強勢多頭 {q_cnt_stk[1]} 檔</span><span>相對大盤報酬 (%)</span></div>", unsafe_allow_html=True)

    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        st.success("**📈 轉強訊號**\n\n" + ("\n\n".join(strong_alerts) if strong_alerts else "暫無明顯轉強"))
    with c2:
        st.error("**📉 轉弱警訊**\n\n" + ("\n\n".join(weak_alerts) if weak_alerts else "暫無明顯轉弱"))

    if summary_rows:
        st.subheader("📋 追蹤個股量化與三大法人買賣超明細")
        st.dataframe(pd.DataFrame(summary_rows), width="stretch", hide_index=True)

with tab2:
    st.subheader("📡 重點產業族群——弱轉強與法人籌碼掃描雷達")
    col_s1, col_s2, col_s3 = st.columns([2, 1, 1])
    with col_s1:
        selected_sector = st.selectbox("選擇要掃描的重點族群", list(SECTOR_GROUPS.keys()))
    with col_s2:
        only_turn_strong = st.checkbox("🔥 只顯示今日「弱轉強/吸籌」個股", value=True)
    with col_s3:
        sort_col = st.selectbox("排序依據", ["三大法人合計(張)", "投信(張)", "外資(張)"])

    target_codes = SECTOR_GROUPS[selected_sector]
    sec_symbols = ["^TWII"] + [c + ".TW" for c in target_codes] + [c + ".TWO" for c in target_codes]

    with st.spinner("正在掃描族群強弱軌跡與法人籌碼..."):
        raw_sec = load_tw_data(sec_symbols)
        c_sec, v_sec = raw_sec["Close"], raw_sec["Volume"]
        mkt_ret_sec = c_sec["^TWII"].pct_change(5, fill_method=None) * 100

        radar_rows = []
        for code in target_codes:
            sym = (code + ".TW") if ((code + ".TW") in c_sec.columns and not c_sec[code + ".TW"].dropna().empty) else ((code + ".TWO") if ((code + ".TWO") in c_sec.columns and not c_sec[code + ".TWO"].dropna().empty) else None)
            if not sym: continue
            c = c_sec[sym].dropna()
            v = v_sec[sym].reindex(c.index).fillna(0)
            rs = (c.pct_change(5, fill_method=None) * 100 - mkt_ret_sec).dropna()
            obv = (np.sign(c.diff()) * v).fillna(0).cumsum()
            obv_z = ((obv - obv.rolling(60).mean()) / obv.rolling(60).std()).dropna()
            df_s = pd.DataFrame({"RS": rs, "OBV_Z": obv_z}).dropna()
            if len(df_s) < 5: continue

            def qn(r, o): return 1 if r > 0 and o > 0 else 2 if r <= 0 and o > 0 else 3 if r <= 0 and o <= 0 else 4
            pq, cq = qn(df_s.iloc[-5]["RS"], df_s.iloc[-5]["OBV_Z"]), qn(df_s.iloc[-1]["RS"], df_s.iloc[-1]["OBV_Z"])
            is_strong = (pq in [3, 4] and cq in [1, 2]) or (pq == 3 and cq == 2)
            if only_turn_strong and not is_strong:
                continue

            status_tag = f"📈 弱轉強 (Q{pq}➡️Q{cq})" if (pq in [3, 4] and cq in [1, 2]) else f"🔄 醞釀吸籌 (Q3➡️Q2)" if (pq == 3 and cq == 2) else f"📉 強轉弱 (Q{pq}➡️Q{cq})" if (pq in [1, 2] and cq in [3, 4]) else f"持續 Q{cq}"
            vals = inst_data.get(code, {"外資(張)": 0, "投信(張)": 0, "三大法人合計(張)": 0})
            radar_rows.append({
                "代號": code, "名稱": stock_names.get(code, code), "5日強弱動態": status_tag,
                "投信(張)": vals["投信(張)"], "外資(張)": vals["外資(張)"], "三大法人合計(張)": vals["三大法人合計(張)"], "最新收盤價": round(c.iloc[-1], 2)
            })

        if radar_rows:
            df_radar = pd.DataFrame(radar_rows).sort_values(by=sort_col, ascending=False).reset_index(drop=True)
            st.success(f"共篩選出 **{len(df_radar)}** 檔符合條件的個股（可直接複製代號貼回第一頁看軌跡）：")
            st.code(", ".join(df_radar["代號"].tolist()), language="text")
            st.dataframe(df_radar, width="stretch")
        else:
            st.info("該族群今日沒有符合「弱轉強」條件的個股，可取消勾選上方條件查看全部成分股。")

with tab3:
    st.subheader("🌎 昨夜美股關鍵指標與台股供應鏈風向（點擊指標展開台股連動）")
    us_tickers = {
        "^SOX": "費城半導體 (^SOX)",
        "^IXIC": "那斯達克 (^IXIC)",
        "^TNX": "美債10Y殖利率 (%)",
        "CL=F": "WTI 西德州原油",
        "DX-Y.NYB": "美元指數 (DXY)",
        "TSM": "台積電 ADR (TSM)",
        "NVDA": "輝達 NVIDIA",
        "AAPL": "蘋果 Apple",
        "MSFT": "微軟 Microsoft",
        "GOOGL": "谷歌 Alphabet",
        "AMZN": "亞馬遜 Amazon",
        "META": "臉書 Meta",
        "TSLA": "特斯拉 Tesla",
        "AVGO": "博通 Broadcom",
        "MRVL": "邁威爾 Marvell",
        "MU": "美光 Micron",
        "COHR": "Coherent 光通訊",
        "VRT": "Vertiv 散熱電力",
        "RKLB": "SpaceX連動 (RKLB)"
    }
    supply_chain_map = {
        "^SOX": ("半導體權值與封測", ["2330.TW", "2454.TW", "3711.TW", "2303.TW", "2379.TW"]),
        "^IXIC": ("大型電子權值與ODM", ["2317.TW", "2382.TW", "2308.TW", "3231.TW", "4938.TW"]),
        "^TNX": ("美債殖利率連動（金融壽險／美債ETF）", ["2881.TW", "2882.TW", "2891.TW", "00679B.TWO", "00937B.TWO"]),
        "CL=F": ("原油原物料連動（塑化CCL原料／貨櫃航運）", ["1303.TW", "1301.TW", "6505.TW", "2603.TW", "2609.TW"]),
        "DX-Y.NYB": ("美元匯率與外資動向（權值電子／壽險金融）", ["2330.TW", "2317.TW", "2382.TW", "2881.TW", "2882.TW"]),
        "TSM": ("台積電先進製程與 CoWoS 設備", ["2330.TW", "3131.TWO", "3583.TW", "6187.TWO", "3680.TWO"]),
        "NVDA": ("AI 伺服器／散熱／高階 CCL 供應鏈", ["2317.TW", "2382.TW", "3017.TW", "3324.TWO", "2368.TW", "1303.TW"]),
        "AAPL": ("蘋概光學／PA 射頻／高階 PCB", ["3008.TW", "3105.TWO", "4958.TW", "2313.TW", "2474.TW"]),
        "MSFT": ("雲端資料中心伺服器與電源", ["2382.TW", "3231.TW", "6669.TW", "2308.TW", "3017.TW"]),
        "GOOGL": ("TPU 客製晶片／光通訊／伺服器", ["3443.TW", "2383.TW", "2345.TW", "2382.TW", "3037.TW"]),
        "AMZN": ("AWS 雲端伺服器與高階 PCB/CCL", ["6669.TW", "2382.TW", "2368.TW", "2383.TW", "1303.TW"]),
        "META": ("AI 資料中心／高速交換器／AR光學", ["2382.TW", "6669.TW", "2345.TW", "3008.TW", "3406.TW"]),
        "TSLA": ("電動車／自駕鏡頭／機器人精密零件", ["2308.TW", "3665.TW", "1536.TW", "3019.TW", "2049.TW"]),
        "AVGO": ("ASIC 客製化晶片／高階 CCL 與載板", ["3661.TW", "3443.TW", "2383.TW", "1303.TW", "3037.TW", "8046.TW"]),
        "MRVL": ("邁威爾高速光通訊／矽光子 CPO", ["3081.TWO", "4979.TWO", "3163.TWO", "3363.TWO", "2345.TW"]),
        "MU": ("DRAM / NAND 記憶體與封測", ["2408.TW", "8299.TWO", "3260.TWO", "2344.TW", "2449.TW"]),
        "COHR": ("CPO 光通訊雷射與光收發模組", ["3081.TWO", "4979.TWO", "3450.TW", "6442.TW", "3163.TWO"]),
        "VRT": ("AI 伺服器散熱與重電電源管理", ["3017.TW", "3324.TWO", "2308.TW", "1519.TW", "1513.TW"]),
        "RKLB": ("SpaceX 低軌衛星／射頻 PA／衛星板", ["3105.TWO", "3491.TWO", "2313.TW", "6285.TW", "2312.TW"])
    }
    tw_name_map = {
        "2330.TW": "台積電", "2454.TW": "聯發科", "3711.TW": "日月光投控", "2303.TW": "聯電", "2379.TW": "瑞昱",
        "2317.TW": "鴻海", "2382.TW": "廣達", "2308.TW": "台達電", "3231.TW": "緯創", "4938.TW": "和碩",
        "2881.TW": "富邦金", "2882.TW": "國泰金", "2891.TW": "中信金", "00679B.TWO": "元大美債20年", "00937B.TWO": "群益ESG投等債",
        "1303.TW": "南亞(CCL/塑化)", "1301.TW": "台塑", "6505.TW": "台塑化", "2603.TW": "長榮", "2609.TW": "陽明",
        "3131.TWO": "弘塑", "3583.TW": "辛耘", "6187.TWO": "萬潤", "3680.TWO": "家登",
        "3017.TW": "奇鋐", "3324.TWO": "雙鴻", "2368.TW": "金像電",
        "3008.TW": "大立光", "3105.TWO": "穩懋", "4958.TW": "臻鼎-KY", "3081.TWO": "聯亞", "2474.TW": "可成",
        "6669.TW": "緯穎", "3406.TW": "玉晶光", "3665.TW": "貿聯-KY", "1536.TW": "和大", "3019.TW": "亞光", "2049.TW": "上銀",
        "3661.TW": "世芯-KY", "3443.TW": "創意", "2383.TW": "台光電", "3037.TW": "欣興", "8046.TW": "南電",
        "3081.TWO": "聯亞", "4979.TWO": "華星光", "3163.TWO": "波若威", "3363.TWO": "上詮", "2345.TW": "智邦",
        "2408.TW": "南亞科", "8299.TWO": "群聯", "3260.TWO": "威剛", "2344.TW": "華邦電", "2449.TW": "京元電子",
        "3450.TW": "聯鈞", "6442.TW": "光聖",
        "1519.TW": "華城", "1513.TW": "中興電",
        "3491.TWO": "昇達科", "6285.TW": "啟碁", "2312.TW": "金寶"
    }

    if "selected_us_sym" not in st.session_state:
        st.session_state["selected_us_sym"] = "NVDA"

    st.markdown("""
    <style>
    div[data-testid="stMetricValue"] { font-size: 1.55rem !important; font-weight: 700 !important; }
    div[data-testid="stMetricLabel"] p { font-size: 0.88rem !important; font-weight: 600 !important; color: #334155 !important; }
    </style>
    """, unsafe_allow_html=True)

    us_close = load_tw_data(list(us_tickers.keys()))["Close"]
    items_list = list(us_tickers.items())
    for row_start in range(0, len(items_list), 4):
        cols = st.columns(4, gap="small")
        for col_i, (sym, name) in enumerate(items_list[row_start:row_start+4]):
            with cols[col_i]:
                with st.container(border=True):
                    if sym in us_close.columns and len(us_close[sym].dropna()) >= 2:
                        s = us_close[sym].dropna()
                        curr_v = float(s.iloc[-1])
                        prev_v = float(s.iloc[-2])
                        chg_p = (curr_v - prev_v) / prev_v * 100 if prev_v != 0 else 0.0
                        val_str = f"{curr_v:.2f}%" if sym == "^TNX" else f"{curr_v:,.2f}"
                        st.metric(label=name, value=val_str, delta=f"{chg_p:+.2f}%")
                    else:
                        st.metric(label=name, value="載入中", delta="0.00%")
                    is_sel = (st.session_state["selected_us_sym"] == sym)
                    btn_label = "▼ 展開中" if is_sel else "台股供應鏈"
                    if st.button(btn_label, key=f"us_btn_{sym}", width="stretch", type="primary" if is_sel else "secondary"):
                        st.session_state["selected_us_sym"] = sym
                        st.cache_data.clear()
                        st.rerun()

    # 展開對應的台股供應鏈即時報價面板
    sel_sym = st.session_state["selected_us_sym"]
    if sel_sym in supply_chain_map:
        group_title, tw_list = supply_chain_map[sel_sym]
        with st.container(border=True):
            st.markdown(f"#### 🔗 【{us_tickers[sel_sym]}】連動台股供應鏈 ── {group_title}")
            tw_df_close = load_tw_data(tw_list)["Close"]
            sc_rows = []
            for t_sym in tw_list:
                code_only = t_sym.split(".")[0]
                t_name = tw_name_map.get(t_sym, code_only)
                if t_sym in tw_df_close.columns and len(tw_df_close[t_sym].dropna()) >= 2:
                    ts = tw_df_close[t_sym].dropna()
                    c_p = float(ts.iloc[-1])
                    p_p = float(ts.iloc[-2])
                    pct = (c_p - p_p) / p_p * 100 if p_p != 0 else 0.0
                    ma5 = float(ts.tail(5).mean())
                    ma10 = float(ts.tail(10).mean())
                    trend = "🟢 站上5MA/10MA" if (c_p >= ma5 and c_p >= ma10) else ("🟡 站上5MA" if c_p >= ma5 else "🔴 均線之下")
                    sc_rows.append({
                        "代號": code_only,
                        "名稱": t_name,
                        "最新收盤": round(c_p, 2),
                        "漲跌幅(%)": f"{pct:+.2f}%",
                        "5MA": round(ma5, 2),
                        "10MA": round(ma10, 2),
                        "短線強弱": trend
                    })
            if sc_rows:
                st.dataframe(pd.DataFrame(sc_rows), width="stretch", hide_index=True)


with tab4:
    import swing_diag_engine as sde

    # 頂部橫幅
    st.markdown("""
    <div style="background:linear-gradient(135deg, #0f172a 0%, #1e293b 100%); padding:22px 26px; border-radius:14px; border-left:5px solid #14b8a6; margin-bottom:22px; box-shadow:0 4px 12px rgba(15,23,42,0.08);">
        <div style="color:#2dd4bf; font-size:12px; font-weight:700; letter-spacing:1.2px;">MSBK STRUCTURAL FRAMEWORK • REAL-TIME DIAGNOSTICS</div>
        <div style="color:#ffffff; font-size:23px; font-weight:800; margin-top:6px;">個股狀態與主力動向診斷室</div>
        <div style="color:#94a3b8; font-size:13px; margin-top:6px;">純真實數據・強制無快取 ｜ 大盤環境 → 關鍵位置 → 主力量價 → 條件劇本與均線結構出場</div>
    </div>
    """, unsafe_allow_html=True)

    # 操作輸入卡片區
    with st.container(border=True):
        st.markdown("<div style='font-size:14px; font-weight:700; color:#334155; margin-bottom:10px;'>📌 核心追蹤名單快速帶入</div>", unsafe_allow_html=True)
        btn_cols = st.columns(len(sde.CORE_WATCHLIST), gap="small")
        if "diag_selected_code" not in st.session_state:
            st.session_state["diag_selected_code"] = ""
        for i, (c_code, c_name) in enumerate(sde.CORE_WATCHLIST):
            if btn_cols[i].button(f"{c_name} ({c_code})", use_container_width=True, key=f"core_btn_{c_code}"):
                st.session_state["diag_selected_code"] = c_code

        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
        col_in1, col_in2 = st.columns([1.1, 2.2], gap="large")
        with col_in1:
            manual_code = st.text_input("標的代號（4碼，留空則由截圖自動辨識）", value=st.session_state["diag_selected_code"], placeholder="例如：1303 或 3081")
        with col_in2:
            uploaded_img = st.file_uploader("拖曳上傳看盤 App 截圖（自動辨識代號與副圖量能）", type=["png", "jpg", "jpeg"])

        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
        run_diag = st.button("🚀 開始即時狀態與截圖診斷", type="primary", use_container_width=True)

    if run_diag:
        shot_info = None
        target_code = re.sub(r'\D', '', manual_code or "")
        if uploaded_img is not None:
            img_bytes = uploaded_img.read()
            with st.spinner("正在解析截圖文字與副圖紅綠柱比例..."):
                shot_info = sde.extract_screenshot_info(img_bytes)
            if not target_code and shot_info.get("detected_code"):
                target_code = shot_info["detected_code"]
            with st.expander("🖼️ 查看已上傳截圖與本機 OCR 擷取結果", expanded=False):
                c_img1, c_img2 = st.columns([1, 2], gap="large")
                c_img1.image(img_bytes, use_container_width=True)
                c_img2.write(f"- **本機 OCR 狀態**：{'✅ 已啟動' if shot_info['ocr_available'] else '⚠️ 未讀取到文字'}")
                c_img2.write(f"- **自動辨識代號**：`{shot_info['detected_code'] or '未偵測到（請在左側手動輸入）'}`")
                c_img2.write(f"- **截圖 OBV 強弱值**：`{str(shot_info['detected_obv_pct']) + '%' if shot_info['detected_obv_pct'] is not None else '未偵測到'}`")
                c_img2.write(f"- **副圖紅綠買盤比**：`{str(shot_info['red_green_ratio']) + '%' if shot_info['red_green_ratio'] is not None else '未偵測到'}`")

        if not target_code:
            st.error("⚪ **無法判讀**：截圖中未能明確辨識出 4 碼股票代號，且左側未手動輸入代號。系統拒絕猜測，請輸入 4 碼代號後再按一次開始診斷。")
        else:
            with st.spinner(f"正在即時連線抓取 {target_code} 最新行情與三大法人籌碼（無快取）..."):
                res = sde.run_swing_diagnosis(target_code, screenshot_info=shot_info)

            if res["status"] != "OK":
                st.error(f"⚪ **無法判讀**：{res['reason']}")
            else:
                st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)

                # 狀態結論總覽卡
                chg_color = "#dc2626" if res["chg_pct"] >= 0 else "#15803d"
                st.markdown(f"""
                <div style="background:{res['bg']}; border:1.5px solid {res['color']}; border-radius:14px; padding:22px 26px; margin-bottom:20px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                        <span style="font-size:21px; font-weight:800; color:{res['color']};">{res['title']}</span>
                        <span style="background:#ffffff; border:1px solid #cbd5e1; padding:4px 12px; border-radius:20px; font-size:12px; color:#475569; font-weight:600;">數據基準日：{res['last_date']}（無快取）</span>
                    </div>
                    <div style="display:flex; align-items:baseline; gap:18px; margin-top:14px; flex-wrap:wrap;">
                        <span style="font-size:24px; font-weight:800; color:#0f172a;">{res['name']} <span style="font-size:16px; color:#64748b; font-weight:600;">{res['code']}</span></span>
                        <span style="font-size:24px; font-weight:800; color:{chg_color};">{res['px']:.1f} <span style="font-size:15px;">({res['chg_pct']:+.2f}%)</span></span>
                        <span style="font-size:14px; color:#475569; background:#ffffff; padding:3px 10px; border-radius:6px; border:1px solid #e2e8f0;">月線乖離 <b>{res['bias20']:+.1f}%</b></span>
                    </div>
                    <div style="margin-top:12px; padding-top:12px; border-top:1px dashed rgba(100,116,139,0.3); font-size:13.5px; color:#334155;">
                        🌐 <b>大盤環境</b>：{res['mkt_env']}
                    </div>
                </div>
                """, unsafe_allow_html=True)

                # 四格關鍵價位 KPI 卡片（不擠字）
                kpi_html = f"""
                <div style="display:grid; grid-template-columns:repeat(4, 1fr); gap:14px; margin-bottom:22px;">
                    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:12px; padding:16px 18px;">
                        <div style="font-size:12px; color:#64748b; font-weight:600;">短均線 (5MA / 10MA)</div>
                        <div style="font-size:19px; font-weight:800; color:#0f172a; margin-top:6px;">{res['ma5']:.1f} <span style="color:#94a3b8; font-weight:400;">/</span> {res['ma10']:.1f}</div>
                    </div>
                    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:12px; padding:16px 18px;">
                        <div style="font-size:12px; color:#64748b; font-weight:600;">中長均線 (20MA / 60MA)</div>
                        <div style="font-size:19px; font-weight:800; color:#0f172a; margin-top:6px;">{res['ma20']:.1f} <span style="color:#94a3b8; font-weight:400;">/</span> {res['ma60']:.1f}</div>
                    </div>
                    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:12px; padding:16px 18px;">
                        <div style="font-size:12px; color:#64748b; font-weight:600;">昨日高低點</div>
                        <div style="font-size:19px; font-weight:800; color:#0f172a; margin-top:6px;">{res['prev_high']:.1f} <span style="color:#94a3b8; font-weight:400;">/</span> {res['prev_low']:.1f}</div>
                    </div>
                    <div style="background:#ffffff; border:1px solid #e2e8f0; border-radius:12px; padding:16px 18px;">
                        <div style="font-size:12px; color:#64748b; font-weight:600;">20日前高 / 10日前低</div>
                        <div style="font-size:19px; font-weight:800; color:#0f172a; margin-top:6px;">{res['recent_high_20']:.1f} <span style="color:#94a3b8; font-weight:400;">/</span> {res['recent_low_10']:.1f}</div>
                    </div>
                </div>
                """
                st.markdown(kpi_html, unsafe_allow_html=True)

                # 左右雙欄獨立大卡片
                c_left, c_right = st.columns(2, gap="large")

                with c_left:
                    with st.container(border=True):
                        st.markdown("<div style='font-size:17px; font-weight:800; color:#0f172a; margin-bottom:12px;'>🏦 主力動向與量價行為</div>", unsafe_allow_html=True)
                        rs_txt = f"{res['rs_20']:+.2f}%" if res["rs_20"] is not None else "N/A"
                        st.markdown(f"""
                        <div style="display:flex; gap:10px; margin-bottom:14px; flex-wrap:wrap;">
                            <span style="background:#f1f5f9; color:#0f172a; padding:5px 12px; border-radius:8px; font-size:13px; font-weight:700;">20日相對大盤 RS：{rs_txt}</span>
                            <span style="background:#f1f5f9; color:#0f172a; padding:5px 12px; border-radius:8px; font-size:13px; font-weight:700;">OBV Z-Score：{res['obv_z']:+.2f}</span>
                        </div>
                        """, unsafe_allow_html=True)

                        for sig in res["smart_money_signals"]:
                            st.markdown(f"<div style='font-size:14px; color:#334155; line-height:1.65; margin-bottom:8px; padding-left:4px;'>• {sig}</div>", unsafe_allow_html=True)

                        if res["inst_records"]:
                            st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
                            df_inst = pd.DataFrame(res["inst_records"])
                            df_inst.columns = ["日期", "外資(張)", "投信(張)", "自營商(張)", "合計(張)"]
                            st.dataframe(df_inst, use_container_width=True, hide_index=True)

                with c_right:
                    with st.container(border=True):
                        st.markdown("<div style='font-size:17px; font-weight:800; color:#0f172a; margin-bottom:14px;'>🛡️ MSBK 條件劇本與結構出場</div>", unsafe_allow_html=True)

                        st.markdown(f"""
                        <div style="background:#fef2f2; border-left:4px solid #dc2626; padding:12px 14px; border-radius:8px; margin-bottom:12px;">
                            <div style="font-size:12px; font-weight:800; color:#dc2626; margin-bottom:4px;">做多條件</div>
                            <div style="font-size:13.5px; color:#1e293b; line-height:1.55;">{res['long_cond']}</div>
                        </div>
                        <div style="background:#fffbeb; border-left:4px solid #d97706; padding:12px 14px; border-radius:8px; margin-bottom:12px;">
                            <div style="font-size:12px; font-weight:800; color:#b45309; margin-bottom:4px;">不交易條件</div>
                            <div style="font-size:13.5px; color:#1e293b; line-height:1.55;">{res['no_trade_cond']}</div>
                        </div>
                        <div style="background:#f0fdf4; border-left:4px solid #15803d; padding:12px 14px; border-radius:8px; margin-bottom:18px;">
                            <div style="font-size:12px; font-weight:800; color:#15803d; margin-bottom:4px;">交易失效點</div>
                            <div style="font-size:13.5px; color:#1e293b; line-height:1.55;">{res['invalid_cond']}</div>
                        </div>
                        """, unsafe_allow_html=True)

                        st.markdown("<div style='font-size:13px; font-weight:700; color:#475569; margin-bottom:10px;'>📉 均線分批結構出場參考價</div>", unsafe_allow_html=True)
                        st.markdown(f"""
                        <div style="display:grid; grid-template-columns:repeat(3, 1fr); gap:10px;">
                            <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:10px; padding:12px; text-align:center;">
                                <div style="font-size:11.5px; color:#64748b; font-weight:600;">跌破 5MA 減碼</div>
                                <div style="font-size:17px; font-weight:800; color:#0f172a; margin-top:4px;">{res['ma5']:.1f}</div>
                            </div>
                            <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:10px; padding:12px; text-align:center;">
                                <div style="font-size:11.5px; color:#64748b; font-weight:600;">跌破 10MA 出場</div>
                                <div style="font-size:17px; font-weight:800; color:#0f172a; margin-top:4px;">{res['ma10']:.1f}</div>
                            </div>
                            <div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:10px; padding:12px; text-align:center;">
                                <div style="font-size:11.5px; color:#64748b; font-weight:600;">跌破 20MA 底線</div>
                                <div style="font-size:17px; font-weight:800; color:#0f172a; margin-top:4px;">{res['ma20']:.1f}</div>
                            </div>
                        </div>
                        """, unsafe_allow_html=True)
