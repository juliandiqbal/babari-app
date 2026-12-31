# 1. Build the React frontend
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2. Run the FastAPI backend, which also serves the built frontend
FROM python:3.12-slim
ENV APP_ENV=production PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home babari && chown babari /app/backend
COPY backend/ ./
COPY --from=frontend /app/frontend/dist /app/frontend/dist
USER babari
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]
