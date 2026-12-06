"""ربات دانلود اینستاگرام: لینک بگیر، ویدیو + MP3 بفرست.

اجرا روی کامپیوتر:   python bot.py            (حالت polling)
اجرا روی Render:      متغیر RENDER_EXTERNAL_URL خودکار ست می‌شود -> حالت webhook
"""
import asyncio
import base64
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import yt_dlp
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("instabot")

TOKEN = os.environ["BOT_TOKEN"]
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "20"))
MAX_UPLOAD = 49 * 1024 * 1024  # سقف ۵۰ مگ Bot API
ADMIN_ID = os.environ.get("ADMIN_ID")  # اختیاری: آیدی عددی خودت، بدون سقف روزانه

URL_RE = re.compile(r"https?://(?:www\.|m\.)?instagram\.com/(?:[\w.]+/)?(?:reel|reels|p|tv)/[\w-]+", re.I)

# کوکی اختیاری برای پست‌هایی که لاگین می‌خواهند (از یک اکانت فرعی!)
COOKIE_FILE = None
if os.environ.get("IG_COOKIES_B64"):
    COOKIE_FILE = Path(tempfile.gettempdir()) / "ig_cookies.txt"
    COOKIE_FILE.write_bytes(base64.b64decode(os.environ["IG_COOKIES_B64"]))
elif Path("cookies.txt").exists():
    COOKIE_FILE = Path("cookies.txt")

cache: dict[str, tuple[str | None, str | None]] = {}  # shortcode -> (video file_id, audio file_id)
usage: dict[int, list[float]] = defaultdict(list)
queue_lock = asyncio.Semaphore(1)  # یکی‌یکی دانلود کن تا اینستاگرام گیر ندهد


def shortcode(url: str) -> str:
    return url.rstrip("/").split("/")[-1]


def over_limit(user_id: int) -> bool:
    if ADMIN_ID and str(user_id) == ADMIN_ID:
        return False
    now = time.time()
    usage[user_id] = [t for t in usage[user_id] if now - t < 86400]
    return len(usage[user_id]) >= DAILY_LIMIT


def download(url: str, workdir: Path) -> tuple[Path | None, Path | None, str]:
    """ویدیو را دانلود و صدایش را MP3 می‌کند. خروجی: (ویدیو، صدا، کپشن)"""
    opts = {
        "outtmpl": str(workdir / "%(id)s.%(ext)s"),
        # فرمتی که صدا دارد؛ اگر نبود، تصویر و صدا جدا گرفته و ادغام می‌شوند
        "format": "b[ext=mp4][acodec!=none]/bv*[ext=mp4]+ba/b",
        "merge_output_format": "mp4",
        "quiet": True,
        "noprogress": True,
        "noplaylist": False,
        "socket_timeout": 30,
    }
    if COOKIE_FILE:
        opts["cookiefile"] = str(COOKIE_FILE)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    title = (info.get("description") or info.get("title") or "")[:200]
    uploader = info.get("uploader") or info.get("channel") or ""

    videos = sorted(workdir.glob("*.mp4"))
    video = videos[0] if videos else None
    audio = None
    if video:
        audio = workdir / "audio.mp3"
        r = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(audio)],
            capture_output=True,
        )
        if r.returncode != 0 or not audio.exists() or audio.stat().st_size < 1000:
            audio = None  # ویدیوی بی‌صدا
        if video.stat().st_size > MAX_UPLOAD:
            small = workdir / "small.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf", "scale=-2:720", "-c:v", "libx264",
                 "-crf", "30", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", str(small)],
                capture_output=True,
            )
            video = small if small.exists() and small.stat().st_size <= MAX_UPLOAD else None
    caption = f"📥 {uploader}" if uploader else "📥"
    return video, audio, caption


def probe(path: Path) -> tuple[int | None, int | None, int | None]:
    """ابعاد و مدت ویدیو تا تلگرام پیش‌نمایش درست نشان دهد."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:format=duration", "-of", "default=nw=1:nk=1", str(path)],
                       capture_output=True, text=True)
    try:
        w, h, d = r.stdout.split()[:3]
        return int(w), int(h), int(float(d))
    except ValueError:
        return None, None, None


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام 👋\nلینک ریلز یا پست اینستاگرام رو بفرست تا ویدیو و آهنگش (MP3) رو برات بفرستم.\n\n"
        f"• هر نفر روزی {DAILY_LIMIT} دانلود\n• پیج‌های خصوصی دانلود نمی‌شن\n• فقط برای استفادهٔ شخصی"
    )


async def handle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    m = URL_RE.search(msg.text or "")
    if not m:
        await msg.reply_text("لینک اینستاگرام پیدا نکردم. لینک ریلز یا پست رو بفرست (مثل instagram.com/reel/...).")
        return
    url = m.group(0)
    code = shortcode(url)
    user = msg.from_user.id

    if code in cache:  # قبلاً دانلود شده: فوری از سرور تلگرام بفرست
        vid, aud = cache[code]
        if vid:
            await msg.reply_video(vid)
        if aud:
            await msg.reply_audio(aud)
        return

    if over_limit(user):
        await msg.reply_text("سهمیهٔ امروزت تموم شده 🙏 فردا دوباره امتحان کن.")
        return
    usage[user].append(time.time())

    status = await msg.reply_text("⏳ در حال دانلود...")
    workdir = Path(tempfile.mkdtemp(prefix="ig_"))
    try:
        async with queue_lock:
            await ctx.bot.send_chat_action(msg.chat_id, ChatAction.UPLOAD_VIDEO)
            video, audio, caption = await asyncio.to_thread(download, url, workdir)
        if not video:
            await status.edit_text("ویدیو پیدا نشد یا خیلی بزرگ بود 😕")
            return
        w, h, dur = probe(video)
        v = await msg.reply_video(video.open("rb"), caption=caption, supports_streaming=True,
                                  width=w, height=h, duration=dur,
                                  read_timeout=120, write_timeout=120)
        a = None
        if audio:
            a = await msg.reply_audio(audio.open("rb"), title=f"instagram_{code}", filename=f"{code}.mp3",
                                      read_timeout=120, write_timeout=120)
        cache[code] = (v.video.file_id if v.video else None, a.audio.file_id if a and a.audio else None)
        await status.delete()
    except yt_dlp.utils.DownloadError as e:
        log.warning("download error %s: %s", url, e)
        usage[user].pop()  # خطا جزو سهمیه حساب نشود
        text = str(e).lower()
        if "login" in text or "private" in text or "rate" in text:
            await status.edit_text("اینستاگرام اجازهٔ دانلود این پست رو نداد (خصوصی یا محدودیت موقت). چند دقیقه بعد دوباره امتحان کن.")
        else:
            await status.edit_text("دانلود نشد 😕 مطمئن شو لینک درسته و پست عمومیه.")
    except Exception:
        log.exception("failed %s", url)
        usage[user].pop()
        await status.edit_text("یه خطا پیش اومد، دوباره امتحان کن.")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def single_instance():
    """اگر ربات از قبل روی همین کامپیوتر روشن است، دومی بسته شود (کد خروج ۳)."""
    import socket, sys
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 47831))
    except OSError:
        log.info("already running, exiting")
        sys.exit(3)
    return s  # تا آخر برنامه باز بماند


def main():
    _lock = single_instance()
    asyncio.set_event_loop(asyncio.new_event_loop())  # لازم برای پایتون ۳.۱۴ به بعد
    app =Application.builder().token(TOKEN).concurrent_updates(True).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle))

    public_url = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL")
    if public_url:
        port = int(os.environ.get("PORT", "10000"))
        log.info("webhook mode on %s", public_url)
        app.run_webhook(listen="0.0.0.0", port=port, url_path=TOKEN.split(":")[0],
                        webhook_url=f"{public_url}/{TOKEN.split(':')[0]}",
                        secret_token=TOKEN.split(":")[1][:32].replace("-", "_"))
    else:
        log.info("polling mode")
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
