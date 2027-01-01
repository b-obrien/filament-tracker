FROM python:3.13-slim
WORKDIR /app
COPY app.py .
COPY static ./static
# Run as an ordinary user rather than an administrator
RUN useradd app && mkdir /data && chown app /data
USER app
ENV DATA_DIR=/data
EXPOSE 8484
CMD ["python", "app.py"]
