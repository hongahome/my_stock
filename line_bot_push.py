import json
import os
import requests
import yfinance as yf
import pandas as pd
from datetime import datetime

def push_line_message(user_id, message_text):
    access_token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token}"
    }
    data = {
        "to": user_id,
        "messages": [{"type": "text", "text": message_text}]
    }
    response = requests.post(url, headers=headers, json=data)
    if response.status_code == 200:
        print(f"成功推播給 {user_id}")
    else:
        print(f"推播失敗: {response.text}")

def generate_market_report():
    report = "🌅【台美股早安戰報與夜盤總結】\n"
    report += "====================\n"

    # 1. 抓取美股夜盤關鍵指標
    us_tickers = {
        "^SOX": "費城半導體",
        "^IXIC": "那斯達克",
        "TSM": "台積電ADR",
        "NVDA": "輝達(NVDA)",
        "^TNX": "美債10Y"
    }
    try:
        us_data = yf.download(list(us_tickers.keys()), period="2d", progress=False, auto_adjust=True)
        if not us_data.empty and "Close" in us_data.columns:
            us_close = us_data["Close"]
            report += "🇺🇸 <b>美股夜盤與重點標的表現：</b>\n"
            for sym, name in us_tickers.items():
                if sym in us_close.columns and len(us_close[sym].dropna()) >= 2:
                    s = us_close[sym].dropna()
                    curr = float(s.iloc[-1])
                    prev = float(s.iloc[-2])
                    chg = (curr - prev) / prev * 100 if prev != 0 else 0
                    val_str = f"{curr:.2f}%" if sym == "^TNX" else f"{curr:,.2f}"
                    report += f"• {name}：{val_str} ({chg:+.2f}%)\n"
            report += "--------------------\n"
    except Exception as e:
        report += "🇺🇸 美股數據抓取中...\n--------------------\n"

    # 2. 讀取追蹤清單並跑簡易量化摘要
    watchlist = []
    if os.path.exists("watchlist.json"):
        try:
            with open("watchlist.json", "r", encoding="utf-8") as f:
                watchlist = json.load(f)
        except Exception:
            pass

    if not watchlist:
        watchlist = ["1303", "3105", "8046", "2368", "3081"]

    # 下載台股清單
    tw_syms = [f"{c}.TW" if not c.endswith(('.TW', '.TWO')) else c for c in watchlist]
    # 為了保證上櫃也能抓到，嘗試自動對應
    try:
        tw_data = yf.download(tw_syms, period="5d", progress=False, auto_adjust=True)
        c_df = tw_data["Close"] if isinstance(tw_data.columns, pd.MultiIndex) else tw_data[["Close"]]
        
        report += "🇹🇼 <b>追蹤清單即時狀態摘要：</b>\n"
        for code in watchlist:
            # 尋找對應欄位
            matched_col = None
            for col in c_df.columns:
                if code in str(col):
                    matched_col = col
                    break
            if matched_col is not None and not c_df[matched_col].dropna().empty:
                series = c_df[matched_col].dropna()
                px = float(series.iloc[-1])
                prev_px = float(series.iloc[-2]) if len(series) >= 2 else px
                chg_pct = (px - prev_px) / prev_px * 100 if prev_px != 0 else 0
                
                # 簡單均線判斷
                ma5 = float(series.tail(5).mean()) if len(series) >= 5 else px
                status = "🟢 站上短均" if px >= ma5 else "🔴 短均之下"
                report += f"• <b>{code}</b>：{px:.1f} ({chg_pct:+.2f}%) ｜ {status}\n"
            else:
                report += f"• <b>{code}</b>：資料同步中\n"
    except Exception:
        report += "🇹🇼 台股清單數據載入中...\n"

    report += "====================\n"
    report += "🔗 <b>完整互動戰情室：</b>\nhttps://mystock-npcj2y23s73k5uwumvs8qj.streamlit.app/"
    return report

if __name__ == "__main__":
    user_id = os.getenv("LINE_USER_ID")
    if user_id:
        message = generate_market_report()
        push_line_message(user_id, message)
    else:
        print("尚未設定 LINE_USER_ID")
