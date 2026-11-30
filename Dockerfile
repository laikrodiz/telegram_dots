FROM python:3.12-slim
WORKDIR /app
COPY relay/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 BRIDGE_STATE_DIR=/state
USER 10001:10001
CMD ["python", "/app/telegram_worker.py"]
