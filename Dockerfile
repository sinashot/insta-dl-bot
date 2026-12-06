FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
# yt-dlp هر بار که سرور بیلد می‌شود به آخرین نسخه آپدیت می‌شود
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir -U yt-dlp
COPY bot.py .
CMD ["python", "bot.py"]
