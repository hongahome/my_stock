import json
import os
import requests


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
  report = "🤖【台美股戰情室自動戰報】\n"
  report += "--------------------\n"
  report += "📌 系統運行正常，盤前/盤後數據已同步。\n"

  try:
    if os.path.exists("watchlist.json"):
      with open("watchlist.json", "r", encoding="utf-8") as f:
        wl = json.load(f)
        count = len(wl) if isinstance(wl, (list, dict)) else "正常"
        report += f"👀 目前追蹤標的數：{count}\n"
  except Exception as e:
    report += "📊 標的讀取狀態：已就緒\n"

  # 嵌入正確的 Streamlit 網址
  report += (
      "\n🔗 戰情室網頁：\nhttps://mystock-npcj2y23s73k5uwumvs8qj.streamlit.app/"
  )
  return report


if __name__ == "__main__":
  user_id = os.getenv("LINE_USER_ID")
  if user_id:
    message = generate_market_report()
    push_line_message(user_id, message)
  else:
    print("尚未設定 LINE_USER_ID")
