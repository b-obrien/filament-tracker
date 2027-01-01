FROM python:3.13-slim
WORKDIR /app
COPY app.py .
COPY static ./static
ENV DATA_DIR=/data PUID=99 PGID=100
EXPOSE 8484
# app.py switches to an ordinary user (PUID/PGID) before it starts serving
CMD ["python", "app.py"]
