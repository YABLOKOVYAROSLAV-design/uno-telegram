FROM python:3.12-slim
WORKDIR /app
COPY game.py server.py index.html ./
ENV PORT=8080 DB_PATH=/data/uno.sqlite
RUN mkdir /data
VOLUME /data
EXPOSE 8080
CMD ["python","server.py"]
