FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY service ./service
COPY policy.json ./policy.json
COPY static ./static

RUN useradd --create-home --uid 1000 triage \
    && mkdir -p /app/data \
    && chown -R triage:triage /app
USER triage

EXPOSE 8501

HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/health').read()"

CMD ["uvicorn", "service.main:app", "--host", "0.0.0.0", "--port", "8501"]
