FROM python:3.12-slim-bookworm

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc git tesseract-ocr libtesseract-dev && \
    rm -rf /var/lib/apt/lists/*

# Copy local common library (avoids dependency on GitHub repo for schema changes)
COPY common/ /app/common/

COPY services/finance/ /app/services/finance/

# Install dependencies — use local common instead of GitHub version
RUN pip install --no-cache-dir -r /app/services/finance/requirements.txt && \
    pip install -e /app/common

ENV PYTHONPATH=/app

EXPOSE 8002

CMD ["uvicorn", "services.finance.app.main:app", "--host", "0.0.0.0", "--port", "8002"]
