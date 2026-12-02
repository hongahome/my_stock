import json
import os
import requests
import yfinance as yf
import pandas as pd
from datetime import datetime, timezone, timedelta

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

def generate_morning_report():
    """ 早上 8:15 發送：美股夜盤與追蹤清單簡易快照 """
    report = "🌅【台美股早安戰報與夜盤總結】\n"
    report += "====================\n"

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
    except Exception:
        report += "🇺🇸 美股數據抓取中...\n--------------------\n"

    watchlist = []
    if os.path.exists("watchlist.json"):
        try:
            with open("watchlist.json", "r", encoding="utf-8") as f:
                watchlist = json.load(f)
        except Exception:
            pass
    if not watchlist:
        watchlist = ["1303", "3105", "8046", "2368", "3081"]

    tw_syms = [f"{c}.TW" for c in watchlist]
    try:
        tw_data = yf.download(tw_syms, period="5d", progress=False, auto_adjust=True)
        c_df = tw_data["Close"] if isinstance(tw_data.columns, pd.MultiIndex) else tw_data[["Close"]]
        
        report += "🇹🇼 <b>追蹤清單即時狀態摘要：</b>\n"
        for code in watchlist:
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

def generate_afternoon_report():
    """ 下午 4:30 發送：盤後個股進階量化診斷與多空評級 """
    from swing_diag_engine import run_swing_diagnosis
    
    report = "🤖【台美股盤後量化戰情室戰報】\n"
    report += "====================\n"

    watchlist = []
    if os.path.exists("watchlist.json"):
        try:
            with open("watchlist.json", "r", encoding="utf-8") as f:
                watchlist = json.load(f)
        except Exception:
            pass
    if not watchlist:
        watchlist = ["1303", "3105", "8046", "2368", "3081"]

    mkt_env_recorded = False
    for code in watchlist:
        res = run_swing_diagnosis(code)
        if res.get("status") == "OK":
            if not mkt_env_recorded:
                report += f"🌍 大盤環境：{res.get('mkt_env', 'N/A')}\n"
                report += "--------------------\n"
                mkt_env_recorded = True

            name = res.get("name", code)
            px = res.get("px", 0)
            chg = res.get("chg_pct", 0)
            title = res.get("title", "")
            report += f"📌 【{code} {name}】 報價：{px:,.2f} ({chg:+.2f}%)\n"
            report += f"   狀態：{title}\n"
            signals = res.get("smart_money_signals", [])
            if signals:
                report += f"   💡 亮點：{signals[0]}\n"
            report += "--------------------\n"
        else:
            report += f"📌 標的 {code} 讀取狀態：資料準備中\n--------------------\n"

    report += "\n🔗 <b>戰情室完整網頁：</b>\nhttps://mystock-npcj2y23s73k5uwumvs8qj.streamlit.app/"
    return report

if __name__ == "__main__":
    user_id = os.getenv("LINE_USER_ID")
    if not user_id:
        print("尚未設定 LINE_USER_ID")
        exit()

    # 取得台灣時間 (UTC+8)
    tw_now = datetime.now(timezone(timedelta(hours=8)))
    current_hour = tw_now.hour

    # 簡單用時間判斷：若在 12 點以前觸發則發送早安戰報，12 點以後則發送下午盤後戰報
    if current_hour < 12:
        print("執行發送：早安戰報")
        message = generate_morning_report()
    else:
        print("執行發送：盤後量化戰報")
        message = generate_afternoon_report()

    push_line_message(user_id, message)
