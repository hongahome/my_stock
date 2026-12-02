import json
import os
import requests
from swing_diag_engine import run_swing_diagnosis


def push_line_message(user_id, message_text):
  access_token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
  url = "https://api.line.me/v2/bot/message/push"
  headers = {
      "Content-Type": "application/json",
      "Authorization": f"Bearer {access_token}",
  }
  data = {"to": user_id, "messages": [{"type": "text", "text": message_text}]}
  response = requests.post(url, headers=headers, json=data)
  if response.status_code == 200:
    print(f"成功推播給 {user_id}")
  else:
    print(f"推播失敗: {response.text}")


def generate_market_report():
  report = "🤖【台美股量化戰情室自動戰報】\n"
  report += "====================\n"

  # 讀取 watchlist.json 進行自動化多標的掃描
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
  if user_id:
    message = generate_market_report()
    push_line_message(user_id, message)
  else:
    print("尚未設定 LINE_USER_ID")
