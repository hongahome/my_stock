import os
import json
import urllib.request
from taifex_daily import calculate_taifex_data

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

if __name__ == "__main__":
    try:
        data = calculate_taifex_data()
        push_line_message(data["report_text"])
    except Exception as e:
        err_msg = f"⚠️ 台指戰情推播失敗（資料未更新或異常，絕不捏造）：\n{str(e)}"
        print(err_msg)
        if LINE_TOKEN and LINE_USER_ID:
            push_line_message(err_msg)
        raise
