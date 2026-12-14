FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data HOST=0.0.0.0 PORT=8080

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tzdata librsvg2-bin fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o 10001 -g 10001 /data

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py generate.py plans.py index.html viewer.css viewer.js audit.html audit.js catalog.js ./
COPY objects.json project-meta.json declarations.csv ./
COPY brand/ brand/
COPY covers/ covers/
RUN mkdir -p ./plans

USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20m \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3).close()"]
CMD ["python", "server.py"]
