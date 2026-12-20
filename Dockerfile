FROM python:3.12-slim
WORKDIR /app
COPY *.py *.html *.pem ./
COPY design-system.css ui.js uno-renderer.js ./
ENV PORT=8080 DB_PATH=/data/uno.sqlite
RUN mkdir -p /data && apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir "Pillow>=11,<14" "aiohttp>=3.13,<4" "sentry-sdk[aiohttp]>=2,<3"
EXPOSE 8080
CMD ["python","server.py"]
