import os
import re
import threading
from urllib.parse import quote
import requests
from flask import Flask, request, abort
from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError
from linebot.models import MessageEvent, TextMessage, TextSendMessage, AudioSendMessage
import yt_dlp

app = Flask(__name__)

LINE_CHANNEL_ACCESS_TOKEN = os.environ.get('LINE_CHANNEL_ACCESS_TOKEN', '')
LINE_CHANNEL_SECRET = os.environ.get('LINE_CHANNEL_SECRET', '')

GAS_WEBAPP_URL = "https://script.google.com/macros/s/AKfycbwyGfmbtBTHjHIJQHiP3iWbLgQeR70X6QiEqYRgg8QOVuiRoiW-krS-f03rGy63D5g/exec?openExternalBrowser=1"

line_bot_api = LineBotApi(LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)


@app.route("/", methods=['GET'])
def health_check():
    return "FB & YT Audio Bot is running!", 200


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
    match = re.search(r'(https?://[^\s]+)', text)
    return match.group(1) if match else None


def extract_youtube_id(url):
    match = re.search(r'(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|embed/|live/))([a-zA-Z0-9_-]{11})', url)
    return match.group(1) if match else None


def get_youtube_title(yt_id):
    try:
        oembed_url = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={yt_id}&format=json"
        res = requests.get(oembed_url, timeout=10)
        if res.status_code == 200:
            return res.json().get('title', 'YouTube 歌曲')
    except Exception:
        pass
    return 'YouTube 歌曲'


def save_to_google_drive(title, audio_url=None, owner="老吳", file_id=None):
    try:
        clean_gas_url = GAS_WEBAPP_URL.split('?')[0]
        payload = {"title": title, "owner": owner}
        if file_id:
            payload["fileId"] = file_id
        if audio_url:
            payload["audioUrl"] = audio_url
        requests.post(clean_gas_url, json=payload, timeout=30)
    except Exception as e:
        print(f"上傳至 GAS 失敗: {e}")


@handler.add(MessageEvent, message=TextMessage)
def handle_message(event):
    user_id = event.source.user_id
    user_text = event.message.text.strip()

    try:
        profile = line_bot_api.get_profile(user_id)
        owner = profile.display_name
    except Exception:
        owner = "老吳"

    personal_url = f"{GAS_WEBAPP_URL}&user={quote(owner)}"
    url = extract_url(user_text)

    if not url:
        guide_msg = (
            f"🎵 你好，{owner}！\n"
            f"傳送 FB、IG、TikTok 或 YouTube 網址給我，就會自動存入你的專屬歌單！\n\n"
            f"📻 打開你的專屬點唱機：\n{personal_url}"
        )
        line_bot_api.reply_message(event.reply_token, TextSendMessage(text=guide_msg))
        return

    # ✅ 如果是 YouTube 網址：不下載、不爬蟲，直接抓歌名並記錄 yt:ID
    yt_id = extract_youtube_id(url)
    if yt_id:
        title = get_youtube_title(yt_id)
        threading.Thread(
            target=save_to_google_drive,
            kwargs={"title": title, "owner": owner, "file_id": f"yt:{yt_id}"}
        ).start()

        reply_msg = (
            f"📺 已將 YouTube 歌曲存入【{owner}】的歌單：\n"
            f"{title}\n\n"
            f"📻 點擊打開點唱機直接播放：\n{personal_url}"
        )
        line_bot_api.reply_message(event.reply_token, TextSendMessage(text=reply_msg))
        return

    # ✅ 如果是 FB / IG / TikTok 網址：維持原本的音訊解析與存檔
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'format': 'bestaudio[ext=m4a]/bestaudio/best',
        'skip_download': True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            title = info.get('title') or '精選歌曲'
            audio_url = info.get('url')
            duration_sec = info.get('duration') or 60
            duration_ms = int(duration_sec * 1000)

            if not audio_url:
                raise ValueError("無法取得音訊串流網址")

            threading.Thread(
                target=save_to_google_drive,
                kwargs={"title": title, "audio_url": audio_url, "owner": owner}
            ).start()

            reply_msg = (
                f"🎵 已存入【{owner}】的專屬歌單：\n"
                f"{title}\n\n"
                f"👇 點擊播放，或打開你的專屬點唱機連續收聽：\n"
                f"{personal_url}"
            )
            messages = [
                TextSendMessage(text=reply_msg),
                AudioSendMessage(original_content_url=audio_url, duration=duration_ms)
            ]
            line_bot_api.reply_message(event.reply_token, messages)

    except Exception as e:
        error_msg = f"⚠️ 暫時無法提取音樂（{str(e)[:60]}）"
        line_bot_api.reply_message(event.reply_token, TextSendMessage(text=error_msg))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
