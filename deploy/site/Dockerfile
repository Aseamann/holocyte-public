FROM python:3.12-slim
RUN useradd --create-home --uid 10001 holocyte && mkdir /data && chown holocyte /data
WORKDIR /app
COPY gate.py board.py /app/
COPY public /app/public
USER holocyte
ENV PUBLIC_DIR=/app/public PORT=8790 REQUESTS_FILE=/data/requests.jsonl
EXPOSE 8790
HEALTHCHECK --interval=60s --timeout=5s CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8790/healthz')"
CMD ["python3", "/app/gate.py"]
