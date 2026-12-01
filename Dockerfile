FROM python:3.12.12-alpine3.22

RUN apk add --no-cache tzdata \
    && pip install --no-cache-dir PyYAML==6.0.3 \
    && addgroup -g 1000 beacon \
    && adduser -D -H -u 1000 -G beacon beacon

ENV PYTHONDONTWRITEBYTECODE=1 \
    BEACON_SNIPPETS_SAMPLE=/app/snippets.sample.yaml \
    BEACON_SAMPLE=/app/beacon.sample.yaml
COPY app /app
COPY www /www
COPY config/beacon.sample.yaml /app/beacon.sample.yaml
COPY config/snippets.sample.yaml /app/snippets.sample.yaml

USER 1000:1000
HEALTHCHECK --interval=1m --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- "http://127.0.0.1:${PORT:-4000}/healthz" || exit 1
CMD ["python3", "-u", "/app/server.py"]
