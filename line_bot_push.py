import os
import json
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
from taifex_daily import calculate_taifex_data, save_to_db
from morning_card_report import get_morning_bias_summary

LINE_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
LINE_USER_ID = os.environ.get("LINE_USER_ID", "")


def push_line_message(text: str):
    if not LINE_TOKEN or not LINE_USER_ID:
        raise RuntimeError("【設定錯誤】找不到 LINE_CHANNEL_ACCESS_TOKEN 或 LINE_USER_ID，請檢查 GitHub Secrets。")

    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_TOKEN}"
    }
    payload = {
        "to": LINE_USER_ID,
        "messages": [{"type": "text", "text": text}]
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        print(f"✅ LINE 推播成功！HTTP 狀態碼：{resp.status}")


def build_morning_text(s: dict) -> str:
    vix_str = f"{s['vix']:.1f}" if s["vix"] > 0 else "N/A"
    stop_px = round(s["base_px"] - 120) if s["main_dir"] == "偏多" else round(s["base_px"] + 120)
    lines = [
        f"🎯 【08:15 早盤多空交戰】：{s['headline']}",
        f"📊 多空力道：多方 {s['bull_pct']}% vs 空方 {s['bear_pct']}%",
        f"📌 基準點位：{s['base_px']:,.0f}（{s['px_label']}）",
        "=" * 32,
        f"📈 均線對照：5MA {s['ma5']:,.0f}｜10MA {s['ma10']:,.0f}｜120MA {s['ma120']:,.0f}",
        f"🌎 美股參考：TSM {s['tsm_chg']:+.1f}%｜SMH {s['smh_chg']:+.1f}%｜VIX {vix_str}",
        f"⚡ 淨 Gamma：{s['net_gamma_bil']:+.2f} 億",
        "-" * 32,
        f"🎯 多空分界 (Flip)：{s['bb_line']:,.0f}",
        f"🔹 小區間：{s['small_put']:,.0f} ～ {s['small_call']:,.0f}",
        f"🔸 大區間：{s['big_put']:,.0f} ～ {s['big_call']:,.0f}",
        f"🛡️ 防守停損參考：{stop_px:,.0f}（±120點）",
        f"📅 籌碼基準日：{s['trade_date']}"
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        # 1. 先抓最新期交所資料並寫入資料庫，確保與戰情卡共用同一份基準
        data = calculate_taifex_data()
        save_to_db(data)

        # 2. 依台灣時間區分：中午 12 點前（08:15 排程）推多空交戰；下午（16:30 排程）推盤後撐壓
        tw_hour = datetime.now(ZoneInfo("Asia/Taipei")).hour
        if tw_hour < 12:
            summary = get_morning_bias_summary()
            push_line_message(build_morning_text(summary))
        else:
            push_line_message(data["report_text"])
    except Exception as e:
        err_msg = f"⚠️ 台指戰情推播失敗（資料未更新或異常，絕不捏造）：\n{str(e)}"
        print(err_msg)
        if LINE_TOKEN and LINE_USER_ID:
            push_line_message(err_msg)
        raise
