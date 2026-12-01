FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg poppler-utils tesseract-ocr tesseract-ocr-eng ca-certificates && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir 'faster-whisper==1.2.1'
WORKDIR /app
COPY relay/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 BRIDGE_STATE_DIR=/state BRIDGE_ASR_MODEL=/models/whisper-tiny BRIDGE_ASR_PYTHON=/usr/local/bin/python
USER 10001:10001
CMD ["python", "/app/telegram_worker.py"]
