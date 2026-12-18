# Single-Service Multi-Stage Dockerfile (Backend + Frontend at ONE URL)
# Compatible with Hugging Face Spaces (Docker, port 7860) and Render Free ($PORT).

FROM node:22-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    SERVE_SPA=true \
    LIVE_TRADING_ENABLED=false \
    DEFAULT_TRADING_MODE=PAPER \
    INITIAL_CAPITAL_INR=15000 \
    DATABASE_URL=sqlite:///./data/ai_algo_trading.db

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
RUN mkdir -p /app/data /app/reports

EXPOSE 7860

CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
