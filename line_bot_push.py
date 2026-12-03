import json
import os
import ssl
import csv
import io
import math
import urllib.request
import urllib.parse
import requests
import yfinance as yf
import pandas as pd
from datetime import datetime, timezone, timedelta

CTX = ssl._create_unverified_context()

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

def _post_taifex_csv(url, payload):
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
    )
    with urllib.request.urlopen(req, context=CTX, timeout=15) as resp:
        raw = resp.read()
        for enc in ["cp950", "big5", "utf-8"]:
            try:
                return raw.decode(enc)
            except Exception:
                continue
    return ""

def _bs_gamma(S, K, T, r, sigma):
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.0
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    pdf = math.exp(-0.5 * d1 ** 2) / math.sqrt(2.0 * math.pi)
    return pdf / (S * sigma * math.sqrt(T))

def _get_days_to_expiry(dt):
    wd = dt.weekday()
    if wd == 0: return 2.0
    if wd == 1: return 1.0
    if wd == 2: return 2.0
    if wd == 3: return 1.0
    return 3.0

def get_taifex_gamma_summary(tw_now):
    """ 雲端即時抓取期交所資料，計算台指 Gamma 多空分界與大小區間防線 """
    try:
        for i in range(6):
            d = tw_now - timedelta(days=i)
            if d.weekday() >= 5:
                continue
            q_date = d.strftime("%Y/%m/%d")

            csv_fut = _post_taifex_csv("https://www.taifex.com.tw/cht/3/futContractsDateDown", {
                "queryStartDate": q_date, "queryEndDate": q_date, "commodityId": ""
            })
            if not csv_fut or "臺股期貨" not in csv_fut:
                continue

            txf_f_oi, txf_f_diff, mtx_inst_oi = 0, 0, 0
            for row in csv.reader(io.StringIO(csv_fut)):
                if len(row) < 14:
                    continue
                if "臺股期貨" in row[1] and "外資" in row[2]:
                    txf_f_diff = int(row[7].replace(",", ""))
                    txf_f_oi = int(row[13].replace(",", ""))
                elif "小型臺指期貨" in row[1] and row[2].strip() in ["自營商", "投信", "外資及陸資"]:
                    mtx_inst_oi += int(row[13].replace(",", ""))

            csv_daily_fut = _post_taifex_csv("https://www.taifex.com.tw/cht/3/futDataDown", {
                "down_type": "1", "queryStartDate": q_date, "queryEndDate": q_date, "commodity_id": "all"
            })
            mtx_total_oi, txf_close, max_tx_vol = 0, 0.0, -1
            for row in csv.reader(io.StringIO(csv_daily_fut)):
                if len(row) < 18:
                    continue
                if row[1].strip() == "MTX" and "一般" in row[17]:
                    if row[11].strip().isdigit():
                        mtx_total_oi += int(row[11].strip())
                elif row[1].strip() == "TX" and "一般" in row[17]:
                    try:
                        vol = int(row[9].strip()) if row[9].strip().isdigit() else 0
                        c_val = float(row[6].strip())
                        if vol > max_tx_vol:
                            max_tx_vol = vol
                            txf_close = c_val
                    except Exception:
                        pass

            if txf_close <= 0:
                continue

            retail_mtx_net = -mtx_inst_oi
            retail_ratio = (retail_mtx_net / mtx_total_oi * 100) if mtx_total_oi > 0 else 0.0

            csv_opt = _post_taifex_csv("https://www.taifex.com.tw/cht/3/optDataDown", {
                "down_type": "1", "queryStartDate": q_date, "queryEndDate": q_date, "commodity_id": "TXO"
            })
            opt_rows = list(csv.reader(io.StringIO(csv_opt)))
            call_oi_map, put_oi_map = {}, {}
            tot_c, tot_p = 0, 0
            near_c = ""

            if opt_rows:
                header = [h.strip() for h in opt_rows[0]]
                idx_code = next((idx for idx, h in enumerate(header) if "契約" in h), 1)
                idx_month = next((idx for idx, h in enumerate(header) if "到期月份" in h), 2)
                idx_strike = next((idx for idx, h in enumerate(header) if "履約價" in h), 3)
                idx_cp = next((idx for idx, h in enumerate(header) if "買賣權" in h), 4)
                idx_oi = next((idx for idx, h in enumerate(header) if "未沖銷契約數" in h), 11)
                idx_sess = next((idx for idx, h in enumerate(header) if "交易時段" in h), 17)

                contract_oi = {}
                for row in opt_rows[1:]:
                    if len(row) > idx_sess and row[idx_code].strip() == "TXO" and "一般" in row[idx_sess]:
                        m = row[idx_month].strip()
                        oi_s = row[idx_oi].strip().replace(",", "")
                        contract_oi[m] = contract_oi.get(m, 0) + (int(oi_s) if oi_s.isdigit() else 0)

                recent_contracts = sorted(list(contract_oi.keys()))[:2]
                near_c = max(recent_contracts, key=lambda x: contract_oi[x]) if recent_contracts else ""

                for row in opt_rows[1:]:
                    if len(row) > idx_sess and row[idx_code].strip() == "TXO" and "一般" in row[idx_sess] and row[idx_month].strip() == near_c:
                        try:
                            strike = int(float(row[idx_strike].strip()))
                            cp = row[idx_cp].strip()
                            oi_str = row[idx_oi].strip().replace(",", "")
                            oi = int(oi_str) if oi_str.isdigit() else 0
                            if cp in ["Call", "買權"]:
                                call_oi_map[strike] = oi
                                tot_c += oi
                            elif cp in ["Put", "賣權"]:
                                put_oi_map[strike] = oi
                                tot_p += oi
                        except Exception:
                            continue

            rem_days = _get_days_to_expiry(d)
            T_rem = rem_days / 252.0
            sigma_est = 0.22
            r_rate = 0.015

            small_c_gex, small_p_gex = {}, {}
            big_c_gex, big_p_gex = {}, {}
            net_gex_total = 0.0

            all_strikes = sorted(list(set(list(call_oi_map.keys()) + list(put_oi_map.keys()))))
            for k in all_strikes:
                g = _bs_gamma(txf_close, k, T_rem, r_rate, sigma_est)
                c_oi = call_oi_map.get(k, 0)
                p_oi = put_oi_map.get(k, 0)
                c_gex = c_oi * g * (txf_close ** 2) * 0.01 * 50 / 1e8
                p_gex = p_oi * g * (txf_close ** 2) * 0.01 * 50 / 1e8
                if (txf_close - 100) <= k <= (txf_close + 600): small_c_gex[k] = c_gex
                if (txf_close - 600) <= k <= (txf_close + 100): small_p_gex[k] = p_gex
                if (txf_close - 200) <= k <= (txf_close + 1500): big_c_gex[k] = c_gex
                if (txf_close - 1500) <= k <= (txf_close + 200): big_p_gex[k] = p_gex
                net_gex_total += (c_gex - p_gex)

            sc_wall = max(small_c_gex, key=small_c_gex.get) if small_c_gex else int(txf_close + 200)
            sp_wall = max(small_p_gex, key=small_p_gex.get) if small_p_gex else int(txf_close - 200)
            bc_wall = max(big_c_gex, key=big_c_gex.get) if big_c_gex else int(txf_close + 500)
            bp_wall = max(big_p_gex, key=big_p_gex.get) if big_p_gex else int(txf_close - 500)

            scan_low, scan_high = int(txf_close * 0.85), int(txf_close * 1.15)
            prev_gex, closest_flip, min_dist = None, None, 999999
            for test_s in range(scan_low, scan_high, 25):
                g_sum = sum((call_oi_map.get(k, 0) - put_oi_map.get(k, 0)) * _bs_gamma(test_s, k, T_rem, r_rate, sigma_est) for k in all_strikes)
                if prev_gex is not None and ((prev_gex < 0 and g_sum >= 0) or (prev_gex >= 0 and g_sum < 0)):
                    if abs(test_s - txf_close) < min_dist:
                        min_dist = abs(test_s - txf_close)
                        closest_flip = test_s
                prev_gex = g_sum

            if closest_flip:
                bull_bear_line = closest_flip
            else:
                bull_bear_line = int(round(((sc_wall + sp_wall) / 2.0) / 25.0) * 25)

            curr_bias = "📈 偏多控盤（分界之上）" if txf_close >= bull_bear_line else "📉 偏空防守（分界之下）"
            gex_regime = "正Gamma（震盪）" if net_gex_total >= 0 else "負Gamma（波動放大）"
            pc_ratio = (tot_p / tot_c * 100) if tot_c > 0 else 0.0
            expiry_note = f"距結算 {rem_days:.0f} 天" + (" 🔥末日輪" if rem_days <= 1.0 else "")

            lines = [
                "🇹🇼 台指 Gamma 多空區間防線：",
                f"🎯 多空分界點：{bull_bear_line:,}",
                f"👉 結構狀態：{curr_bias}（收 {txf_close:,.0f}）",
                f"🔹 小區間：{sp_wall:,} ～ {sc_wall:,}",
                f"🔸 大區間：{bp_wall:,} ～ {bc_wall:,}",
                f"⚡ 淨Gamma：{net_gex_total:+.2f}億｜{gex_regime}",
                f"⚖️ P/C Ratio：{pc_ratio:.1f}%｜{expiry_note}",
                f"🏦 外資大台：{txf_f_oi:+,d}口 ({txf_f_diff:+,d})",
                f"🐑 散戶小台：{retail_ratio:+.1f}% ({retail_mtx_net:+,d}口)",
                f"📅 基準日：{q_date}（契約 {near_c}）"
            ]
            return "\n".join(lines) + "\n"
    except Exception as e:
        print(f"TAIFEX 抓取異常: {e}")

    return "🇹🇼 台指 Gamma 數據同步中（期交所暫無回應）\n"

def generate_morning_report(tw_now):
    """ 早上 8:15 發送：美股夜盤與大盤 Gamma 多空區間 """
    report = "🌅【台美股早安戰報與大盤區間】\n"
    report += "====================\n"

    us_tickers = {
        "^SOX": "費城半導體",
        "^IXIC": "那斯達克",
        "TSM": "台積電ADR",
        "NVDA": "輝達(NVDA)",
        "^TNX": "美債10Y"
    }
    try:
        us_data = yf.download(list(us_tickers.keys()), period="5d", progress=False, auto_adjust=True)
        if not us_data.empty and "Close" in us_data.columns:
            us_close = us_data["Close"]
            report += "🇺🇸 美股夜盤與重點標的表現：\n"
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

    report += get_taifex_gamma_summary(tw_now)
    report += "====================\n"
    report += "🔗 完整互動戰情室：\nhttps://mystock-npcj2y23s73k5uwumvs8qj.streamlit.app/"
    return report

def generate_afternoon_report():
    """ 下午 16:15 發送：盤後個股進階量化診斷與多空評級 """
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

    report += "\n🔗 戰情室完整網頁：\nhttps://mystock-npcj2y23s73k5uwumvs8qj.streamlit.app/"
    return report

if __name__ == "__main__":
    user_id = os.getenv("LINE_USER_ID")
    if not user_id:
        print("尚未設定 LINE_USER_ID")
        exit()

    tw_now = datetime.now(timezone(timedelta(hours=8)))
    current_hour = tw_now.hour

    if current_hour < 12:
        print("執行發送：早安戰報")
        message = generate_morning_report(tw_now)
    else:
        print("執行發送：盤後量化戰報")
        message = generate_afternoon_report()

    push_line_message(user_id, message)
