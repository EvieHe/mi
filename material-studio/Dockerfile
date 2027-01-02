FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir Pillow==12.0.0
COPY server.py analytics.py video_jobs.py seed.json ./
COPY static ./static
ENV BIND=0.0.0.0 PORT=8765 MI_DB=/data/mi.sqlite3 PYTHONUNBUFFERED=1
RUN groupadd -g 10001 mi && useradd -u 10001 -g mi -s /usr/sbin/nologin mi && mkdir -p /data && chown -R mi:mi /data /app
USER mi
EXPOSE 8765
CMD ["python","server.py"]
