# Harry's Mini Drive - Backend Container (Flask + Gunicorn)
# Build context: project root (.)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install Python dependencies first (better Docker layer caching)
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend code
COPY backend/app.py ./app.py

# Run as a non-root user for basic container hardening
RUN useradd --create-home --shell /bin/bash appuser
USER appuser

EXPOSE 3000

CMD ["gunicorn", "--workers", "2", "--timeout", "60", "--bind", "0.0.0.0:3000", "--access-logfile", "-", "--error-logfile", "-", "app:app"]
