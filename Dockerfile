FROM python:3.11-slim-bookworm AS dependencies
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app
COPY requirements.txt .
RUN sed -E '/^(paddle|ultralytics|opencv-|numpy|mcp==)/d' requirements.txt > /tmp/core.txt \
    && pip install --no-cache-dir --no-compile -r /tmp/core.txt
RUN playwright install --with-deps --only-shell chromium && rm -rf /var/lib/apt/lists/*
ARG OCR=1
RUN if [ "$OCR" = 1 ]; then \
        pip install --no-cache-dir --no-compile --no-deps --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 torchvision==0.23.0; fi
RUN if [ "$OCR" = 1 ]; then \
        apt-get update && apt-get install -y --no-install-recommends libgl1 libgomp1 && rm -rf /var/lib/apt/lists/* && \
        grep -E '^(paddle|ultralytics|opencv-|numpy|mcp==)' requirements.txt >/tmp/ocr.txt && \
        pip install --no-cache-dir --no-compile -r /tmp/ocr.txt && pip check; fi

FROM dependencies AS server
# Gateways run from /srv without the core's mounts or environment.
COPY gateways/ /srv/gateways/
COPY shared/ /srv/shared/
COPY languages/ /srv/languages/
RUN cd /srv && python -c "from gateways.discord_client.__main__ import Gateway; Gateway()"
COPY modules/ modules/
COPY shared/ shared/
COPY languages/ languages/
COPY templates/ templates/
COPY assets/ assets/
COPY data/dxdata/dxdata.json data/dxdata/dxdata_version.json data/dxdata/*.csv data/dxdata/
COPY data/images/keep_nameplate.png data/images/
COPY main.py .
RUN test ! -e config.json && test ! -e data/session.key && test ! -e data/dev_tokens.json && test ! -e data/user.json.enc
EXPOSE 5000
CMD ["gunicorn", "-w", "1", "--threads", "8", "-b", "0.0.0.0:5000", "--timeout", "180", "main:app"]
