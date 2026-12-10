# syntax=docker/dockerfile:1
# One image for the whole site: FastAPI serves /api, /uploads and the built React app.

# 1) Build the React app
FROM node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Same origin: the browser calls /api on the address it loaded the site from.
ENV VITE_API_URL=/
RUN npm run build

# 2) Python runtime
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/app ./app
COPY backend/uploads/seed ./uploads/seed
COPY --from=frontend /src/dist ./frontend
RUN useradd --system --uid 10001 --home-dir /app app \
    && mkdir -p /app/data /app/uploads \
    && chown -R app:app /app/data /app/uploads
USER app

# The database and uploaded files live in /app/data and /app/uploads: mount volumes there.
ENV ENVIRONMENT=production \
    DATABASE_URL=sqlite:////app/data/onlinekurs.db \
    UPLOAD_DIR=/app/uploads \
    FRONTEND_DIST=/app/frontend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
