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

# Same start-up as Azure: apply migrations, then run gunicorn.
CMD ["bash", "startup.sh"]
