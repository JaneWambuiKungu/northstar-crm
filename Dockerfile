FROM python:3.12-slim

# libpq for psycopg2-binary against Azure Postgres Flexible Server
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV FLASK_ENV=production
EXPOSE 8000

# Azure App Service's built-in health check hits "/", which requires login —
# that's fine, a 302 to /auth/login is a healthy response.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "4", "--timeout", "60", "wsgi:app"]
