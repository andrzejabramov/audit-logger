FROM python:3.12-slim

# Создаём пользователя (не root)
RUN groupadd -r audit && useradd -r -g audit -m audit

WORKDIR /app

# Копируем зависимости
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем код
COPY app/ ./app/

# Создаём директорию для логов
RUN mkdir -p /app/logs && chown -R audit:audit /app

USER audit

# Health-check
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8002/health')" || exit 1

EXPOSE 8002

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002"]