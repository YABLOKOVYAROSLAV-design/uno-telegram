FROM python:3.12-slim
WORKDIR /app
COPY admin.py game.py server.py index.html club.py mafia.py club.html sport.py markets.py markets.html sport.html casino.py bank.py ./
ENV PORT=8080 DB_PATH=/data/uno.sqlite
RUN mkdir -p /data && apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir "Pillow>=11,<14" "aiohttp>=3.13,<4"
EXPOSE 8080
CMD ["python","server.py"]
