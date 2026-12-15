import os
import io
import csv
import math
import ssl
import sqlite3
import smtplib
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, date
import urllib.error
import time
from zoneinfo import ZoneInfo
from email.mime.text import MIMEText
from email.header import Header

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "tw_stock_cache.db")

SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "hongahome@gmail.com")
APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
RECEIVER_EMAIL = os.environ.get("RECEIVER_EMAIL", "hongahome@gmail.com")

ctx = ssl._create_unverified_context()


def post_csv(url, payload, retries=3, timeout=30):
    data = urllib.parse.urlencode(payload).encode("utf-8")
    last_exc = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url, data=data,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
        )
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
                raw = resp.read()
                for enc in ["cp950", "big5", "utf-8"]:
                    try:
                        return raw.decode(enc)
                    except Exception:
                        continue
            return ""
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise RuntimeError(f"[TAIFEX endpoint error] {url} HTTP {exc.code}: {exc.reason}") from exc
            last_exc = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_exc = exc
        if attempt < retries - 1:
            time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"[TAIFEX endpoint error] {url} failed after {retries} retries: {last_exc}") from last_exc


def bs_gamma(S, K, T, r, sigma):
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.0
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    pdf = math.exp(-0.5 * d1 ** 2) / math.sqrt(2.0 * math.pi)
    return pdf / (S * sigma * math.sqrt(T))


def get_contract_expiry(contract_name: str):
    """推算台指選擇權契約的結算日（該月第 N 個週三；月選為第 3 個週三）"""
    c = contract_name.strip()
    if len(c) < 6 or not c[:6].isdigit():
        return None
    year = int(c[:4])
    month = int(c[4:6])

    # 找出該月所有的週三 (weekday == 2)
    d = date(year, month, 1)
    wednesdays = []
    while d.month == month:
        if d.weekday() == 2:
            wednesdays.append(d)
        d += timedelta(days=1)

    if "W" in c:
        try:
            w_idx = int(c.split("W")[1]) - 1
            if 0 <= w_idx < len(wednesdays):
                return wednesdays[w_idx]
        except Exception:
            return None
    else:
        # 月選為第 3 個週三
        if len(wednesdays) >= 3:
            return wednesdays[2]
    return None


def get_days_to_expiry(dt: datetime, contract_name: str) -> float:
    """精準計算距結算日天數（至少回傳 1.0 天）"""
    exp = get_contract_expiry(contract_name)
    if exp:
        diff = (exp - dt.date()).days
        return float(max(1, diff))
    if "W" not in contract_name:
        return 10.0
    return 3.0


def find_best_oi_wall(oi_map: dict, low_bound: float, high_bound: float) -> int:
    """在指定價格區間內，直接找未平倉量（OI）最大的真實籌碼牆"""
    filtered = {k: v for k, v in oi_map.items() if low_bound <= k <= high_bound and v > 0}
    if not filtered:
        return 0
    return max(filtered, key=filtered.get)


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS txo_gamma_levels (
            trade_date TEXT PRIMARY KEY,
            txf_close REAL,
            bull_bear_line REAL,
            small_call REAL,
            small_put REAL,
            big_call REAL,
            big_put REAL,
            net_gamma_billion REAL,
            pc_ratio REAL,
            foreign_oi INTEGER,
            retail_ratio REAL
        )
    """)
    conn.commit()
    conn.close()


def calculate_taifex_data() -> dict:
    q_date = ""
    txf_f_oi, txf_f_diff, mtx_inst_oi = 0, 0, 0
    mtx_total_oi, txf_close = 0, 0.0
    tw_now = datetime.now(ZoneInfo("Asia/Taipei"))

    for i in range(5):
        d = tw_now - timedelta(days=i)
        if d.weekday() >= 5:
            continue
        q_date = d.strftime("%Y/%m/%d")

        csv_fut = post_csv("https://www.taifex.com.tw/cht/3/futContractsDateDown", {
            "queryStartDate": q_date, "queryEndDate": q_date, "commodityId": ""
        })
        if not csv_fut or "臺股期貨" not in csv_fut:
            continue

        txf_f_oi, txf_f_diff, mtx_inst_oi = 0, 0, 0
        for row in csv.reader(io.StringIO(csv_fut)):
            if len(row) < 14:
                continue
            prod = row[1].strip()
            ident = row[2].strip()
            if prod == "臺股期貨" and "外資" in ident:
                txf_f_diff = int(row[7].replace(",", ""))
                txf_f_oi = int(row[13].replace(",", ""))
            elif prod == "小型臺指期貨" and ident in ["自營商", "投信", "外資及陸資"]:
                mtx_inst_oi += int(row[13].replace(",", ""))

        csv_daily_fut = post_csv("https://www.taifex.com.tw/cht/3/futDataDown", {
            "down_type": "1", "queryStartDate": q_date, "queryEndDate": q_date, "commodity_id": "all"
        })
        max_tx_vol = -1
        mtx_total_oi = 0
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
        if txf_close > 0:
            break

    if txf_close <= 0:
        raise RuntimeError("【數據異常】無法從期交所取得有效臺指期收盤價，資料尚未更新或連線失敗。")

    d_obj = datetime.strptime(q_date, "%Y/%m/%d")
    retail_mtx_net = -mtx_inst_oi
    retail_ratio = (retail_mtx_net / mtx_total_oi * 100) if mtx_total_oi > 0 else 0.0

    csv_opt = post_csv("https://www.taifex.com.tw/cht/3/optDataDown", {
        "down_type": "1", "queryStartDate": q_date, "queryEndDate": q_date, "commodity_id": "TXO"
    })
    opt_rows = list(csv.reader(io.StringIO(csv_opt)))
    call_oi_map, put_oi_map = {}, {}
    tot_c, tot_p = 0, 0
    active_contracts = []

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
                # 自動剔除當日已結算或過期的契約
                exp_date = get_contract_expiry(m)
                if exp_date and exp_date <= d_obj.date():
                    continue
                oi_s = row[idx_oi].strip().replace(",", "")
                contract_oi[m] = contract_oi.get(m, 0) + (int(oi_s) if oi_s.isdigit() else 0)

        # 取未結算且未平倉量前 2 大的主力契約合併計算
        active_contracts = [
            m for m, _ in sorted(contract_oi.items(), key=lambda x: x[1], reverse=True)[:2]
        ]

        for row in opt_rows[1:]:
            if len(row) > idx_sess and row[idx_code].strip() == "TXO" and "一般" in row[idx_sess] and row[idx_month].strip() in active_contracts:
                try:
                    strike = int(float(row[idx_strike].strip()))
                    cp = row[idx_cp].strip()
                    oi_str = row[idx_oi].strip().replace(",", "")
                    oi = int(oi_str) if oi_str.isdigit() else 0
                    if cp in ["Call", "買權"]:
                        call_oi_map[strike] = call_oi_map.get(strike, 0) + oi
                        tot_c += oi
                    elif cp in ["Put", "賣權"]:
                        put_oi_map[strike] = put_oi_map.get(strike, 0) + oi
                        tot_p += oi
                except Exception:
                    continue

    if not call_oi_map and not put_oi_map:
        raise RuntimeError(f"【數據異常】無法取得 {q_date} 的有效 TXO 選擇權未平倉數據。")

    near_c = " + ".join(active_contracts)
    rem_days = get_days_to_expiry(d_obj, active_contracts[0] if active_contracts else "")
    T_rem = rem_days / 252.0
    sigma_est, r_rate = 0.22, 0.015

    small_span = max(700, int(txf_close * 0.02))
    big_span = max(2000, int(txf_close * 0.055))

    net_gex_total = 0.0
    all_strikes = sorted(list(set(list(call_oi_map.keys()) + list(put_oi_map.keys()))))
    for k in all_strikes:
        g = bs_gamma(txf_close, k, T_rem, r_rate, sigma_est)
        c_oi = call_oi_map.get(k, 0)
        p_oi = put_oi_map.get(k, 0)
        c_gex = c_oi * g * (txf_close ** 2) * 0.01 * 50 / 1e8
        p_gex = p_oi * g * (txf_close ** 2) * 0.01 * 50 / 1e8
        net_gex_total += (c_gex - p_gex)

    # 1. 小區間：直接以區間內未平倉量最大找真實撐壓牆
    sc_wall = find_best_oi_wall(call_oi_map, txf_close + 50, txf_close + small_span)
    sp_wall = find_best_oi_wall(put_oi_map, txf_close - small_span, txf_close - 50)

    if not sc_wall or not sp_wall:
        raise RuntimeError(f"【數據異常】{q_date} 選擇權短線區間履約價數據不足。")

    # 2. 大區間：在小區間外圍找未平倉量最大的波段天花板與地板
    bc_wall = find_best_oi_wall(call_oi_map, sc_wall + 50, txf_close + big_span) or int(sc_wall + 500)
    bp_wall = find_best_oi_wall(put_oi_map, txf_close - big_span, sp_wall - 50) or int(sp_wall - 500)

    # 計算 Gamma Flip
    scan_low, scan_high = int(txf_close * 0.85), int(txf_close * 1.15)
    prev_gex, closest_flip = None, None
    min_dist = 999999
    for test_s in range(scan_low, scan_high, 25):
        g_sum = sum(
            (call_oi_map.get(k, 0) - put_oi_map.get(k, 0)) * bs_gamma(test_s, k, T_rem, r_rate, sigma_est)
            for k in all_strikes
        )
        if prev_gex is not None and ((prev_gex < 0 and g_sum >= 0) or (prev_gex >= 0 and g_sum < 0)):
            if abs(test_s - txf_close) < min_dist:
                min_dist = abs(test_s - txf_close)
                closest_flip = test_s
        prev_gex = g_sum

    pc_ratio = (tot_p / tot_c * 100) if tot_c > 0 else 0.0
    is_call_pressure = (net_gex_total >= 0) and (pc_ratio < 80.0) and (txf_f_oi < -25000)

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
    if is_call_pressure:
        gex_regime = "⚠️ 假正 Gamma（主力賣 Call 壓盤偏空，勿當單純震盪）"
    elif net_gex_total >= 0:
        gex_regime = "正 Gamma（區間震盪）"
    else:
        gex_regime = "負 Gamma（波動放大）"

    expiry_note = f"距結算 {rem_days:.0f} 天" + (" 🔥末日輪" if rem_days <= 1.0 else "")

    lines = [
        f"🎯 【明日明確多空分界點】：{bull_bear_line:,}",
        f"👉 判定狀態：{curr_bias}（日盤收盤 {txf_close:,.0f}）",
        f"📌 分界依據：{line_source}",
        f"⏳ 結算加權：{expiry_note}",
        "=" * 54,
        f"🔹 【小區間】當日短線緊湊防線（±{small_span:,} 點內）：",
        f"   🧱 短線壓力（Small Call Wall）：{sc_wall:,}（未平倉 {call_oi_map.get(sc_wall, 0):,} 口）",
        f"   🛡️ 短線支撐（Small Put Wall） ：{sp_wall:,}（未平倉 {put_oi_map.get(sp_wall, 0):,} 口）",
        "-" * 54,
        f"🔸 【大區間】波段極限防守牆（±{big_span:,} 點內）：",
        f"   🧱 波段天花板（Big Call Wall）：{bc_wall:,}（未平倉 {call_oi_map.get(bc_wall, 0):,} 口）",
        f"   🛡️ 波段地板支撐（Big Put Wall）：{bp_wall:,}（未平倉 {put_oi_map.get(bp_wall, 0):,} 口）",
        "=" * 54,
        f"⚡ 淨 Gamma 狀態            ：{net_gex_total:+.2f} 億｜{gex_regime}",
        f"🔀 Gamma Flip（波動翻轉點） ：{flip_display}",
        f"⚖️ 選擇權 P/C Ratio         ：{pc_ratio:.1f}%",
        "-" * 54,
        f"🏦 外資大台未平倉淨口數：{txf_f_oi:+,d} 口（單日增減 {txf_f_diff:+,d} 口）",
        f"🐑 散戶小台多空比      ：{retail_ratio:+.1f}%（散戶淨部位 {retail_mtx_net:+,d} 口）",
        f"📅 基準日期：{q_date}｜鎖定有效契約：{near_c}",
        "=" * 54,
        f"📋 【TV 指標快速填寫】",
        f"Flip: {bull_bear_line} | 小壓: {sc_wall} | 小撐: {sp_wall} | 大壓: {bc_wall} | 大撐: {bp_wall}"
    ]

    return {
        "q_date": q_date,
        "txf_close": txf_close,
        "bull_bear_line": bull_bear_line,
        "sc_wall": sc_wall,
        "sp_wall": sp_wall,
        "bc_wall": bc_wall,
        "bp_wall": bp_wall,
        "net_gex": net_gex_total,
        "pc_ratio": pc_ratio,
        "foreign_oi": txf_f_oi,
        "retail_ratio": retail_ratio,
        "report_text": "\n".join(lines)
    }


def save_to_db(data: dict):
    init_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        INSERT OR REPLACE INTO txo_gamma_levels
        (trade_date, txf_close, bull_bear_line, small_call, small_put, big_call, big_put, net_gamma_billion, pc_ratio, foreign_oi, retail_ratio)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        data["q_date"], data["txf_close"], data["bull_bear_line"],
        data["sc_wall"], data["sp_wall"], data["bc_wall"], data["bp_wall"],
        data["net_gex"], data["pc_ratio"], data["foreign_oi"], data["retail_ratio"]
    ))
    conn.commit()
    conn.close()
    print(f"✅ 已將 {data['q_date']} 撐壓數據同步寫入 SQLite 資料庫。")


def send_email(data: dict):
    if not APP_PASSWORD:
        raise RuntimeError("【設定錯誤】找不到環境變數 GMAIL_APP_PASSWORD。")
    msg = MIMEText(data["report_text"], "plain", "utf-8")
    msg["Subject"] = Header(
        f"【台指撐壓】小區間 {data['sp_wall']:,}~{data['sc_wall']:,}｜大區間 {data['bp_wall']:,}~{data['bc_wall']:,}",
        "utf-8"
    )
    msg["From"] = SENDER_EMAIL
    msg["To"] = RECEIVER_EMAIL

    server = smtplib.SMTP_SSL("smtp.gmail.com", 465)
    server.login(SENDER_EMAIL, APP_PASSWORD)
    server.sendmail(SENDER_EMAIL, [RECEIVER_EMAIL], msg.as_string())
    server.quit()
    print("✅ 電腦端 Email 發送成功！")


if __name__ == "__main__":
    result = calculate_taifex_data()
    print(result["report_text"])
    save_to_db(result)
    send_email(result)
    
