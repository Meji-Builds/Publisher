# ASH brain. Build from the repo root:  docker build -f deploy/Dockerfile -t ash-brain .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    ASH_DATA_DIR=/data ASH_WEB_DIR=/app/web ASH_PROMPTS_DIR=/app/brain/prompts

WORKDIR /app
COPY brain/pyproject.toml brain/
COPY brain/ash brain/ash
COPY brain/prompts brain/prompts
COPY web web
RUN pip install --no-cache-dir ./brain

RUN useradd --create-home --uid 10001 ash && mkdir -p /data && chown ash /data
USER ash
VOLUME ["/data"]
EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8787/health')"
CMD ["ash", "serve", "--host", "0.0.0.0", "--port", "8787"]
