name: Daily Stock Line Notify

on:
  schedule:
    # 早上 8:15 (台灣時間 UTC+8 -> 00:15 UTC)，下午 4:30 (台灣時間 UTC+8 -> 08:30 UTC)
    - cron: '15 0 * * 1-5'
    - cron: '30 8 * * 1-5'
  workflow_dispatch:

jobs:
  run-notify:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.10'

      - name: Install dependencies
        run: |
          pip install requests pandas

      - name: Run Line Bot Push
        env:
          LINE_CHANNEL_ACCESS_TOKEN: ${{ secrets.LINE_CHANNEL_ACCESS_TOKEN }}
          LINE_USER_ID: ${{ secrets.LINE_USER_ID }}
        run: |
          python line_bot_push.py
