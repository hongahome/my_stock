import os
import io
import csv
import ssl
import sqlite3
import smtplib
import urllib.request
import urllib.parse
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import time
from email.mime.image import MIMEImage
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import yfinance as yf
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib import font_manager

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "tw_stock_cache.db")
IMG_PATH = os.path.join(APP_DIR, "morning_brief_card.png")

chosen_font = "sans-serif"
available_fonts = {f.name for f in font_manager.fontManager.ttflist}
for fc in ["PingFang TC", "Heiti TC", "Arial Unicode MS", "STHeiti"]:
    if fc in available_fonts:
        chosen_font = fc
        break
plt.rcParams["font.sans-serif"] = [chosen_font]
plt.rcParams["axes.unicode_minus"] = False

ctx = ssl._create_unverified_context()


def _yf_download_retry(*args, **kwargs):
    last_exc = None
    for attempt in range(3):
        try:
            df = yf.download(*args, **kwargs)
            if df is not None and not df.empty:
                return df
            last_exc = RuntimeError("Yahoo Finance returned empty data")
        except Exception as exc:
            last_exc = exc
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"[Yahoo Finance error] download failed after 3 retries: {last_exc}") from last_exc


def fetch_latest_tx_night_close() -> tuple[float, str]:
    """抓取期交所最新臺指期夜盤（盤後）收盤價，抓不到則回傳日盤收盤，絕不捏造"""
    tw_now = datetime.now(ZoneInfo("Asia/Taipei"))
    for i in range(4):
        d = tw_now - timedelta(days=i)
        if d.weekday() >= 5:
            continue
        q_date = d.strftime("%Y/%m/%d")
        payload = urllib.parse.urlencode({
            "down_type": "1", "queryStartDate": q_date, "queryEndDate": q_date, "commodity_id": "TX"
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://www.taifex.com.tw/cht/3/futDataDown", data=payload,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=15) as resp:
                raw = resp.read()
                text = ""
                for enc in ["cp950", "big5", "utf-8"]:
                    try:
                        text = raw.decode(enc)
                        break
                    except Exception:
                        continue
                if not text:
                    continue

                night_close, night_vol = 0.0, -1
                day_close, day_vol = 0.0, -1
                for row in csv.reader(io.StringIO(text)):
                    if len(row) < 18 or row[1].strip() != "TX":
                        continue
                    try:
                        vol = int(row[9].strip()) if row[9].strip().isdigit() else 0
                        c_val = float(row[6].strip())
                        sess = row[17].strip()
                        if "盤後" in sess and vol > night_vol and c_val > 0:
                            night_vol = vol
                            night_close = c_val
                        elif "一般" in sess and vol > day_vol and c_val > 0:
                            day_vol = vol
                            day_close = c_val
                    except Exception:
                        continue
                if night_close > 0:
                    return night_close, f"夜盤收盤 ({q_date})"
                if day_close > 0:
                    return day_close, f"日盤收盤 ({q_date})"
        except Exception:
            continue
    return 0.0, ""


def get_morning_bias_summary() -> dict:
    """回傳與戰情卡同步的多空百分比、方向與 TXO 結構牆"""
    if not os.path.exists(DB_PATH):
        raise RuntimeError(f"找不到資料庫 {DB_PATH}，請先執行 taifex_daily.py。")

    conn = sqlite3.connect(DB_PATH)
    g_row = conn.execute("""
        SELECT trade_date, txf_close, bull_bear_line, small_call, small_put, big_call, big_put, net_gamma_billion
        FROM txo_gamma_levels ORDER BY trade_date DESC LIMIT 1
    """).fetchone()

    if not g_row:
        conn.close()
        raise RuntimeError("資料庫 txo_gamma_levels 無任何期權撐壓資料")

    db_date, db_txf_close, bb_line, small_call, small_put, big_call, big_put, net_g_bil = (
        g_row[0], float(g_row[1]), float(g_row[2]), float(g_row[3]),
        float(g_row[4]), float(g_row[5]), float(g_row[6]), float(g_row[7])
    )

    night_px, px_label = fetch_latest_tx_night_close()
    base_px = night_px if night_px > 0 else db_txf_close
    if base_px <= 0:
        conn.close()
        raise RuntimeError("無法取得有效臺指期夜盤或日盤基準價格")

    df_twii = _yf_download_retry("^TWII", period="8mo", progress=False)
    if isinstance(df_twii.columns, pd.MultiIndex):
        df_twii.columns = df_twii.columns.get_level_values(0)
    df_twii = df_twii.dropna(subset=["Close"])
    if df_twii.empty:
        conn.close()
        raise RuntimeError("無法從 Yahoo Finance 取得加權指數均線資料")

    ma5   = float(df_twii["Close"].rolling(5).mean().iloc[-1])
    ma10  = float(df_twii["Close"].rolling(10).mean().iloc[-1])
    ma120 = float(df_twii["Close"].rolling(120).mean().iloc[-1])

    tsm_chg, smh_chg, vix_val = 0.0, 0.0, 0.0
    try:
        u_df = pd.read_sql_query(
            "SELECT * FROM us_market_daily WHERE trade_date = (SELECT MAX(trade_date) FROM us_market_daily)",
            conn
        )
        if not u_df[u_df["ticker"] == "TSM"].empty:
            tsm_chg = float(u_df[u_df["ticker"] == "TSM"]["chg_pct"].iloc[0])
        if not u_df[u_df["ticker"] == "SMH"].empty:
            smh_chg = float(u_df[u_df["ticker"] == "SMH"]["chg_pct"].iloc[0])
        if not u_df[u_df["ticker"] == "^VIX"].empty:
            vix_val = float(u_df[u_df["ticker"] == "^VIX"]["close"].iloc[0])
    except Exception:
        pass
    conn.close()

    if vix_val <= 0:
        try:
            us_tick = yf.download(["TSM", "SMH", "^VIX"], period="5d", progress=False)["Close"]
            if len(us_tick) >= 2:
                tsm_chg = float((us_tick["TSM"].iloc[-1] / us_tick["TSM"].iloc[-2] - 1) * 100)
                smh_chg = float((us_tick["SMH"].iloc[-1] / us_tick["SMH"].iloc[-2] - 1) * 100)
                vix_val = float(us_tick["^VIX"].iloc[-1])
        except Exception:
            pass

    bull_score, bear_score = 0, 0
    if base_px >= ma120:
        bull_score += 25
    else:
        bear_score += 25

    if (base_px - ma10) >= 0:
        bull_score += 30
    else:
        bear_score += 30

    if base_px >= bb_line and (tsm_chg + smh_chg) >= 0:
        bull_score += 25
    elif base_px < bb_line and (tsm_chg + smh_chg) < 0:
        bear_score += 25
    else:
        bull_score += 10
        bear_score += 10

    if base_px >= ma5:
        bull_score += 20
    else:
        bear_score += 20

    if bull_score >= bear_score:
        main_dir, pct = "偏多", bull_score
        headline = f"進場做多 {pct}%" if pct >= 75 else f"偏多試單 {pct}%"
    else:
        main_dir, pct = "偏空", bear_score
        headline = f"進場做空 {pct}%" if pct >= 75 else f"偏空試單 {pct}%"

    return {
        "trade_date": db_date,
        "base_px": base_px,
        "px_label": px_label,
        "bull_pct": bull_score,
        "bear_pct": bear_score,
        "main_dir": main_dir,
        "pct": pct,
        "headline": headline,
        "ma5": ma5,
        "ma10": ma10,
        "ma120": ma120,
        "bb_line": bb_line,
        "small_call": small_call,
        "small_put": small_put,
        "big_call": big_call,
        "big_put": big_put,
        "net_gamma_bil": net_g_bil,
        "tsm_chg": tsm_chg,
        "smh_chg": smh_chg,
        "vix": vix_val,
    }


def main():
    # 1. 讀取資料庫中昨日算好的 TXO Gamma 結構牆（絕不捏造預設值）
    if not os.path.exists(DB_PATH):
        raise RuntimeError(f"【錯誤】找不到資料庫 {DB_PATH}，請先執行 taifex_daily.py。")

    conn = sqlite3.connect(DB_PATH)
    g_row = conn.execute("""
        SELECT trade_date, txf_close, bull_bear_line, small_call, small_put, big_call, big_put, net_gamma_billion
        FROM txo_gamma_levels ORDER BY trade_date DESC LIMIT 1
    """).fetchone()

    if not g_row:
        conn.close()
        raise RuntimeError("【錯誤】資料庫 txo_gamma_levels 無任何期權撐壓資料，停止生成卡片，絕不捏造數據。")

    db_date, db_txf_close, bb_line, small_call, small_put, big_call, big_put, net_g_bil = (
        g_row[0], float(g_row[1]), float(g_row[2]), float(g_row[3]),
        float(g_row[4]), float(g_row[5]), float(g_row[6]), float(g_row[7])
    )

    # 2. 取得最新夜盤收盤作為開盤基準點位
    night_px, px_label = fetch_latest_tx_night_close()
    base_px = night_px if night_px > 0 else db_txf_close
    if base_px <= 0:
        conn.close()
        raise RuntimeError("【錯誤】無法取得有效臺指期夜盤或日盤基準價格，停止執行。")

    # 3. 抓取加權指數均線（10MA / 120MA）
    df_twii = _yf_download_retry("^TWII", period="8mo", progress=False)
    if isinstance(df_twii.columns, pd.MultiIndex):
        df_twii.columns = df_twii.columns.get_level_values(0)
    df_twii = df_twii.dropna(subset=["Close"])
    if df_twii.empty:
        conn.close()
        raise RuntimeError("【錯誤】無法從 Yahoo Finance 取得加權指數均線資料。")

    ma5   = float(df_twii["Close"].rolling(5).mean().iloc[-1])
    ma10  = float(df_twii["Close"].rolling(10).mean().iloc[-1])
    ma120 = float(df_twii["Close"].rolling(120).mean().iloc[-1])

    # 4. 讀取美股收盤數據（TSM / SMH / VIX）
    tsm_chg, smh_chg, vix_val = 0.0, 0.0, 0.0
    try:
        u_df = pd.read_sql_query("SELECT * FROM us_market_daily WHERE trade_date = (SELECT MAX(trade_date) FROM us_market_daily)", conn)
        if not u_df[u_df["ticker"] == "TSM"].empty: tsm_chg = float(u_df[u_df["ticker"] == "TSM"]["chg_pct"].iloc[0])
        if not u_df[u_df["ticker"] == "SMH"].empty: smh_chg = float(u_df[u_df["ticker"] == "SMH"]["chg_pct"].iloc[0])
        if not u_df[u_df["ticker"] == "^VIX"].empty: vix_val = float(u_df[u_df["ticker"] == "^VIX"]["close"].iloc[0])
    except Exception:
        pass
    conn.close()

    if vix_val <= 0:
        try:
            us_tick = yf.download(["TSM", "SMH", "^VIX"], period="5d", progress=False)["Close"]
            if len(us_tick) >= 2:
                tsm_chg = float((us_tick["TSM"].iloc[-1] / us_tick["TSM"].iloc[-2] - 1) * 100)
                smh_chg = float((us_tick["SMH"].iloc[-1] / us_tick["SMH"].iloc[-2] - 1) * 100)
                vix_val = float(us_tick["^VIX"].iloc[-1])
        except Exception:
            pass

    # 5. 多空力道重判
    bull_score, bear_score = 0, 0
    if base_px >= ma120:
        bull_score += 25
        env_title, env_sub = "多頭規則", f"夜盤 > 120MA {ma120:,.0f}"
    else:
        bear_score += 25
        env_title, env_sub = "空頭規則", f"夜盤 < 120MA {ma120:,.0f}"

    diff_10 = base_px - ma10
    if diff_10 >= 0:
        bull_score += 30
        dir_title, dir_sub = "站上 10MA", f"10MA {ma10:,.0f} · 差 +{diff_10:,.0f}"
    else:
        bear_score += 30
        dir_title, dir_sub = "跌破 10MA", f"10MA {ma10:,.0f} · 差 {diff_10:,.0f}"

    if base_px >= bb_line and (tsm_chg + smh_chg) >= 0:
        bull_score += 25
        gam_title, gam_sub = "正 Gamma", f"{net_g_bil:+.1f} 億 · TSM {tsm_chg:+.1f}%"
    elif base_px < bb_line and (tsm_chg + smh_chg) < 0:
        bear_score += 25
        gam_title, gam_sub = "負 Gamma", f"{net_g_bil:+.1f} 億 · TSM {tsm_chg:+.1f}%"
    else:
        bull_score += 10
        bear_score += 10
        gam_title, gam_sub = "中性 Gamma", f"{net_g_bil:+.1f} 億 · TSM {tsm_chg:+.1f}%"

    if base_px >= ma5:
        bull_score += 20
    else:
        bear_score += 20

    if bull_score >= bear_score:
        main_dir, pct = "偏多", bull_score
        main_color = "#dc2626" if pct >= 75 else "#ea580c"
        action_headline = f"進場做多  {pct}%" if pct >= 75 else f"偏多試單  {pct}%"
        stop_price, stop_note = round(base_px - 120), "跌破 10MA 或 -120 點停損"
    else:
        main_dir, pct = "偏空", bear_score
        main_color = "#15803d" if pct >= 75 else "#0d9488"
        action_headline = f"進場做空  {pct}%" if pct >= 75 else f"偏空試單  {pct}%"
        stop_price, stop_note = round(base_px + 120), "站回 10MA 或 +120 點停損"

    # 6. 繪製戰情卡片
    today_mmdd = datetime.now(ZoneInfo("Asia/Taipei")).strftime("%m/%d")
    fig, ax = plt.subplots(figsize=(11, 6.2), dpi=200)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#ffffff")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    ax.plot([3, 97], [97, 97], color="#ca8a04", linewidth=2.5)
    ax.text(3.5, 92.5, f"{today_mmdd} 08:45 開盤 · 期交所真實 TXO Gamma 與均線判讀（基準：{base_px:,.0f}｜{px_label}）", fontsize=10, color="#475569", fontweight="bold")
    ax.text(3.5, 84.5, action_headline, fontsize=26, color=main_color, fontweight="bold")

    badge = patches.FancyBboxPatch((81, 86), 15.5, 5.5, boxstyle="round,pad=0.6", facecolor="#fef3c7", edgecolor="#f59e0b", linewidth=1)
    ax.add_patch(badge)
    ax.text(88.75, 88.75, "07:30 晨報定案", fontsize=9.5, color="#b45309", ha="center", va="center", fontweight="bold")

    ax.plot([3.5, 3.5], [75.5, 80.5], color="#334155", linewidth=2.5)
    vix_str = f"{vix_val:.1f}" if vix_val > 0 else "N/A"
    ax.text(5.2, 77.2, f"多空力道比：多方 {bull_score}% vs 空方 {bear_score}% ｜ 費半 {smh_chg:+.1f}% · VIX {vix_str} · 籌碼基準 {db_date}", fontsize=10.5, color="#334155")

    card_box = patches.FancyBboxPatch((3.5, 55.5), 93, 17, boxstyle="round,pad=0.4", facecolor="#f8fafc", edgecolor="#cbd5e1", linewidth=1)
    ax.add_patch(card_box)

    cards = [
        ("1", "環境", env_title, env_sub, "#1e293b"),
        ("2", "方向", dir_title, dir_sub, main_color),
        ("3", "Gamma", gam_title, gam_sub, "#1d4ed8"),
        ("4", "狀態", f"{main_dir}控盤 ({pct}%)", f"多空分界 {bb_line:,.0f}", main_color)
    ]
    for idx, (num, lbl, title, sub, t_col) in enumerate(cards):
        cx = 6 + idx * 23.2
        if idx > 0:
            ax.plot([cx - 1.5, cx - 1.5], [57, 71], color="#e2e8f0", linewidth=1)
        circ = patches.Circle((cx + 1.2, 69.2), 1.4, facecolor="#ffffff", edgecolor="#94a3b8", linewidth=1)
        ax.add_patch(circ)
        ax.text(cx + 1.2, 69.2, num, fontsize=8.5, color="#475569", ha="center", va="center", fontweight="bold")
        ax.text(cx + 3.5, 68.5, lbl, fontsize=9.5, color="#64748b")
        ax.text(cx, 63.2, title, fontsize=13.5, color=t_col, fontweight="bold")
        ax.text(cx, 58.2, sub, fontsize=9, color="#64748b")

    ax.text(3.5, 49.5, "怎麼做 & 關鍵支撐壓力（TXO 真實結構牆）", fontsize=11, color="#0f172a", fontweight="bold")
    ax.plot([3.5, 46], [47.5, 47.5], color="#e2e8f0", linewidth=1)

    left_rows = [
        ("小壓力 / 大天花板", f"{small_call:,.0f}  /  {big_call:,.0f}", "#dc2626"),
        ("多空分界 / 小支撐", f"{bb_line:,.0f}  /  {small_put:,.0f}", "#0f172a"),
        ("建議部位 / 大地板", f"倉位 {pct}%  ｜  地板 {big_put:,.0f}", "#15803d"),
        ("防守停損點位", f"{stop_price:,.0f}（{stop_note}）", "#b45309")
    ]
    for i, (k_txt, v_txt, v_col) in enumerate(left_rows):
        ry = 41.5 - i * 9.5
        ax.text(3.5, ry, k_txt, fontsize=9.5, color="#64748b")
        ax.text(18.5, ry, v_txt, fontsize=10.5, color=v_col, fontweight="bold")
        ax.plot([3.5, 46], [ry - 3.2, ry - 3.2], color="#f1f5f9", linewidth=0.8)

    right_panel = patches.FancyBboxPatch((49.5, 8.5), 47, 43.5, boxstyle="round,pad=0.5", facecolor="#fffbeb", edgecolor="#fde68a", linewidth=1)
    ax.add_patch(right_panel)
    ax.text(51.5, 48.2, "會改變判斷的條件（劇本翻轉觸發點）", fontsize=10.5, color="#92400e", fontweight="bold")
    ax.plot([51.5, 94.5], [46, 46], color="#fde68a", linewidth=1)

    if small_put >= bb_line:
        short_1_txt = f"收盤跌破小支撐 {small_put:,.0f}"
        short_2_txt = f"跌破多空分界 {bb_line:,.0f} (轉負 Gamma)"
    else:
        short_1_txt = f"跌破多空分界 {bb_line:,.0f} (轉負 Gamma)"
        short_2_txt = f"收盤跌破小支撐 {small_put:,.0f}"

    ma120_txt = f"跌破 120 日半年線 {ma120:,.0f}" if base_px >= ma120 else f"未站回 120 日半年線 {ma120:,.0f}"
    cond_rows = [
        (f"收盤站穩 10 日均線 {ma10:,.0f} 上方", "做多 80% ~ 100%", "#dc2626"),
        (f"突破小壓力 {small_call:,.0f} 且站穩 VWAP", "軋空追多 100%", "#dc2626"),
        (short_1_txt, "反手偏空 70%", "#15803d"),
        (short_2_txt, "加速做空 100%", "#15803d"),
        (ma120_txt, "換空頭規則重判", "#475569")
    ]
    for i, (c_left, c_right, r_col) in enumerate(cond_rows):
        cy = 40.5 - i * 7.2
        ax.text(51.5, cy, c_left, fontsize=9.5, color="#1e293b")
        ax.text(94.5, cy, c_right, fontsize=9.5, color=r_col, ha="right", fontweight="bold")
        if i < len(cond_rows) - 1:
            ax.plot([51.5, 94.5], [cy - 2.6, cy - 2.6], color="#fef3c7", linewidth=0.8)

    plt.tight_layout(pad=0.2)
    plt.savefig(IMG_PATH, dpi=200, facecolor="#ffffff")
    plt.close()

    sender_email = os.environ.get("SENDER_EMAIL", "hongahome@gmail.com")
    app_password = os.environ.get("GMAIL_APP_PASSWORD", "")
    receiver_email = os.environ.get("RECEIVER_EMAIL", "hongahome@gmail.com")

    if not app_password:
        raise RuntimeError("【設定錯誤】找不到環境變數 GMAIL_APP_PASSWORD，請在 GitHub Secrets 或本機環境設定後再寄信。")

    msg = MIMEMultipart("related")
    msg["Subject"] = f"🎯 {today_mmdd} 開盤多空戰情卡：{action_headline}（支撐 {small_put:,.0f} / 壓力 {small_call:,.0f}）"
    msg["From"] = sender_email
    msg["To"] = receiver_email

    html_body = f"""
    <html><body style="font-family: -apple-system, 'PingFang TC', sans-serif; color: #1e293b;">
    <p>早安！今日開盤前多空量化戰情卡已自動生成（含期交所真實 TXO Gamma 結構牆與夜盤動態重判）：</p>
    <img src="cid:morning_card" style="max-width: 100%; border: 1px solid #cbd5e1; border-radius: 8px;" />
    </body></html>
    """
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    with open(IMG_PATH, "rb") as img_f:
        img_part = MIMEImage(img_f.read())
        img_part.add_header("Content-ID", "<morning_card>")
        img_part.add_header("Content-Disposition", "inline", filename="morning_brief_card.png")
        msg.attach(img_part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender_email, app_password)
        server.sendmail(sender_email, receiver_email, msg.as_string())
    print(f"✅ 內嵌戰情卡片的早報已成功寄出至 {receiver_email}！")


if __name__ == "__main__":
    main()
