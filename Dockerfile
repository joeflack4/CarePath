# Every CarePath image, one target each:
#   db-api, chat-api   separate services for AWS EKS
#   agents             the agent service with Temporal (service_agents/): its API, and its worker with another command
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
COPY config.yaml agent-metrics.yaml ./
COPY evals/results ./evals/results
# The user guide, which the help assistant is given, and its pictures. Its videos stay on GitHub (docs/help-assistant.md)
COPY docs/user-guide ./docs/user-guide
COPY docs/media/user-guide/*.png ./docs/media/user-guide/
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
COPY config.yaml ./
COPY service_chat ./service_chat
# MCP_TOOLS=true adds the library for the chat's tools (docs/design-tools.md)
ARG MCP_TOOLS=false
RUN if [ "$MCP_TOOLS" = "true" ]; then pip install --no-cache-dir -r service_chat/requirements-mcp.txt; fi
# VECTOR_SEARCH=true adds the libraries and the embedding model for search by meaning (docs/design-search.md)
ARG VECTOR_SEARCH=false
ENV MODEL_CACHE_DIR=/app/models HF_HOME=/app/models/.hf
RUN mkdir -p /app/models && \
    if [ "$DOWNLOAD_MODEL" = "true" ]; then \
        python -c "from service_chat.services.model_manager import download_model_if_needed; download_model_if_needed()"; \
    fi && \
    if [ "$VECTOR_SEARCH" = "true" ]; then \
        pip install --no-cache-dir -r service_chat/requirements-vector.txt && \
        python -c "from service_chat.vector.embedder import LocalEmbedder; LocalEmbedder('/app/models').download()"; \
    fi && \
    chown -R carepath /app/models
USER carepath
EXPOSE 8002
CMD ["uvicorn", "service_chat.main:app", "--host", "0.0.0.0", "--port", "8002"]

FROM base AS agents
# service_db_api too: features/, which has the words of the rules and the model, imports it
COPY service_db_api/requirements.txt ./service_db_api/requirements.txt
COPY service_agents/requirements.txt ./service_agents/requirements.txt
RUN pip install --no-cache-dir -r service_agents/requirements.txt
COPY features ./features
COPY config.yaml agent-metrics.yaml ./
COPY agents/agents.json ./agents/agents.json
COPY service_db_api ./service_db_api
COPY service_agents ./service_agents
USER carepath
EXPOSE 8003 8004
# The worker is this image with the command `python -m service_agents.worker`
CMD ["uvicorn", "service_agents.api:app", "--host", "0.0.0.0", "--port", "8003", "--no-server-header"]

FROM base AS combined
COPY service_db_api/requirements.txt ./service_db_api/requirements.txt
COPY service_chat/requirements.txt ./service_chat/requirements.txt
RUN pip install --no-cache-dir -r service_db_api/requirements.txt -r service_chat/requirements.txt
COPY data/synthetic ./data/synthetic
COPY features ./features
COPY config.yaml agent-metrics.yaml ./
COPY evals/results ./evals/results
COPY service_db_api ./service_db_api
COPY service_chat ./service_chat
COPY service_combined ./service_combined
# The user guide, which the help assistant is given, and its pictures. Its videos stay on GitHub (docs/help-assistant.md)
COPY docs/user-guide ./docs/user-guide
COPY docs/media/user-guide/*.png ./docs/media/user-guide/
# VECTOR_SEARCH=true adds the libraries and the embedding model for search by meaning (docs/design-search.md)
ARG VECTOR_SEARCH=false
RUN if [ "$VECTOR_SEARCH" = "true" ]; then \
        pip install --no-cache-dir -r service_chat/requirements-vector.txt && \
        MODEL_CACHE_DIR=/app/models python -c "from service_chat.vector.embedder import LocalEmbedder; LocalEmbedder('/app/models').download()"; \
    fi
ENV MODEL_CACHE_DIR=/app/models
# MCP_TOOLS=true adds the library for the chat's tools (docs/design-tools.md)
ARG MCP_TOOLS=false
RUN if [ "$MCP_TOOLS" = "true" ]; then pip install --no-cache-dir -r service_chat/requirements-mcp.txt; fi
COPY --from=frontend /frontend/dist ./frontend_chat/dist
ENV DATA_STORE=memory PORT=8080
USER carepath
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn service_combined.main:app --host 0.0.0.0 --port ${PORT} --no-server-header"]
