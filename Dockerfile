# Single-container build: React frontend + FastAPI backend (serves /api and the static app).
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PORT=7860
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app backend/app
COPY data data
COPY evaluation/results evaluation/results
COPY --from=web /web/dist frontend/dist
# runtime/ holds the writable app DB (audit log, sessions); analytics DB stays read-only.
RUN mkdir -p runtime && useradd -m app && chown -R app runtime
USER app
WORKDIR /srv/backend
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips=*"]
