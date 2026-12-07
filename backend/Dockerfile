FROM python:3.12-slim

WORKDIR /app

# Install minimal system dependencies for psycopg2 and document processing
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY . .

# Create scratch uploads directory and non-root user
RUN mkdir -p uploads \
    && useradd -m -u 1000 ekia \
    && chown -R ekia:ekia /app

USER ekia

ENV PYTHONUNBUFFERED=1
ENV PORT=8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import os, httpx; httpx.get(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=5.0).raise_for_status()"

EXPOSE 8000

# Run Alembic migrations automatically before starting Uvicorn (1 worker fits 512 MB Free Tier)
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
