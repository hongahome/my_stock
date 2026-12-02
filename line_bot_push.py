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


if __name__ == "__main__":
  sample_message = "🤖【台美股戰情系統】\n指定名單推播測試成功！之後只有名單內的人會收到通知。"
  target_user_ids = [
      os.getenv("LINE_USER_ID"),
  ]
  for uid in target_user_ids:
    if uid:
      push_line_message(uid, sample_message)
