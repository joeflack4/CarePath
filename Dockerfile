# Every CarePath image, one target each:
#   db-api, chat-api   separate services for AWS EKS
#   apps               the Node apps, a separate service for AWS EKS
#   combined           everything in one service for GCP Cloud Run
# "combined" stays last because Cloud Run builds the final target.
# Avoid BuildKit-only syntax (RUN --mount): Cloud Build may use the older builder.

FROM node:24-slim AS frontend
WORKDIR /frontend
COPY frontend_chat/package.json frontend_chat/package-lock.json ./
RUN npm ci
COPY frontend_chat/ ./
# The combined service serves the page and the APIs from one address
ENV VITE_CHAT_API_URL=/api VITE_DB_API_URL=/api
RUN npm run build

FROM node:24-slim AS apps-build
WORKDIR /apps
COPY apps/package.json apps/package-lock.json ./
COPY apps/growth-chart/package.json ./growth-chart/
COPY apps/lab-feed/package.json ./lab-feed/
RUN npm ci
COPY apps/ ./
RUN npm run build
# The server needs only express, which is in the shared node_modules
RUN npm prune --omit=dev && rm -rf */src */node_modules

FROM node:24-slim AS apps
WORKDIR /app
COPY --from=apps-build /apps ./apps
ENV NODE_ENV=production APPS_HOST=0.0.0.0 APPS_PORT=8122
USER node
EXPOSE 8122
CMD ["node", "--max-old-space-size=64", "--max-semi-space-size=2", "--disable-warning=ExperimentalWarning", "apps/server.mjs"]

FROM python:3.11-slim AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --uid 10001 --no-create-home --home-dir /app carepath
COPY carepath_common ./carepath_common

FROM base AS db-api
COPY service_db_api/requirements.txt ./service_db_api/requirements.txt
RUN pip install --no-cache-dir -r service_db_api/requirements.txt
COPY data/synthetic ./data/synthetic
COPY features ./features
COPY service_db_api ./service_db_api
USER carepath
EXPOSE 8001
CMD ["uvicorn", "service_db_api.main:app", "--host", "0.0.0.0", "--port", "8001"]

FROM base AS chat-api
# LOCAL_LLM=true adds the libraries for running models in the container (several GB).
# DOWNLOAD_MODEL=true also downloads the default local model during the build.
ARG LOCAL_LLM=false
ARG DOWNLOAD_MODEL=false
COPY service_chat/requirements.txt service_chat/requirements-local-llm.txt ./service_chat/
RUN if [ "$LOCAL_LLM" = "true" ]; then \
        apt-get update && apt-get install -y gcc g++ && rm -rf /var/lib/apt/lists/* && \
        pip install --no-cache-dir -r service_chat/requirements-local-llm.txt; \
    else \
        pip install --no-cache-dir -r service_chat/requirements.txt; \
    fi
COPY service_chat ./service_chat
ENV MODEL_CACHE_DIR=/app/models HF_HOME=/app/models/.hf
RUN mkdir -p /app/models && \
    if [ "$DOWNLOAD_MODEL" = "true" ]; then \
        python -c "from service_chat.services.model_manager import download_model_if_needed; download_model_if_needed()"; \
    fi && \
    chown -R carepath /app/models
USER carepath
EXPOSE 8002
CMD ["uvicorn", "service_chat.main:app", "--host", "0.0.0.0", "--port", "8002"]

FROM base AS combined
COPY service_db_api/requirements.txt ./service_db_api/requirements.txt
COPY service_chat/requirements.txt ./service_chat/requirements.txt
RUN pip install --no-cache-dir -r service_db_api/requirements.txt -r service_chat/requirements.txt
COPY data/synthetic ./data/synthetic
COPY features ./features
COPY service_db_api ./service_db_api
COPY service_chat ./service_chat
COPY service_combined ./service_combined
COPY --from=frontend /frontend/dist ./frontend_chat/dist
COPY --from=apps-build /usr/local/bin/node /usr/local/bin/node
COPY --from=apps-build /apps ./apps
ENV DATA_STORE=memory PORT=8080
USER carepath
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn service_combined.main:app --host 0.0.0.0 --port ${PORT} --no-server-header"]
