import os
import json
import math
import ssl
import urllib.request
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

ctx = ssl._create_unverified_context()
HEADERS = {"User-Agent": "Mozilla/5.0"}


def fetch_json(url: str) -> list:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def to_float(val, default=0.0) -> float:
    try:
        s = str(val).replace(",", "").replace("%", "").strip()
        return float(s) if s and s != "-" else default
    except Exception:
        return default


def normalize_date(val) -> str:
    """將期交所民國年（如 1151203 或 115/12/03）統一轉為西元 YYYYMMDD"""
    s = "".join(ch for ch in str(val) if ch.isdigit())
    if len(s) == 7:
        return str(int(s) + 19110000)
    return s


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_gamma(spot: float, strike: float, t_years: float, r: float = 0.015, sigma: float = 0.18) -> float:
    if spot <= 0 or strike <= 0 or t_years <= 0 or sigma <= 0:
        return 0.0
    sqrt_t = math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (r + 0.5 * sigma * sigma) * t_years) / (sigma * sqrt_t)
    return norm_pdf(d1) / (spot * sigma * sqrt_t)


def estimate_dte(contract_code: str, trade_dt: date) -> int:
    """估算距離結算日天數（支援週選 W/F 與月選 YYYYMM）"""
    code = contract_code.strip()
    try:
        year = int(code[:4])
        month = int(code[4:6])
        first_day = date(year, month, 1)

        if len(code) == 6:
            offset = (2 - first_day.weekday()) % 7
            settle = first_day + timedelta(days=offset + 14)
        else:
            tag = code[6:].upper()
            target_wd = 4 if tag.startswith("F") else 2
            idx = int("".join(ch for ch in tag if ch.isdigit()) or "1")
            offset = (target_wd - first_day.weekday()) % 7
            settle = first_day + timedelta(days=offset + (idx - 1) * 7)

        return max((settle - trade_dt).days, 0)
    except Exception:
        return 3


def compute_net_gex(spot: float, strike_oi: dict, t_years: float) -> float:
    """計算造市商淨 Gamma 曝險（單位：億新台幣）"""
    gex = 0.0
    for k, oi in strike_oi.items():
        gamma = bs_gamma(spot, k, t_years)
        gex += (oi["call"] - oi["put"]) * gamma * (spot ** 2) * 0.01 * 50.0
    return gex / 1e8


def find_gamma_flip(close_price: float, strike_oi: dict, t_years: float) -> int:
    """掃描現價上下 2,500 點尋找正負 Gamma 翻轉點"""
    low = int(close_price - 2500)
    high = int(close_price + 2500)
    step = 10
    best_flip = None
    min_dist = float("inf")

    prev_s = low
    prev_g = compute_net_gex(prev_s, strike_oi, t_years)
    for s in range(low + step, high + step, step):
        curr_g = compute_net_gex(s, strike_oi, t_years)
        if prev_g * curr_g <= 0:
            denom = abs(prev_g) + abs(curr_g)
            flip_s = prev_s + (abs(prev_g) / denom) * step if denom > 0 else s
            dist = abs(flip_s - close_price)
            if dist < min_dist:
                min_dist = dist
                best_flip = round(flip_s)
        prev_s, prev_g = s, curr_g

    return best_flip if best_flip is not None else round(close_price)


def pick_wall(strike_oi: dict, close_price: float, band: int, side: str) -> tuple[int, int]:
    """在指定點數區間內找出最大未平倉壓力（Call）或支撐（Put）"""
    if side == "call":
        candidates = [(k, v["call"]) for k, v in strike_oi.items() if close_price <= k <= close_price + band]
        if not candidates:
            candidates = [(k, v["call"]) for k, v in strike_oi.items() if abs(k - close_price) <= band]
    else:
        candidates = [(k, v["put"]) for k, v in strike_oi.items() if close_price - band <= k <= close_price]
        if not candidates:
            candidates = [(k, v["put"]) for k, v in strike_oi.items() if abs(k - close_price) <= band]

    if not candidates:
        candidates = [(k, v[side]) for k, v in strike_oi.items()]
    if not candidates:
        return round(close_price), 0

    best_k, best_oi = max(candidates, key=lambda x: x[1])
    return int(round(best_k)), int(round(best_oi))


def build_report() -> str | None:
    tw_now = datetime.now(ZoneInfo("Asia/Taipei"))
    today_str = tw_now.strftime("%Y%m%d")

    # 1. 抓取台指期近月收盤 & 小台總未平倉
    fut_rows = fetch_json("https://openapi.taifex.com.tw/v1/DailyMarketReportFut")
    tx_rows = [
        r for r in fut_rows
        if r.get("Contract", "").strip() in ("TX", "臺股期貨")
        and r.get("TradingSession", "一般").strip() in ("一般", "")
        and to_float(r.get("Close")) > 0
    ]
    if not tx_rows:
        print("期交所期貨日報無 TX 資料")
        return None

    latest_date = max(normalize_date(r.get("Date", "")) for r in tx_rows)
    print(f"期交所最新交易日：{latest_date}，今日：{today_str}")
    if latest_date != today_str:
        print("非今日交易資料（休市或尚未更新），略過推播。")
        return None

    tx_today = sorted(
        [r for r in tx_rows if normalize_date(r.get("Date", "")) == latest_date],
        key=lambda x: x.get("ContractMonth(Week)", "").strip()
    )
    tx_close = to_float(tx_today[0].get("Close"))

    mtx_total_oi = sum(
        to_float(r.get("OpenInterest"))
        for r in fut_rows
        if normalize_date(r.get("Date", "")) == latest_date
        and r.get("Contract", "").strip() in ("MTX", "小型臺指期貨")
        and r.get("TradingSession", "一般").strip() in ("一般", "")
    )

    # 2. 抓取選擇權每日行情並鎖定最大未平倉契約
    opt_rows = fetch_json("https://openapi.taifex.com.tw/v1/DailyMarketReportOpt")
    txo_today = [
        r for r in opt_rows
        if normalize_date(r.get("Date", "")) == latest_date
        and r.get("Contract", "").strip() in ("TXO", "臺指選擇權")
        and r.get("TradingSession", "一般").strip() in ("一般", "")
    ]
    if not txo_today:
        print("期交所選擇權日報無 TXO 資料")
        return None

    contract_oi_sum = {}
    for r in txo_today:
        cm = r.get("ContractMonth(Week)", "").strip()
        contract_oi_sum[cm] = contract_oi_sum.get(cm, 0.0) + to_float(r.get("OpenInterest"))

    target_contract = max(contract_oi_sum.items(), key=lambda x: x[1])[0]

    strike_oi = {}
    for r in txo_today:
        if r.get("ContractMonth(Week)", "").strip() != target_contract:
            continue
        k = to_float(r.get("StrikePrice"))
        if k <= 0:
            continue
        strike_oi.setdefault(k, {"call": 0.0, "put": 0.0})
        cp = r.get("CallPut", "").strip()
        oi = to_float(r.get("OpenInterest"))
        if cp in ("買權", "Call"):
            strike_oi[k]["call"] += oi
        elif cp in ("賣權", "Put"):
            strike_oi[k]["put"] += oi

    trade_dt = datetime.strptime(latest_date, "%Y%m%d").date()
    dte = estimate_dte(target_contract, trade_dt)
    t_years = max(dte, 1) / 252.0

    net_gex = compute_net_gex(tx_close, strike_oi, t_years)
    gamma_flip = find_gamma_flip(tx_close, strike_oi, t_years)

    s_call_k, s_call_oi = pick_wall(strike_oi, tx_close, 600, "call")
    s_put_k, s_put_oi = pick_wall(strike_oi, tx_close, 600, "put")
    b_call_k, b_call_oi = pick_wall(strike_oi, tx_close, 1500, "call")
    b_put_k, b_put_oi = pick_wall(strike_oi, tx_close, 1500, "put")

    # 3. 抓取官方 P/C Ratio
    pc_ratio = 0.0
    try:
        pc_rows = fetch_json("https://openapi.taifex.com.tw/v1/PutCallRatio")
        pc_match = [r for r in pc_rows if normalize_date(r.get("Date", "")) == latest_date]
        if pc_match:
            pc_ratio = to_float(pc_match[0].get("PutCallRatio"))
    except Exception:
        pass
    if pc_ratio == 0.0:
        tot_c = sum(v["call"] for v in strike_oi.values())
        tot_p = sum(v["put"] for v in strike_oi.values())
        pc_ratio = (tot_p / tot_c * 100.0) if tot_c > 0 else 0.0

    # 4. 抓取三大法人大台淨未平倉 & 散戶小台多空比
    inst_rows = fetch_json(
        "https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"
    )
    inst_dates = sorted({normalize_date(r.get("Date", "")) for r in inst_rows if r.get("Date")})
    prev_date = inst_dates[-2] if len(inst_dates) >= 2 and inst_dates[-1] == latest_date else None

    foreign_tx_net = 0
    foreign_tx_prev = 0
    inst_mtx_net = 0
    for r in inst_rows:
        d = normalize_date(r.get("Date", ""))
        c = r.get("Contract", "").strip()
        trader = r.get("TraderType", "").strip()
        net_oi = int(round(to_float(r.get("NetOpenInterest"))))
        if d == latest_date:
            if c in ("TX", "臺股期貨") and "外資" in trader:
                foreign_tx_net = net_oi
            elif c in ("MTX", "小型臺指期貨"):
                inst_mtx_net += net_oi
        elif prev_date and d == prev_date and c in ("TX", "臺股期貨") and "外資" in trader:
            foreign_tx_prev = net_oi

    foreign_tx_diff = foreign_tx_net - foreign_tx_prev if prev_date else 0
    retail_mtx_net = -inst_mtx_net
    retail_ratio = (retail_mtx_net / mtx_total_oi * 100.0) if mtx_total_oi > 0 else 0.0

    # 5. 組合判讀文字與報表格式
    above_flip = tx_close >= gamma_flip
    status_line = (
        f"📈 目前收盤在分界點【之上】，格局偏多控盤（收盤 {int(round(tx_close)):,}）"
        if above_flip
        else f"📉 目前收盤在分界點【之下】，格局偏空控盤（收盤 {int(round(tx_close)):,}）"
    )
    settle_note = (
        "距離結算剩 1 天 🔥【明日結算末日輪加權】"
        if dte == 1
        else ("今日為結算日" if dte == 0 else f"距離結算剩 {dte} 天")
    )
    gex_desc = (
        f"{net_gex:+.2f} 億｜正 Gamma（區間震盪為主）"
        if net_gex >= 0
        else f"{net_gex:+.2f} 億｜負 Gamma（波動放大易出趨勢）"
    )
    date_fmt = f"{latest_date[:4]}/{latest_date[4:6]}/{latest_date[6:8]}"

    msg = (
        f"🎯 【明日明確多空分界點】：{gamma_flip:,}\n"
        f"👉 判定狀態：{status_line}\n"
        f"📌 分界依據：Gamma Flip（造市商正負 Gamma 翻轉臨界點）\n"
        f"⏳ 結算加權：{settle_note}\n"
        f"======================================\n"
        f"🔹 【小區間】當日短線緊湊防線（±600 點內）：\n"
        f"   🧱 短線壓力（Small Call Wall）：{s_call_k:,}（未平倉 {s_call_oi:,} 口）\n"
        f"   🛡️ 短線支撐（Small Put Wall） ：{s_put_k:,}（未平倉 {s_put_oi:,} 口）\n"
        f"--------------------------------------\n"
        f"🔸 【大區間】波段極限防守牆（±1,500 點內）：\n"
        f"   🧱 波段天花板（Big Call Wall）：{b_call_k:,}（未平倉 {b_call_oi:,} 口）\n"
        f"   🛡️ 波段地板支撐（Big Put Wall）：{b_put_k:,}（未平倉 {b_put_oi:,} 口）\n"
        f"======================================\n"
        f"⚡ 淨 Gamma 狀態 ：{gex_desc}\n"
        f"🔀 Gamma Flip（波動翻轉點） ：{gamma_flip:,}（站上轉正 Gamma / 跌破轉負 Gamma）\n"
        f"⚖️ 選擇權 P/C Ratio ：{pc_ratio:.1f}%\n"
        f"--------------------------------------\n"
        f"🏦 外資大台未平倉淨口數：{foreign_tx_net:,} 口（單日增減 {foreign_tx_diff:+,} 口）\n"
        f"🐑 散戶小台多空比 ：{retail_ratio:+.1f}%（散戶淨部位 {retail_mtx_net:,} 口）\n"
        f"📅 基準日期：{date_fmt}｜鎖定契約：{target_contract}"
    )
    return msg


def push_line_message(text: str) -> None:
    token = (
        os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
        or os.getenv("LINE_ACCESS_TOKEN")
        or os.getenv("LINE_TOKEN")
    )
    user_id = (
        os.getenv("LINE_USER_ID")
        or os.getenv("USER_ID")
        or os.getenv("LINE_TO")
    )
    if not token or not user_id:
        raise RuntimeError("找不到 LINE_CHANNEL_ACCESS_TOKEN 或 LINE_USER_ID 環境變數")

    payload = json.dumps({
        "to": user_id,
        "messages": [{"type": "text", "text": text}]
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.line.me/v2/bot/message/push",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}"
        },
        method="POST"
    )
    with urllib.request.urlopen(req, context=ctx, timeout=15) as resp:
        print("LINE 推播成功，狀態碼：", resp.status)


if __name__ == "__main__":
    report = build_report()
    if report:
        print(report)
        push_line_message(report)
