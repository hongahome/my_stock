import os
import io
import csv
import json
import math
import ssl
import sqlite3
import smtplib
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from email.mime.text import MIMEText
from email.header import Header

# 參數設定（Email 相關）
SENDER_EMAIL = "hongahome@gmail.com"
APP_PASSWORD = "fhmw fwmk xjoc ryen"
RECEIVER_EMAIL = "hongahome@gmail.com"

ctx = ssl._create_unverified_context()

def post_csv(url, payload):
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    with urllib.request.urlopen(req, context=ctx, timeout=15) as resp:
        raw = resp.read()
        for enc in ["cp950", "big5", "utf-8"]:
            try:
                return raw.decode(enc)
            except Exception:
                continue
    return ""

def bs_gamma(S, K, T, r, sigma):
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.0
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    pdf = math.exp(-0.5 * d1 ** 2) / math.sqrt(2.0 * math.pi)
    return pdf / (S * sigma * math.sqrt(T))

def get_days_to_expiry(dt):
    wd = dt.weekday()
    if wd == 0: return 2.0
    if wd == 1: return 1.0
    if wd == 2: return 2.0
    if wd == 3: return 1.0
    return 3.0

def generate_report_content() -> tuple[str, int, int, int, int, float, str]:
    """核心統一計算邏輯：抓取真實數據並計算撐壓，絕不捏造"""
    q_date = ""
    txf_f_oi, txf_f_diff, mtx_inst_oi = 0, 0, 0
    mtx_total_oi, txf_close = 0, 0
    tw_now = datetime.now(ZoneInfo("Asia/Taipei"))

    for i in range(5):
        d = tw_now - timedelta(days=i)
        if d.weekday() >= 5: continue
        q_date = d.strftime("%Y/%m/%d")
        
        csv_fut = post_csv("https://www.taifex.com.tw/cht/3/futContractsDateDown", {
            "queryStartDate": q_date, "queryEndDate": q_date, "commodityId": ""
        })
        if not csv_fut or "臺股期貨" not in csv_fut:
            continue

        for row in csv.reader(io.StringIO(csv_fut)):
            if len(row) < 14: continue
            if "臺股期貨" in row[1] and "外資" in row[2]:
                txf_f_diff = int(row[7].replace(",", ""))
                txf_f_oi = int(row[13].replace(",", ""))
            elif "小型臺指期貨" in row[1] and row[2].strip() in ["自營商", "投信", "外資及陸資"]:
                mtx_inst_oi += int(row[13].replace(",", ""))

        csv_daily_fut = post_csv("https://www.taifex.com.tw/cht/3/futDataDown", {
            "down_type": "1", "queryStartDate": q_date, "queryEndDate": q_date, "commodity_id": "all"
        })
        max_tx_vol = -1
        for row in csv.reader(io.StringIO(csv_daily_fut)):
            if len(row) < 18: continue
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
        if txf_close > 0:
            break

    if txf_close == 0:
        raise RuntimeError("【錯誤】無法從期交所取得有效收盤價，資料可能尚未更新或連線失敗，絕不捏造數據。")

    retail_mtx_net = -mtx_inst_oi
    retail_ratio = (retail_mtx_net / mtx_total_oi * 100) if mtx_total_oi > 0 else 0

    csv_opt = post_csv("https://www.taifex.com.tw/cht/3/optDataDown", {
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

    if not call_oi_map and not put_oi_map:
        raise RuntimeError(f"【錯誤】無法取得 {q_date} 的選擇權未平倉數據，停止執行。")

    d_obj = datetime.strptime(q_date, "%Y/%m/%d")
    rem_days = get_days_to_expiry(d_obj)
    T_rem = rem_days / 252.0
    sigma_est, r_rate = 0.22, 0.015

    small_c_gex, small_p_gex = {}, {}
    big_c_gex, big_p_gex = {}, {}
    net_gex_total = 0.0

    all_strikes = sorted(list(set(list(call_oi_map.keys()) + list(put_oi_map.keys()))))
    for k in all_strikes:
        g = bs_gamma(txf_close, k, T_rem, r_rate, sigma_est)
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
    prev_gex, closest_flip = None, None
    min_dist = 999999
    for test_s in range(scan_low, scan_high, 25):
        g_sum = sum((call_oi_map.get(k, 0) - put_oi_map.get(k, 0)) * bs_gamma(test_s, k, T_rem, r_rate, sigma_est) for k in all_strikes)
        if prev_gex is not None and ((prev_gex < 0 and g_sum >= 0) or (prev_gex >= 0 and g_sum < 0)):
            if abs(test_s - txf_close) < min_dist:
                min_dist = abs(test_s - txf_close)
                closest_flip = test_s
        prev_gex = g_sum

    same_sign_str = "正 Gamma" if net_gex_total >= 0 else "負 Gamma"
    if closest_flip:
        bull_bear_line = closest_flip
        flip_display = f"{closest_flip:,}（站上轉正 / 跌破轉負）"
        line_source = "Gamma Flip（造市商正負 Gamma 翻轉臨界點）"
    else:
        bull_bear_line = int(round(((sc_wall + sp_wall) / 2.0) / 25.0) * 25)
        flip_display = f"維持 {same_sign_str}"
        line_source = "小區間 Wall 籌碼平衡中樞"

    curr_bias = "📈 收盤在分界【之上】，偏多控盤" if txf_close >= bull_bear_line else "📉 收盤在分界【之下】，偏空防守"
    gex_regime = "正 Gamma（區間震盪）" if net_gex_total >= 0 else "負 Gamma（波動放大）"
    pc_ratio = (tot_p / tot_c * 100) if tot_c > 0 else 0
    expiry_note = f"距結算 {rem_days:.0f} 天" + (" 🔥末日輪" if rem_days <= 1.0 else "")

    lines = [
        f"🎯 【明日明確多空分界點】：{bull_bear_line:,}",
        f"👉 判定狀態：{curr_bias}（收盤 {txf_close:,.0f}）",
        f"📌 分界依據：{line_source}",
        f"⏳ 結算加權：{expiry_note}",
        "=" * 54,
        "🔹 【小區間】當日短線緊湊防線（±600 點內）：",
        f"   🧱 短線壓力（Small Call Wall）：{sc_wall:,}（未平倉 {call_oi_map.get(sc_wall, 0):,} 口）",
        f"   🛡️ 短線支撐（Small Put Wall） ：{sp_wall:,}（未平倉 {put_oi_map.get(sp_wall, 0):,} 口）",
        "-" * 54,
        "🔸 【大區間】波段極限防守牆（±1,500 點內）：",
        f"   🧱 波段天花板（Big Call Wall）：{bc_wall:,}（未平倉 {call_oi_map.get(bc_wall, 0):,} 口）",
        f"   🛡️ 波段地板支撐（Big Put Wall）：{bp_wall:,}（未平倉 {put_oi_map.get(bp_wall, 0):,} 口）",
        "=" * 54,
        f"⚡ 淨 Gamma 狀態            ：{net_gex_total:+.2f} 億｜{gex_regime}",
        f"🔀 Gamma Flip（波動翻轉點） ：{flip_display}",
        f"⚖️ 選擇權 P/C Ratio         ：{pc_ratio:.1f}%",
        "-" * 54,
        f"🏦 外資大台未平倉淨口數：{txf_f_oi:+,d} 口（單日增減 {txf_f_diff:+,d} 口）",
        f"🐑 散戶小台多空比      ：{retail_ratio:+.1f}%（散戶淨部位 {retail_mtx_net:+,d} 口）",
        f"📅 基準日期：{q_date}｜鎖定契約：{near_c}"
    ]
    return "\n".join(lines), sc_wall, sp_wall, bc_wall, bp_wall, net_gex_total, q_date


def send_email(content: str, sc: int, sp: int, bc: int, bp: int):
    msg = MIMEText(content, "plain", "utf-8")
    msg["Subject"] = Header(f"【台指撐壓】小區間 {sp}~{sc}｜大區間 {bp}~{bc}", "utf-8")
    msg["From"] = SENDER_EMAIL
    msg["To"] = RECEIVER_EMAIL

    server = smtplib.SMTP_SSL("smtp.gmail.com", 465)
    server.login(SENDER_EMAIL, APP_PASSWORD)
    server.sendmail(SENDER_EMAIL, [RECEIVER_EMAIL], msg.as_string())
    server.quit()
    print("✅ 電腦端 Email 發送成功！")


if __name__ == "__main__":
    report_text, sc, sp, bc, bp, net_g, q_date = generate_report_content()
    print(report_text)
    send_email(report_text, sc, sp, bc, bp)
