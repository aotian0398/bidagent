# Build context: repository root (bid-agent)
# docker build -f platform/Dockerfile -t bidagent-platform .

FROM node:22-alpine AS web
WORKDIR /web
COPY platform/web/package.json platform/web/pnpm-lock.yaml platform/web/pnpm-workspace.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY platform/web/ ./
RUN pnpm build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BIDAGENT_DATA_DIR=/data
WORKDIR /app

COPY platform/backend/requirements.txt /app/platform/backend/requirements.txt
RUN pip install -r /app/platform/backend/requirements.txt

COPY bidagent /app/bidagent
COPY rules /app/rules
COPY platform/backend /app/platform/backend
COPY --from=web /web/dist /app/platform/web/dist

RUN mkdir -p /data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "/app/platform/backend"]
