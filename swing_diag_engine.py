import io, json, os, re, subprocess, tempfile
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import requests
import yfinance as yf
from PIL import Image

CORE_WATCHLIST = [
    ("1303", "南亞"),
    ("3105", "穩懋"),
    ("8046", "南電"),
    ("2368", "金像電"),
    ("4989", "榮科"),
    ("3081", "聯亞"),
]

def extract_screenshot_info(image_bytes):
    """使用 macOS Vision OCR 與像素顏色分析讀取看盤截圖（純客觀擷取，不猜測）"""
    info = {
        "ocr_available": False,
        "detected_code": None,
        "detected_obv_pct": None,
        "red_green_ratio": None,
        "raw_lines": [],
    }
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        w, h = img.size
        crop_bottom = img.crop((int(w * 0.72), int(h * 0.55), int(w * 0.94), int(h * 0.92)))
        arr = np.asarray(crop_bottom, dtype=np.float32)
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        red_px = int(np.sum((r > 140) & (r > g * 1.35) & (r > b * 1.35)))
        green_px = int(np.sum((g > 130) & (g > r * 1.25) & (g > b * 1.15)))
        if red_px + green_px > 30:
            info["red_green_ratio"] = round(red_px / max(1, red_px + green_px) * 100, 1)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_img = tf.name
            img.save(tmp_img)

        swift_code = f"""
import Vision
import AppKit
let url = URL(fileURLWithPath: "{tmp_img}")
if let nsImg = NSImage(contentsOf: url),
   let cgImg = nsImg.cgImage(forProposedRect: nil, context: nil, hints: nil) {{
    let req = VNRecognizeTextRequest()
    req.recognitionLanguages = ["zh-Hant", "en-US"]
    req.recognitionLevel = .accurate
    let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
    try? handler.perform([req])
    if let obs = req.results {{
        for o in obs {{
            if let top = o.topCandidates(1).first {{
                print(top.string)
            }}
        }}
    }}
}}
"""
        res = subprocess.run(["swift", "-e", swift_code], capture_output=True, text=True, timeout=12)
        os.remove(tmp_img)
        if res.returncode == 0 and res.stdout.strip():
            info["ocr_available"] = True
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            info["raw_lines"] = lines[:30]
            for ln in lines[:12]:
                m = re.search(r'(?<!\d)(\d{4})(?!\d)', ln)
                if m and not m.group(1).startswith("202"):
                    info["detected_code"] = m.group(1)
                    break
            for ln in lines:
                if "OBV" in ln.upper():
                    m_obv = re.search(r'([+-]?\d+\.\d+)\s*%', ln)
                    if m_obv:
                        info["detected_obv_pct"] = float(m_obv.group(1))
                        break
    except Exception:
        pass
    return info

def resolve_tw_ticker(code):
    code = re.sub(r'\D', '', str(code or ""))
    if len(code) != 4:
        return None, None
    name_map = dict(CORE_WATCHLIST)
    suffix_file = "./tw_market_suffix.json"
    if os.path.exists(suffix_file):
        try:
            with open(suffix_file, "r", encoding="utf-8") as f:
                smap = json.load(f)
            if code in smap:
                val = smap[code]
                if isinstance(val, dict):
                    return val.get("symbol", f"{code}.TW"), val.get("name", name_map.get(code, code))
                elif isinstance(val, str):
                    sym_out = f"{code}{val}" if val.startswith(".") else (val if "." in val else f"{code}.{val}")
                    return sym_out, name_map.get(code, code)
        except Exception:
            pass
    if code in name_map:
        sym = f"{code}.TWO" if code in ("3105", "4979", "3081") else f"{code}.TW"
        return sym, name_map[code]
    for suf in (".TW", ".TWO"):
        sym = f"{code}{suf}"
        df = yf.download(sym, period="5d", progress=False, auto_adjust=True, prepost=True)
        if df is not None and not df.empty:
            return sym, code
    return None, None

def fetch_latest_inst_flow(code):
    """即時抓取近 5 個交易日證交所/櫃買中心三大法人真實買賣超張數"""
    headers = {"User-Agent": "Mozilla/5.0"}
    records = []
    for back in range(0, 8):
        dt = datetime.now() - timedelta(days=back)
        if dt.weekday() >= 5:
            continue
        ymd = dt.strftime("%Y%m%d")
        roc_ymd = f"{dt.year - 1911}/{dt.strftime('%m/%d')}"
        found = False
        try:
            u_twse = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ymd}&selectType=ALLBUT0999&response=json"
            r = requests.get(u_twse, headers=headers, timeout=4).json()
            if r.get("stat") == "OK" and r.get("data"):
                for row in r["data"]:
                    if str(row[0]).strip() == code:
                        f_net = int(str(row[4]).replace(",", "")) // 1000
                        t_net = int(str(row[10]).replace(",", "")) // 1000
                        d_net = int(str(row[11]).replace(",", "")) // 1000
                        tot_net = int(str(row[-1]).replace(",", "")) // 1000
                        records.append({"date": dt.strftime("%m/%d"), "foreign": f_net, "trust": t_net, "dealer": d_net, "total": tot_net})
                        found = True
                        break
        except Exception:
            pass
        if not found:
            try:
                u_tpex = f"https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&o=json&se=EW&t=D&d={roc_ymd}"
                r = requests.get(u_tpex, headers=headers, timeout=4).json()
                rows = r.get("aaData") or (r.get("tables", [{}])[0].get("data") if r.get("tables") else [])
                for row in rows:
                    if str(row[0]).strip() == code:
                        f_net = int(str(row[4]).replace(",", "")) // 1000
                        t_net = int(str(row[10]).replace(",", "")) // 1000
                        tot_net = int(str(row[-1]).replace(",", "")) // 1000
                        records.append({"date": dt.strftime("%m/%d"), "foreign": f_net, "trust": t_net, "dealer": tot_net - f_net - t_net, "total": tot_net})
                        found = True
                        break
            except Exception:
                pass
        if len(records) >= 5:
            break
    return records

def run_swing_diagnosis(code, screenshot_info=None):
    sym, name = resolve_tw_ticker(code)
    if not sym:
        return {"status": "UNABLE", "reason": f"無法識別或查無台股代號「{code}」的真實報價資料。"}

    raw = yf.download([sym, "^TWII"], period="6mo", progress=False, auto_adjust=True, prepost=True, threads=True)
    if raw is None or raw.empty or not isinstance(raw.columns, pd.MultiIndex):
        return {"status": "UNABLE", "reason": "即時行情連線異常或資料不足，無法進行判讀。"}

    close_df = raw["Close"]
    vol_df = raw["Volume"]
    high_df = raw["High"]
    low_df = raw["Low"]
    open_df = raw["Open"]

    if sym not in close_df.columns or close_df[sym].dropna().shape[0] < 25:
        return {"status": "UNABLE", "reason": f"{sym} 歷史 K 線不足 25 個交易日，無法計算完整月線與籌碼動能。"}

    c = close_df[sym].dropna()
    v = vol_df[sym].reindex(c.index).fillna(0)
    h = high_df[sym].reindex(c.index).ffill()
    l = low_df[sym].reindex(c.index).ffill()
    o = open_df[sym].reindex(c.index).ffill()
    mkt = close_df["^TWII"].dropna() if "^TWII" in close_df.columns else pd.Series(dtype=float)

    last_date = c.index[-1].strftime("%Y/%m/%d")
    px = float(c.iloc[-1])
    prev_px = float(c.iloc[-2])
    open_px = float(o.iloc[-1])
    high_px = float(h.iloc[-1])
    low_px = float(l.iloc[-1])
    chg_pct = (px - prev_px) / prev_px * 100

    # 第 1 層：大盤環境判讀（加權指數）
    mkt_env = "無法判定（大盤資料暫缺）"
    if len(mkt) >= 20:
        mkt_px = float(mkt.iloc[-1])
        mkt_ma5 = float(mkt.tail(5).mean())
        mkt_ma20 = float(mkt.tail(20).mean())
        mkt_bias20 = (mkt_px - mkt_ma20) / mkt_ma20 * 100
        if mkt_px > mkt_ma20 and mkt_ma5 > mkt_ma20 and mkt_bias20 >= 1.0:
            mkt_env = f"多頭趨勢盤（大盤站穩月線 {mkt_ma20:,.0f}，順勢拉回偏多）"
        elif mkt_px < mkt_ma20 and mkt_ma5 < mkt_ma20 and mkt_bias20 <= -1.0:
            mkt_env = f"空頭趨勢盤（大盤跌破月線 {mkt_ma20:,.0f}，嚴禁接刀）"
        else:
            mkt_env = f"區間震盪盤（大盤貼近月線 {mkt_ma20:,.0f}，切忌追突破）"

    # 第 2 層：關鍵位置與均線
    ma5 = float(c.tail(5).mean())
    ma10 = float(c.tail(10).mean())
    ma20 = float(c.tail(20).mean())
    ma60 = float(c.tail(60).mean()) if len(c) >= 60 else float(c.mean())
    ma20_prev = float(c.iloc[-6:-1].mean())
    ma20_slope_up = ma20 >= ma20_prev
    bias20 = (px - ma20) / ma20 * 100

    prev_high = float(h.iloc[-2])
    prev_low = float(l.iloc[-2])
    recent_high_20 = float(h.tail(20).max())
    recent_low_10 = float(l.tail(10).min())

    rs_20 = None
    if len(mkt) >= 21 and len(c) >= 21:
        stk_ret20 = (c.iloc[-1] / c.iloc[-21] - 1) * 100
        mkt_ret20 = (mkt.iloc[-1] / mkt.iloc[-21] - 1) * 100
        rs_20 = round(float(stk_ret20 - mkt_ret20), 2)

    # 第 4 層（日線替代版）：OBV、量價行為（努力與結果）、法人動向
    direction = np.sign(c.diff().fillna(0))
    obv = (direction * v).cumsum()
    obv_win = obv.tail(60)
    obv_std = float(obv_win.std())
    obv_z = round(float((obv.iloc[-1] - obv_win.mean()) / obv_std), 2) if obv_std > 0 else 0.0
    obv_ma20_series = obv.rolling(20).mean()
    obv_ma20 = float(obv_ma20_series.iloc[-1])
    obv_above_ma = float(obv.iloc[-1]) >= obv_ma20

    # OBV 形態偵測（藍線 vs 黃線、極值鈍化、低檔收斂、真實出貨、價跌量不減）
    obv_diff_series = (obv - obv_ma20_series) / obv_ma20_series.abs().replace(0, np.nan) * 100
    obv_diff_win = obv_diff_series.tail(60).dropna()
    obv_pct_now = float(obv_diff_series.iloc[-1]) if pd.notna(obv_diff_series.iloc[-1]) else 0.0
    obv_pct_prev = float(obv_diff_series.iloc[-2]) if len(obv_diff_series) >= 2 and pd.notna(obv_diff_series.iloc[-2]) else obv_pct_now
    obv_pct_3d = float(obv_diff_series.iloc[-3]) if len(obv_diff_series) >= 3 and pd.notna(obv_diff_series.iloc[-3]) else obv_pct_now

    obv_blue_up = float(obv.iloc[-1]) > float(obv.iloc[-2])
    obv_blue_3d_down = float(obv.iloc[-1]) < float(obv.iloc[-3]) if len(obv) >= 3 else False
    obv_yellow_3d_down = float(obv_ma20_series.iloc[-1]) < float(obv_ma20_series.iloc[-3]) if len(obv_ma20_series.dropna()) >= 3 else False
    price_3d_chg = (px / float(c.iloc[-3]) - 1) * 100 if len(c) >= 3 else 0.0
    price_5d_chg = (px / float(c.iloc[-5]) - 1) * 100 if len(c) >= 5 else 0.0

    obv_pattern_msg = None
    if len(obv_diff_win) >= 20:
        q85 = float(obv_diff_win.quantile(0.85))
        q15 = float(obv_diff_win.quantile(0.15))
        recent_5d_max_diff = float(obv_diff_series.tail(5).max())
        recent_10d_min_diff = float(obv_diff_series.tail(10).min())

        if (recent_5d_max_diff >= q85 or obv_z >= 1.5) and not obv_blue_up and price_3d_chg < 1.5:
            obv_pattern_msg = f"⚠️ OBV 高檔極值鈍化（強弱值 {obv_pct_now:+.1f}%）：藍線持平或下修且價格推不動，高機率震盪，防範獲利回吐。"
        elif (recent_10d_min_diff <= q15 or obv_z <= -1.2) and obv_pct_now > obv_pct_prev >= obv_pct_3d and chg_pct > 0:
            obv_pattern_msg = f"🟢 低檔 OBV 恐慌收斂翻揚（強弱值 {obv_pct_now:+.1f}%）：賣壓收斂且價格轉強，可依劇本觀察右側試單點。"
        elif not obv_above_ma and obv_blue_3d_down and obv_yellow_3d_down and obv_pct_now < obv_pct_prev:
            obv_pattern_msg = f"🔴 OBV 真實出貨警訊（強弱值 {obv_pct_now:+.1f}%）：藍線與黃線同步下修、柱狀體萎縮，多方力竭。"
        elif price_5d_chg <= -2.0 and float(obv.iloc[-1]) >= float(obv.iloc[-5]):
            if obv_above_ma and chg_pct > 0:
                obv_pattern_msg = f"👀 價跌 OBV 不破底（低檔承接／偷買）：近 5 日回檔但籌碼抗跌，留意換手轉強。"
            else:
                obv_pattern_msg = f"⚠️ 價跌 OBV 橫盤（留意大戶被動攤平）：尚未出現積極紅柱換手，宜觀望確認。"

    vol_ma5 = float(v.iloc[-6:-1].mean()) if len(v) >= 6 else float(v.mean())
    vol_ratio = float(v.iloc[-1]) / vol_ma5 if vol_ma5 > 0 else 1.0
    upper_shadow = high_px - max(px, open_px)
    lower_shadow = min(px, open_px) - low_px
    body = abs(px - open_px)

    if vol_ratio >= 1.5 and (chg_pct <= 0.5 or upper_shadow > max(body, px * 0.01)):
        effort_result = f"⚠️ 量價異常（買多漲不動）：量能達 5 日均量 {vol_ratio:.1f} 倍但推升受阻，上方存在供給壓力。"
    elif vol_ratio >= 1.25 and chg_pct <= -1.0 and lower_shadow > max(body, px * 0.01):
        effort_result = f"👀 下檔承接（賣壓被吸收）：量能為 5 日均量 {vol_ratio:.1f} 倍且留明顯下影線，低檔有買盤承接。"
    elif vol_ratio <= 0.75:
        effort_result = f"量縮整理：今日量能僅為 5 日均量 {vol_ratio:.1f} 倍，籌碼暫時觀望。"
    else:
        effort_result = f"量價正常：今日量能約為 5 日均量 {vol_ratio:.1f} 倍。"

    inst_records = fetch_latest_inst_flow(code)
    inst_5d_sum = sum(r["total"] for r in inst_records) if inst_records else None
    foreign_5d = sum(r["foreign"] for r in inst_records) if inst_records else None
    trust_5d = sum(r["trust"] for r in inst_records) if inst_records else None

    smart_money_signals = [effort_result]
    if obv_pattern_msg:
        smart_money_signals.append(obv_pattern_msg)
    if obv_above_ma and obv_z > 0:
        smart_money_signals.append(f"OBV 籌碼動能偏多（Z={obv_z:+.2f}，站穩 20 日均量線）")
    elif not obv_above_ma and obv_z < 0:
        smart_money_signals.append(f"OBV 資金動能偏弱（Z={obv_z:+.2f}，低於 20 日均量線）")
    else:
        smart_money_signals.append(f"OBV 資金動能中性拉鋸（Z={obv_z:+.2f}）")

    if inst_records:
        if inst_5d_sum > 0:
            smart_money_signals.append(f"近 {len(inst_records)} 日三大法人合計買超 {inst_5d_sum:+,d} 張（外資 {foreign_5d:+,d} / 投信 {trust_5d:+,d}）")
        else:
            smart_money_signals.append(f"近 {len(inst_records)} 日三大法人合計賣超 {inst_5d_sum:+,d} 張（外資 {foreign_5d:+,d} / 投信 {trust_5d:+,d}）")
    else:
        smart_money_signals.append("盤中／休市期間法人最新盤後明細尚未公布，以量價 OBV 為主")

    if screenshot_info and screenshot_info.get("red_green_ratio") is not None:
        rg = screenshot_info["red_green_ratio"]
        smart_money_signals.append(f"截圖副圖紅柱佔比 {rg}%（{'買盤主導' if rg >= 55 else ('賣壓較重' if rg <= 42 else '多空均衡')}）")

    # 第 3、5、7 層：狀態總結、條件劇本、失效點與均線分批結構出場
    if px < ma20 and px < ma10:
        verdict = "SELL"
        title = "🔴 結構偏弱 / 嚴禁接刀（位於月線與十日線之下）"
        color = "#15803d"
        bg = "#f0fdf4"
        long_cond = f"需帶量重新站回 20MA 月線（{ma20:.1f}）且回測不破，才具備重新轉多條件。"
        no_trade_cond = f"在 {recent_low_10:.1f}～{ma20:.1f} 區間震盪且量能不足時，維持觀望不進場。"
        invalid_cond = f"跌破近 10 日前低（{recent_low_10:.1f}）代表弱勢延續，多頭假設完全失效。"
    elif px >= ma20 and ma10 >= ma20 and bias20 > 12.0:
        verdict = "HOLD"
        title = "🟡 乖離過大 / 暫不追高（防追高濾網觸發）"
        color = "#b45309"
        bg = "#fffbeb"
        long_cond = f"等待股價拉回測試 5MA（{ma5:.1f}）或 10MA（{ma10:.1f}）守穩並再出買盤承接。"
        no_trade_cond = f"目前距月線乖離 +{bias20:.1f}%（>12%），遠離關鍵支撐位置，空手不追價。"
        invalid_cond = f"收盤跌破 10MA（{ma10:.1f}）代表短線急漲動能結束。"
    elif px >= ma20 and px >= ma5 and ma20_slope_up and obv_above_ma and (rs_20 is None or rs_20 >= 0) and (inst_5d_sum is None or inst_5d_sum >= 0):
        verdict = "BUY"
        title = "🟢 偏多共振（趨勢位置 ＋ 主力籌碼同步轉強）"
        color = "#dc2626"
        bg = "#fef2f2"
        long_cond = f"已站穩 5MA（{ma5:.1f}）與上揚月線（{ma20:.1f}），回測昨日低點（{prev_low:.1f}）或 5MA 不破維持偏多。"
        no_trade_cond = f"若爆量衝擊前高（{recent_high_20:.1f}）卻收長上影線推不動，不追價。"
        invalid_cond = f"收盤有效跌破 20MA 月線（{ma20:.1f}）即代表波段做多理由失效。"
    else:
        verdict = "HOLD"
        title = "🟡 區間觀察 / 等待右側確認（多空臨界）"
        color = "#b45309"
        bg = "#fffbeb"
        long_cond = f"若帶量站穩 {max(ma5, ma20):.1f}（關鍵均線）且拉回守住，才轉為偏多執行。"
        no_trade_cond = f"股價卡在 {min(ma5, ma20):.1f}～{max(prev_high, ma20):.1f} 區間中間且方向不明時，不做交易。"
        invalid_cond = f"帶量跌破 {min(ma5, ma10, ma20):.1f} 且反彈站不回，視為轉弱失效。"

    return {
        "status": "OK",
        "code": code,
        "name": name,
        "sym": sym,
        "last_date": last_date,
        "mkt_env": mkt_env,
        "px": px,
        "chg_pct": chg_pct,
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma60": ma60,
        "bias20": bias20,
        "prev_high": prev_high,
        "prev_low": prev_low,
        "recent_high_20": recent_high_20,
        "recent_low_10": recent_low_10,
        "rs_20": rs_20,
        "obv_z": obv_z,
        "inst_records": inst_records,
        "smart_money_signals": smart_money_signals,
        "verdict": verdict,
        "title": title,
        "color": color,
        "bg": bg,
        "long_cond": long_cond,
        "no_trade_cond": no_trade_cond,
        "invalid_cond": invalid_cond,
    }
