FROM python:3.12-slim-bookworm

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc tesseract-ocr libtesseract-dev && \
    rm -rf /var/lib/apt/lists/*

COPY services/finance/ /app/services/finance/

RUN pip install --no-cache-dir -r /app/services/finance/requirements.txt

ENV PYTHONPATH=/app

EXPOSE 8002

CMD ["uvicorn", "services.finance.app.main:app", "--host", "0.0.0.0", "--port", "8002"]
