FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY web ./web
# Face models are fetched once at build time so containers start offline-capable.
ARG FM_RECOGNIZER=arcface
RUN FM_RECOGNIZER=$FM_RECOGNIZER python -m app.models
RUN useradd --create-home --uid 10001 facematch && mkdir -p /data && chown -R facematch /data /app/models
USER facematch
ENV FM_DATA_DIR=/data FM_MODELS_DIR=/app/models
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=4).status==200 else 1)"
CMD ["sh", "-c", "exec gunicorn -k uvicorn.workers.UvicornWorker -w ${FM_API_WORKERS:-4} -b 0.0.0.0:8000 --timeout 600 --graceful-timeout 30 --access-logfile - app.main:app"]
