import yfinance as yf
import pandas as pd
import numpy as np
import requests
import urllib3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def fetch_price_data(stock_id: str, period: str = "6mo") -> tuple[pd.DataFrame, str]:
    """自動判斷上市 (.TW) 或上櫃 (.TWO) 並抓取歷史日 K 線"""
    for suffix in [".TW", ".TWO"]:
        ticker = f"{stock_id}{suffix}"
        df = yf.Ticker(ticker).history(period=period)
        if not df.empty and len(df) >= 60:
            return df, ticker
    return pd.DataFrame(), stock_id


def _parse_int_lots(val) -> float:
    try:
        s = str(val).replace(",", "").strip()
        return round(float(s) / 1000.0, 1) if s and s != "-" else 0.0
    except Exception:
        return 0.0


def _fetch_official_inst_fallback(stock_id: str) -> dict:
    """備援：直接向證交所 (TWSE) 與櫃買中心 (TPEx) 抓取近 5 個交易日三大法人買賣超"""
    result = {
        "date": "無資料",
        "foreign_1d": 0.0, "trust_1d": 0.0,
        "foreign_5d": 0.0, "trust_5d": 0.0,
        "ok": False
    }
    headers = {"User-Agent": "Mozilla/5.0"}
    tw_now = datetime.now(ZoneInfo("Asia/Taipei"))
    daily_records = []

    for offset in range(12):
        if len(daily_records) >= 5:
            break
        dt = tw_now - timedelta(days=offset)
        if dt.weekday() >= 5:
            continue

        ymd = dt.strftime("%Y%m%d")
        date_label = dt.strftime("%Y-%m-%d")
        roc_date = f"{dt.year - 1911}/{dt.strftime('%m/%d')}"

        # 1. 先查上市 (TWSE T86)
        try:
            r_twse = requests.get(
                f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ymd}&selectType=ALLBUT0999&response=json",
                headers=headers, timeout=8, verify=False
            ).json()
            if r_twse.get("stat") == "OK" and r_twse.get("data"):
                fields = r_twse.get("fields", [])
                f_idx = next((i for i, col in enumerate(fields) if "外陸資買賣超股數" in col and "不含" in col), 4)
                t_idx = next((i for i, col in enumerate(fields) if "投信買賣超股數" in col), 10)
                for row in r_twse["data"]:
                    if str(row[0]).strip() == stock_id:
                        daily_records.append({
                            "date": date_label,
                            "foreign": _parse_int_lots(row[f_idx]),
                            "trust": _parse_int_lots(row[t_idx]),
                        })
                        break
                if daily_records and daily_records[-1]["date"] == date_label:
                    continue
        except Exception:
            pass

        # 2. 再查上櫃 (TPEx)
        try:
            r_tpex = requests.get(
                f"https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&o=json&se=EW&t=D&d={roc_date}",
                headers=headers, timeout=8, verify=False
            ).json()
            rows = r_tpex.get("aaData") or []
            if not rows and r_tpex.get("tables"):
                rows = r_tpex["tables"][0].get("data", [])
            for row in rows:
                if str(row[0]).strip() == stock_id:
                    # TPEx 欄位：外資及陸資(不含外資自營商)淨買股數在 index 4，投信淨買股數在 index 10
                    f_val = _parse_int_lots(row[4]) if len(row) > 4 else 0.0
                    t_val = _parse_int_lots(row[10]) if len(row) > 10 else 0.0
                    daily_records.append({
                        "date": date_label,
                        "foreign": f_val,
                        "trust": t_val,
                    })
                    break
        except Exception:
            pass

    if daily_records:
        result["date"] = daily_records[0]["date"]
        result["foreign_1d"] = daily_records[0]["foreign"]
        result["trust_1d"] = daily_records[0]["trust"]
        result["foreign_5d"] = round(sum(x["foreign"] for x in daily_records), 1)
        result["trust_5d"] = round(sum(x["trust"] for x in daily_records), 1)
        result["ok"] = True

    return result


def fetch_institutional_data(stock_id: str, days: int = 15) -> dict:
    """抓取最新外資與投信買賣超（優先 FinMind，失敗自動切換證交所/櫃買官方備援）"""
    start_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    url = "https://api.finmindtrade.com/api/v4/data"
    params = {
        "dataset": "TaiwanStockInstitutionalInvestorsBuySell",
        "data_id": stock_id,
        "start_date": start_date,
    }
    try:
        res = requests.get(url, params=params, timeout=8).json()
        if res.get("msg") == "success" and res.get("data"):
            df = pd.DataFrame(res["data"])
            df["net_lots"] = (df["buy"] - df["sell"]) / 1000.0

            dates = sorted(df["date"].unique())
            latest_date = dates[-1]
            last_5_dates = dates[-5:]

            df_1d = df[df["date"] == latest_date]
            df_5d = df[df["date"].isin(last_5_dates)]

            f_1d = df_1d[df_1d["name"].str.contains("Foreign", na=False)]["net_lots"].sum()
            t_1d = df_1d[df_1d["name"].str.contains("Trust", na=False)]["net_lots"].sum()
            f_5d = df_5d[df_5d["name"].str.contains("Foreign", na=False)]["net_lots"].sum()
            t_5d = df_5d[df_5d["name"].str.contains("Trust", na=False)]["net_lots"].sum()

            return {
                "date": latest_date,
                "foreign_1d": round(float(f_1d), 1),
                "trust_1d": round(float(t_1d), 1),
                "foreign_5d": round(float(f_5d), 1),
                "trust_5d": round(float(t_5d), 1),
                "ok": True,
            }
    except Exception:
        pass

    return _fetch_official_inst_fallback(stock_id)


def diagnose_stock(stock_id: str) -> dict:
    """核心運算引擎：OBV 雙線 + 柱狀體 + 60日 Z-Score + 法人交叉驗證"""
    df, ticker = fetch_price_data(stock_id)
    if df.empty:
        return {"stock_id": stock_id, "error": "抓不到足夠的歷史資料（需至少 60 個交易日）"}

    # 1. 計算 OBV（藍線）與 20 日均線（黃線）
    price_diff = df["Close"].diff()
    direction = np.where(price_diff > 0, 1, np.where(price_diff < 0, -1, 0))
    df["OBV"] = (direction * df["Volume"]).cumsum()
    df["OBV_MA20"] = df["OBV"].rolling(20).mean()
    df["OBV_Hist"] = df["OBV"] - df["OBV_MA20"]

    # 2. 計算 60 日 Z-Score（判斷高檔極值或低檔恐慌）
    obv_mean_60 = df["OBV"].rolling(60).mean()
    obv_std_60 = df["OBV"].rolling(60).std().replace(0, np.nan)
    df["Z_Score"] = (df["OBV"] - obv_mean_60) / obv_std_60

    # 3. 黃線斜率（判斷走平或上揚）
    ma20_slope = df["OBV_MA20"].iloc[-1] - df["OBV_MA20"].iloc[-4]
    hist_std_20 = df["OBV_Hist"].rolling(20).std().iloc[-1]

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    close_price = round(latest["Close"], 2)
    hist_now = latest["OBV_Hist"]
    hist_prev = prev["OBV_Hist"]
    z_score = round(latest["Z_Score"], 2) if pd.notna(latest["Z_Score"]) else 0.0

    # 4. 判定 OBV 雙線與柱狀體狀態
    blue_above_yellow = latest["OBV"] > latest["OBV_MA20"]
    yellow_trend = "上揚" if ma20_slope > 0 else ("走平" if abs(ma20_slope) < hist_std_20 * 0.1 else "下彎")

    near_zero_threshold = hist_std_20 * 0.15 if pd.notna(hist_std_20) else 0
    if abs(hist_now) <= near_zero_threshold:
        hist_status = "⚪ 轉白（0 軸附近收斂）"
    elif hist_now > 0:
        hist_status = "🔴 紅柱放大" if hist_now > hist_prev else "🔴 紅柱收斂"
    else:
        hist_status = "🟢 綠柱擴大" if hist_now < hist_prev else "🟢 綠柱收斂"

    # 5. 判定極值區間
    if z_score >= 2.0:
        z_status = f"🔥 高檔極值 ({z_score})"
    elif z_score <= -2.0:
        z_status = f"❄️ 低檔恐慌 ({z_score})"
    else:
        z_status = f"正常區間 ({z_score})"

    # 6. 抓取法人籌碼並做交叉驗證
    inst = fetch_institutional_data(stock_id)
    inst_buy_5d = (inst["foreign_5d"] + inst["trust_5d"]) > 0
    inst_sell_5d = (inst["foreign_5d"] + inst["trust_5d"]) < 0

    if blue_above_yellow and hist_now > 0 and inst_buy_5d and z_score < 2.0:
        verdict = "🚀 真起攻（OBV 轉強＋法人同步買超）"
    elif z_score >= 2.0 and (inst_sell_5d or hist_now < hist_prev):
        verdict = "⚠️ 高檔出貨警戒（OBV 極值＋籌碼鬆動）"
    elif (not blue_above_yellow) and inst_buy_5d:
        verdict = "🪤 假偷買 / 套牢攤平（OBV 偏弱但法人零星買）"
    elif z_score <= -2.0:
        verdict = "🧊 低檔恐慌區（觀察止穩，勿盲目追空）"
    elif abs(hist_now) <= near_zero_threshold:
        verdict = "⏸️ 動能收斂觀望（等待方向表態）"
    elif blue_above_yellow:
        verdict = "📈 偏多防守（OBV 在黃線上，守均線續抱）"
    else:
        verdict = "📉 偏空弱勢（OBV 在黃線下，反彈看壓）"

    return {
        "stock_id": ticker,
        "date": df.index[-1].strftime("%Y-%m-%d"),
        "close": close_price,
        "obv_relation": f"藍線在黃線{'之上' if blue_above_yellow else '之下'}（黃線{yellow_trend}）",
        "hist_status": hist_status,
        "z_status": z_status,
        "inst_date": inst["date"],
        "foreign_1d": inst["foreign_1d"],
        "trust_1d": inst["trust_1d"],
        "foreign_5d": inst["foreign_5d"],
        "trust_5d": inst["trust_5d"],
        "verdict": verdict,
        "blue_above_yellow": blue_above_yellow,
        "near_zero_threshold": near_zero_threshold,
        # 確保排序、濾除空值並只取最後 60 交易日
        "chart_df": df.sort_index().dropna(subset=["Close", "OBV"]).tail(60)[["Close", "OBV", "OBV_MA20", "OBV_Hist"]].copy(),
    }