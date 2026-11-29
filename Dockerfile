# Stage 1: Build React frontend
FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI backend + static frontend
FROM python:3.13-slim
WORKDIR /app

# OpenMP runtime required by LightGBM / XGBoost on Linux
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    fastapi>=0.115.0 \
    uvicorn>=0.32.0 \
    python-dotenv>=1.0.0 \
    psycopg[binary]>=3.2.0 \
    pandas>=2.2.0 \
    numpy>=2.0.0 \
    scipy>=1.13.0 \
    scikit-learn>=1.5.0 \
    xgboost>=2.1.0 \
    lightgbm>=4.5.0

COPY src/ ./src/
COPY sql/ ./sql/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

ENV PYTHONPATH=/app/src
EXPOSE 8000

CMD ["uvicorn", "stock_intel.api:app", "--host", "0.0.0.0", "--port", "8000"]
