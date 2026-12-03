import os
import io
import csv
import json
import math
import ssl
import urllib.request
import urllib.parse
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

ctx = ssl._create_unverified_context()
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.taifex.com.tw/cht/3/dlOptDailyMarketView",
}


def fetch_json(url: str) -> list:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=ctx, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_taifex_csv(url: str, form_data: dict) -> list[dict]:
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(url, data=encoded, headers=HEADERS, method="POST")
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        raw = resp.read()
    text = raw.decode("cp950", errors="ignore")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return []
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    cleaned = []
    for row in reader:
        item = {}
        for k, v in row.items():
            if k is None:
                continue
            val_str = " ".join(str(x) for x in v) if isinstance(v, list) else str(v or "")
            item[str(k).strip()] = val_str.strip()
        cleaned.append(item)
    return cleaned


def get_col(row: dict, keywords: tuple[str, ...], default: str = "") -> str:
    """依關鍵字模糊匹配 CSV 欄位名稱，避免全半形或微調字眼導致漏抓"""
    for k, v in row.items():
        if any(kw in k for kw in keywords):
            return v
    return default


def to_float(val, default=0.0) -> float:
    try:
        s = str(val).replace(",", "").replace("%", "").strip()
        return float(s) if s and s not in ("-", "--") else default
    except Exception:
        return default


def normalize_date(val) -> str:
    s = "".join(ch for ch in str(val) if ch.isdigit())
    if len(s) == 7:
        return str(int(s) + 19110000)
    return s[:8] if len(s) >= 8 else s


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_gamma(spot: float, strike: float, t_years: float, r: float = 0.015, sigma: float = 0.18) -> float:
    if spot <= 0 or strike <= 0 or t_years <= 0 or sigma <= 0:
        return 0.0
    sqrt_t = math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (r + 0.5 * sigma * sigma) * t_years) / (sigma * sqrt_t)
    return norm_pdf(d1) / (spot * sigma * sqrt_t)


def estimate_dte(contract_code: str, trade_dt: date) -> int:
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
    gex = 0.0
    for k, oi in strike_oi.items():
        gamma = bs_gamma(spot, k, t_years)
        gex += (oi["call"] - oi["put"]) * gamma * (spot ** 2) * 0.01 * 50.0
    return gex / 1e8


def find_gamma_flip(close_price: float, strike_oi: dict, t_years: float) -> int:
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
    """在收盤價上下 band 點區間內找出最大未平倉壓力（Call）或支撐（Put）"""
    candidates = [(k, v[side]) for k, v in strike_oi.items() if abs(k - close_price) <= band]
    if not candidates:
        candidates = [(k, v[side]) for k, v in strike_oi.items()]
    if not candidates:
        return round(close_price), 0
    best_k, best_oi = max(candidates, key=lambda x: x[1])
    return int(round(best_k)), int(round(best_oi))


def is_regular_session(session_str: str) -> bool:
    s = session_str.strip()
    return s == "" or ("一般" in s) or ("Regular" in s)


def is_after_hours_session(session_str: str) -> bool:
    s = session_str.strip()
    return ("盤後" in s) or ("夜盤" in s) or ("After" in s)


def get_futures_data(tw_now: datetime) -> list[dict]:
    rows = []
    try:
        raw = fetch_json("https://openapi.taifex.com.tw/v1/DailyMarketReportFut")
        for r in raw:
            rows.append({
                "date": normalize_date(r.get("Date", "")),
                "contract": r.get("Contract", "").strip(),
                "month": r.get("ContractMonth(Week)", "").strip(),
                "close": to_float(r.get("Close")),
                "oi": to_float(r.get("OpenInterest")),
                "session": r.get("TradingSession", "一般").strip(),
            })
    except Exception as e:
        print(f"OpenAPI 期貨抓取失敗，切換 CSV 備援：{e}")

    if not any(r["contract"] in ("TX", "臺股期貨") and r["close"] > 0 for r in rows):
        start_s = (tw_now - timedelta(days=7)).strftime("%Y/%m/%d")
        end_s = tw_now.strftime("%Y/%m/%d")
        for cid in ("TX", "MTX"):
            csv_rows = fetch_taifex_csv(
                "https://www.taifex.com.tw/cht/3/futDataDown",
                {"down_type": "1", "commodity_id": cid, "queryStartDate": start_s, "queryEndDate": end_s},
            )
            for r in csv_rows:
                rows.append({
                    "date": normalize_date(get_col(r, ("交易日期", "日期"))),
                    "contract": get_col(r, ("契約",)).strip(),
                    "month": get_col(r, ("到期月份",)).strip(),
                    "close": to_float(get_col(r, ("收盤價",))),
                    "oi": to_float(get_col(r, ("未沖銷", "未平倉"))),
                    "session": get_col(r, ("交易時段",), "一般").strip(),
                })
    return rows


def get_options_data(tw_now: datetime) -> list[dict]:
    rows = []
    try:
        raw = fetch_json("https://openapi.taifex.com.tw/v1/DailyMarketReportOpt")
        for r in raw:
            rows.append({
                "date": normalize_date(r.get("Date", "")),
                "contract": r.get("Contract", "").strip(),
                "month": r.get("ContractMonth(Week)", "").strip(),
                "strike": to_float(r.get("StrikePrice")),
                "cp": r.get("CallPut", "").strip(),
                "oi": to_float(r.get("OpenInterest")),
                "session": r.get("TradingSession", "一般").strip(),
            })
    except Exception as e:
        print(f"OpenAPI 選擇權抓取失敗，切換 CSV 備援：{e}")

    if not any("TXO" in r["contract"] or "選擇權" in r["contract"] for r in rows):
        start_s = (tw_now - timedelta(days=7)).strftime("%Y/%m/%d")
        end_s = tw_now.strftime("%Y/%m/%d")
        csv_rows = fetch_taifex_csv(
            "https://www.taifex.com.tw/cht/3/optDataDown",
            {"down_type": "1", "commodity_id": "TXO", "queryStartDate": start_s, "queryEndDate": end_s},
        )
        if csv_rows:
            print(f"選擇權 CSV 欄位：{list(csv_rows[0].keys())}")
        for r in csv_rows:
            rows.append({
                "date": normalize_date(get_col(r, ("交易日期", "日期"))),
                "contract": get_col(r, ("契約",)).strip(),
                "month": get_col(r, ("到期月份",)).strip(),
                "strike": to_float(get_col(r, ("履約價",))),
                "cp": get_col(r, ("買賣權",)).strip(),
                "oi": to_float(get_col(r, ("未沖銷", "未平倉"))),
                "session": get_col(r, ("交易時段",), "一般").strip(),
            })
    return rows


def get_pc_ratio(latest_date: str, tw_now: datetime, strike_oi: dict) -> float:
    try:
        raw = fetch_json("https://openapi.taifex.com.tw/v1/PutCallRatio")
        for r in raw:
            if normalize_date(r.get("Date", "")) == latest_date:
                v = to_float(r.get("PutCallRatio"))
                if v > 0:
                    return v
    except Exception:
        pass

    try:
        start_s = (tw_now - timedelta(days=7)).strftime("%Y/%m/%d")
        end_s = tw_now.strftime("%Y/%m/%d")
        csv_rows = fetch_taifex_csv(
            "https://www.taifex.com.tw/cht/3/pcRatioDown",
            {"queryStartDate": start_s, "queryEndDate": end_s},
        )
        for r in csv_rows:
            if normalize_date(get_col(r, ("日期",))) == latest_date:
                v = to_float(get_col(r, ("買賣權未平倉量比率", "未平倉量比率")))
                if v > 0:
                    return v
    except Exception:
        pass

    tot_c = sum(v["call"] for v in strike_oi.values())
    tot_p = sum(v["put"] for v in strike_oi.values())
    return (tot_p / tot_c * 100.0) if tot_c > 0 else 0.0


def get_institutional_futures(latest_date: str, tw_now: datetime) -> tuple[int, int, int]:
    parsed = []
    try:
        raw = fetch_json(
            "https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"
        )
        for r in raw:
            parsed.append({
                "date": normalize_date(r.get("Date", "")),
                "contract": r.get("Contract", "").strip(),
                "trader": r.get("TraderType", "").strip(),
                "net_oi": int(round(to_float(r.get("NetOpenInterest")))),
            })
    except Exception as e:
        print(f"OpenAPI 三大法人抓取失敗，切換 CSV 備援：{e}")

    if not any(p["date"] == latest_date for p in parsed):
        start_s = (tw_now - timedelta(days=7)).strftime("%Y/%m/%d")
        end_s = tw_now.strftime("%Y/%m/%d")
        csv_rows = fetch_taifex_csv(
            "https://www.taifex.com.tw/cht/3/futContractsDateDown",
            {"queryStartDate": start_s, "queryEndDate": end_s, "commodityId": ""},
        )
        for r in csv_rows:
            parsed.append({
                "date": normalize_date(get_col(r, ("日期",))),
                "contract": get_col(r, ("商品名稱", "契約")).strip(),
                "trader": get_col(r, ("身份別",)).strip(),
                "net_oi": int(round(to_float(get_col(r, ("多空淨額口數", "未平倉餘額多空淨額口數"))))),
            })

    dates = sorted({p["date"] for p in parsed if p["date"] <= latest_date})
    prev_date = dates[-2] if len(dates) >= 2 and dates[-1] == latest_date else None

    f_net, f_prev, inst_mtx = 0, 0, 0
    for p in parsed:
        if p["date"] == latest_date:
            if p["contract"] in ("TX", "臺股期貨") and "外資" in p["trader"]:
                f_net = p["net_oi"]
            elif p["contract"] in ("MTX", "小型臺指期貨"):
                inst_mtx += p["net_oi"]
        elif prev_date and p["date"] == prev_date and p["contract"] in ("TX", "臺股期貨") and "外資" in p["trader"]:
            f_prev = p["net_oi"]

    f_diff = f_net - f_prev if prev_date else 0
    return f_net, f_diff, inst_mtx


def build_report() -> str | None:
    tw_now = datetime.now(ZoneInfo("Asia/Taipei"))
    today_str = tw_now.strftime("%Y%m%d")
    is_manual = os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
    is_morning = tw_now.hour < 12

    fut_rows = get_futures_data(tw_now)
    tx_reg = [
        r for r in fut_rows
        if r["contract"] in ("TX", "臺股期貨")
        and is_regular_session(r["session"])
        and r["close"] > 0
    ]
    if not tx_reg:
        raise RuntimeError("無法取得期交所 TX 期貨收盤資料（OpenAPI 與 CSV 皆無資料）")

    latest_date = max(r["date"] for r in tx_reg)
    print(f"目前模式：{'早盤快報' if is_morning else '盤後撐壓'}｜期交所最新交易日：{latest_date}｜今日：{today_str}")

    if (not is_morning) and (not is_manual) and latest_date != today_str:
        print(f"排程檢查：最新交易日 {latest_date} 非今日 {today_str}（休市或尚未更新），略過推播。")
        return None

    tx_day_rows = sorted(
        [r for r in tx_reg if r["date"] == latest_date],
        key=lambda x: x["month"]
    )
    tx_close = tx_day_rows[0]["close"]

    mtx_total_oi = sum(
        r["oi"] for r in fut_rows
        if r["date"] == latest_date
        and r["contract"] in ("MTX", "小型臺指期貨")
        and is_regular_session(r["session"])
    )

    opt_rows = get_options_data(tw_now)
    txo_all_day = [
        r for r in opt_rows
        if r["date"] == latest_date
        and ("TXO" in r["contract"] or "選擇權" in r["contract"])
    ]
    txo_day = [r for r in txo_all_day if is_regular_session(r["session"])] or txo_all_day

    if not txo_day:
        raise RuntimeError(f"無法取得 {latest_date} 期交所 TXO 選擇權未平倉資料（總筆數：{len(opt_rows)}）")

    contract_oi_sum = {}
    for r in txo_day:
        contract_oi_sum[r["month"]] = contract_oi_sum.get(r["month"], 0.0) + r["oi"]
    target_contract = max(contract_oi_sum.items(), key=lambda x: x[1])[0]

    strike_oi = {}
    for r in txo_day:
        if r["month"] != target_contract or r["strike"] <= 0:
            continue
        strike_oi.setdefault(r["strike"], {"call": 0.0, "put": 0.0})
        if r["cp"] in ("買權", "Call"):
            strike_oi[r["strike"]]["call"] += r["oi"]
        elif r["cp"] in ("賣權", "Put"):
            strike_oi[r["strike"]]["put"] += r["oi"]

    trade_dt = datetime.strptime(latest_date, "%Y%m%d").date()
    dte = estimate_dte(target_contract, trade_dt)
    t_years = max(dte, 1) / 252.0

    net_gex = compute_net_gex(tx_close, strike_oi, t_years)
    gamma_flip = find_gamma_flip(tx_close, strike_oi, t_years)

    s_call_k, s_call_oi = pick_wall(strike_oi, tx_close, 600, "call")
    s_put_k, s_put_oi = pick_wall(strike_oi, tx_close, 600, "put")
    b_call_k, b_call_oi = pick_wall(strike_oi, tx_close, 1500, "call")
    b_put_k, b_put_oi = pick_wall(strike_oi, tx_close, 1500, "put")

    if is_morning:
        night_rows = sorted(
            [
                r for r in fut_rows
                if r["contract"] in ("TX", "臺股期貨")
                and is_after_hours_session(r["session"])
                and r["close"] > 0
            ],
            key=lambda x: (x["date"], x["month"])
        )
        if not night_rows:
            if not is_manual:
                print("無夜盤收盤資料（今日可能休市），略過早盤推播。")
                return None
            night_close = tx_close
        else:
            latest_night_date = max(r["date"] for r in night_rows)
            night_day = sorted([r for r in night_rows if r["date"] == latest_night_date], key=lambda x: x["month"])
            night_close = night_day[0]["close"]

        diff_pts = int(round(night_close - tx_close))
        above_flip = night_close >= gamma_flip
        flip_status = "📈 站穩多空分界之上（偏多控盤）" if above_flip else "📉 位於多空分界之下（偏空防守）"

        if night_close > s_call_k:
            switch_msg = f"🚀 夜盤已衝破【小區間壓力 {s_call_k:,}】！早盤改看【大區間天花板 {b_call_k:,}】，原小壓力轉為短線支撐。"
        elif night_close < s_put_k:
            switch_msg = f"⚠️ 夜盤已跌破【小區間支撐 {s_put_k:,}】！早盤下看【大區間地板 {b_put_k:,}】，原小支撐轉為短線壓力。"
        else:
            switch_msg = f"⚖️ 夜盤落在【小區間 {s_put_k:,} ～ {s_call_k:,}】內震盪，開盤觀察區間邊緣突破方向。"

        now_fmt = tw_now.strftime("%Y/%m/%d %H:%M")
        return (
            f"🌅 早安！台指期夜盤收盤與今日開盤前戰情 ({now_fmt})\n"
            f"========================================================\n"
            f"🌙 夜盤近月收盤：{int(round(night_close)):,}（較昨日盤 {diff_pts:+,} 點）\n"
            f"🎯 多空分界點 ：{gamma_flip:,} ➡️ {flip_status}\n"
            f"--------------------------------------------------------\n"
            f"📢 早盤區間切換判定：\n"
            f"   {switch_msg}\n"
            f"--------------------------------------------------------\n"
            f"🔹 小區間防線：支撐 {s_put_k:,} ～ 壓力 {s_call_k:,}\n"
            f"🔸 大區間防線：地板 {b_put_k:,} ～ 天花板 {b_call_k:,}\n"
            f"⚡ 昨日淨 Gamma：{net_gex:+.2f} 億（距離結算 {dte} 天）\n"
            f"========================================================"
        )

    pc_ratio = get_pc_ratio(latest_date, tw_now, strike_oi)
    foreign_tx_net, foreign_tx_diff, inst_mtx_net = get_institutional_futures(latest_date, tw_now)
    retail_mtx_net = -inst_mtx_net
    retail_ratio = (retail_mtx_net / mtx_total_oi * 100.0) if mtx_total_oi > 0 else 0.0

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

    return (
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
        body = resp.read().decode("utf-8", errors="ignore")
        print(f"LINE 推播成功，狀態碼：{resp.status}，回應：{body}")


if __name__ == "__main__":
    report = build_report()
    if report:
        print(report)
        push_line_message(report)
