FROM python:3.12-slim

LABEL org.opencontainers.image.title="Layerling Text Studio" \
      org.opencontainers.image.description="Edit the text and colors of Layerling designs and export multicolor 3MF" \
      org.opencontainers.image.source="https://github.com/homerjatmoes/layerling-text-studio" \
      org.opencontainers.image.licenses="GPL-3.0-or-later AND AGPL-3.0-only"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    DATA_DIR=/data \
    PUID=10001 \
    PGID=10001

# OpenCascade (cadquery-ocp, for STEP parts) links against these X11/OpenGL libraries even when nothing is drawn.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libx11-6 libxrender1 libxext6 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ /app/
COPY entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh && mkdir -p /data

VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8080\")}/healthz')" || exit 1

# Starts as root only long enough to fix /data ownership, then runs as PUID:PGID.
ENTRYPOINT ["/entrypoint.sh"]
