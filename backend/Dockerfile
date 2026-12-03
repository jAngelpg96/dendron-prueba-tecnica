# API de fincas (FastAPI). Se construye desde docker-compose.yml.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# app/ incluye la rejilla oficial del IGN (app/proj_data), necesaria para ED50.
COPY app ./app

# Sin privilegios de root.
RUN useradd --create-home --uid 1000 api
USER api

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
