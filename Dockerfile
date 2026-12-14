FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Europe/Moscow \
    OUTPUT_DIR=/data

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata libcairo2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY generate_feeds.py convert_plans.py scheduler.py ./
RUN pip install --no-cache-dir CairoSVG==2.8.2 Pillow==12.0.0
RUN mkdir -p /data

CMD ["python", "/app/scheduler.py"]
