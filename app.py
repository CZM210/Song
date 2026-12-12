import os
import re
import threading
from flask import Flask, request, abort
from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError
from linebot.models import MessageEvent, TextMessage, TextSendMessage, AudioSendMessage
import yt_dlp

app = Flask(__name__)

# 從 Render 的環境變數讀取 LINE 金鑰（安全不外洩）
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get('LINE_CHANNEL_ACCESS_TOKEN', '')
LINE_CHANNEL_SECRET = os.environ.get('LINE_CHANNEL_SECRET', '')

line_bot_api = LineBotApi(LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)


@app.route("/", methods=['GET'])
def health_check():
    """供 Render 檢查服務是否正常運作"""
    return "FB Audio Bot is running!", 200


@app.route("/callback", methods=['POST'])
def callback():
    """接收 LINE Webhook 訊息"""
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


def process_fb_audio(user_id, fb_url):
    """背景執行：解析 FB 純音訊並推播回傳給長輩"""
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'format': 'bestaudio[ext=m4a]/bestaudio/best',
        'skip_download': True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(fb_url, download=False)
            title = info.get('title') or 'Facebook 音樂'
            audio_url = info.get('url')
            # 取得音訊長度（毫秒），若無則預設 60000 毫秒 (1分鐘)
            duration_sec = info.get('duration') or 60
            duration_ms = int(duration_sec * 1000)

            if not audio_url:
                raise ValueError("無法取得音訊串流網址")

            # 傳送「可直接播放的語音/音樂訊息」與「歌名提示」
            messages = [
                TextSendMessage(text=f"🎵 找到歌曲囉：\n{title}\n\n請直接點擊下方綠色播放鍵收聽 👇"),
                AudioSendMessage(
                    original_content_url=audio_url,
                    duration=duration_ms
                )
            ]
            line_bot_api.push_message(user_id, messages)

    except Exception as e:
        error_msg = (
            "⚠️ 這支影片暫時無法提取音樂。\n"
            "可能原因：影片設為「非公開/僅限社團」，或網址不完整。\n"
            f"（系統訊息：{str(e)[:80]}）"
        )
        line_bot_api.push_message(user_id, TextSendMessage(text=error_msg))


@handler.add(MessageEvent, message=TextMessage)
def handle_message(event):
    user_text = event.message.text.strip()
    fb_url = extract_url(user_text)

    if not fb_url or ('facebook.com' not in fb_url and 'fb.watch' not in fb_url and 'fb.com' not in fb_url):
        line_bot_api.reply_message(
            event.reply_token,
            TextSendMessage(text="請在 Facebook 影片按「分享」→「複製連結」或直接分享給我，我就能幫您轉成音樂喔！")
        )
        return

    # 1. 先秒回長輩安撫訊息（避免超過 LINE Webhook 回應時間限制）
    line_bot_api.reply_message(
        event.reply_token,
        TextSendMessage(text="⏳ 收到！正在幫您把影片轉成純音樂，請稍等約 5～10 秒...")
    )

    # 2. 開啟背景執行緒處理 yt-dlp 解析，完成後主動推播
    user_id = event.source.user_id
    threading.Thread(target=process_fb_audio, args=(user_id, fb_url)).start()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
