import os
import re
import threading
import requests
from flask import Flask, request, abort
from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError
from linebot.models import MessageEvent, TextMessage, TextSendMessage, AudioSendMessage
import yt_dlp

app = Flask(__name__)

# 從 Render 環境變數讀取 LINE 金鑰
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get('LINE_CHANNEL_ACCESS_TOKEN', '')
LINE_CHANNEL_SECRET = os.environ.get('LINE_CHANNEL_SECRET', '')

# 你的 Google Apps Script 網頁應用程式網址（兼作私人點唱機入口）
GAS_WEBAPP_URL = "https://script.google.com/macros/s/AKfycbwyGfmbtBTHjHIJQHiP3iWbLgQeR70X6QiEqYRgg8QOVuiRoiW-krS-f03rGy63D5g/exec?openExternalBrowser=1"




line_bot_api = LineBotApi(LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)


@app.route("/", methods=['GET'])
def health_check():
    return "FB Audio Bot (Google Drive Edition) is running!", 200


@app.route("/callback", methods=['POST'])
def callback():
    signature = request.headers.get('X-Line-Signature', '')
    body = request.get_data(as_text=True)

    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)

    return 'OK'


def extract_url(text):
    """從長輩分享的文字中擷取第一個 http/https 網址"""
    match = re.search(r'(https?://[^\s]+)', text)
    return match.group(1) if match else None


def save_to_google_drive(title, audio_url):
    """背景執行：將音訊網址傳送給 GAS，自動存進 Google Drive 與試算表"""
    try:
        payload = {
            "title": title,
            "audioUrl": audio_url
        }
        requests.post(GAS_WEBAPP_URL, json=payload, timeout=30)
    except Exception as e:
        print(f"上傳至 GAS 失敗: {e}")


@handler.add(MessageEvent, message=TextMessage)
def handle_message(event):
    user_text = event.message.text.strip()
    fb_url = extract_url(user_text)

    # 若傳送的不是 FB 網址（或輸入「歌單」、「點唱機」），直接提供點唱機入口
    if not fb_url or ('facebook.com' not in fb_url and 'fb.watch' not in fb_url and 'fb.com' not in fb_url):
        guide_msg = (
            "🎵 老吳的音樂機器人使用方式：\n"
            "1. 在 Facebook 影片按「分享」傳給我，就能轉成純音樂並永久存檔。\n\n"
            f"📻 打開私人點唱機（連續聽歌）：\n{GAS_WEBAPP_URL}"
        )
        line_bot_api.reply_message(event.reply_token, TextSendMessage(text=guide_msg))
        return

    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'format': 'bestaudio[ext=m4a]/bestaudio/best',
        'skip_download': True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(fb_url, download=False)
            title = info.get('title') or 'Facebook 老歌'
            audio_url = info.get('url')
            duration_sec = info.get('duration') or 60
            duration_ms = int(duration_sec * 1000)

            if not audio_url:
                raise ValueError("無法取得音訊串流網址")

            # 開啟背景執行緒，同步把歌曲存進 Google 硬碟「老吳的音樂庫」
            threading.Thread(target=save_to_google_drive, args=(title, audio_url)).start()

            # 使用 reply_message 一次性回覆（完全不扣每月 200 則推播額度！）
            reply_msg = (
                f"🎵 找到歌曲並已自動存入音樂庫：\n"
                f"{title}\n\n"
                f"👇 點擊下方綠色播放鍵立即收聽，或點此打開私人點唱機連續播放：\n"
                f"{GAS_WEBAPP_URL}"
            )
            messages = [
                TextSendMessage(text=reply_msg),
                AudioSendMessage(
                    original_content_url=audio_url,
                    duration=duration_ms
                )
            ]
            line_bot_api.reply_message(event.reply_token, messages)

    except Exception as e:
        error_msg = (
            "⚠️ 這支影片暫時無法提取音樂。\n"
            "可能原因：影片設為「非公開/僅限社團」，或網址不完整。\n"
            f"（系統訊息：{str(e)[:80]}）"
        )
        line_bot_api.reply_message(event.reply_token, TextSendMessage(text=error_msg))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
