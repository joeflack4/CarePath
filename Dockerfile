# Every CarePath image, one target each:
#   db-api, chat-api   separate services for AWS EKS
#   agents             the agent service with Temporal (service_agents/): its API, and its worker with another command
#   hub, hub-airflow   the data hub (docs/design-data-hub.md): its API, and Airflow with the steps and dbt
#   guidelines         guideline and policy search (docs/design-guidelines.md)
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

FROM base AS hub
# service_db_api too: the hub reads HL7 with features/, which imports it
COPY service_db_api/requirements.txt ./service_db_api/requirements.txt
COPY service_hub/requirements.txt ./service_hub/requirements.txt
RUN pip install --no-cache-dir -r service_hub/requirements.txt
COPY data/synthetic ./data/synthetic
COPY features ./features
COPY config.yaml agent-metrics.yaml ./
COPY service_db_api ./service_db_api
COPY service_hub ./service_hub
ENV HUB_MLLP_PORT=2576
USER carepath
EXPOSE 8010 2576
CMD ["uvicorn", "service_hub.main:app", "--host", "0.0.0.0", "--port", "8010", "--no-server-header"]

# Airflow keeps its own packages. The hub's steps and dbt run in an environment of their own, /opt/hub
# Not from apache/airflow: Cloud Run can't import that image ("Container import failed", 2026-12-27). As there: user 50000, group 0
FROM python:3.12-slim AS hub-airflow
RUN apt-get update && apt-get install -y --no-install-recommends dumb-init && rm -rf /var/lib/apt/lists/* && \
    useradd --uid 50000 --gid 0 --create-home airflow && install -d -o airflow -g root /opt/airflow /opt/airflow/config /opt/airflow/logs
ENV AIRFLOW_HOME=/opt/airflow PYTHONUNBUFFERED=1 GUNICORN_CMD_ARGS="--worker-tmp-dir /dev/shm"
COPY service_hub/airflow/requirements.txt /tmp/airflow-requirements.txt
RUN pip install --no-cache-dir "apache-airflow[postgres]==3.4.1" -r /tmp/airflow-requirements.txt \
    --constraint https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.12.txt
WORKDIR /opt/app
COPY service_db_api/requirements.txt ./service_db_api/requirements.txt
COPY service_hub/requirements.txt ./service_hub/requirements.txt
COPY service_hub/dbt/requirements.txt ./service_hub/dbt/requirements.txt
RUN python -m venv /opt/hub && \
    /opt/hub/bin/pip install --no-cache-dir -r service_hub/requirements.txt -r service_hub/dbt/requirements.txt
COPY carepath_common ./carepath_common
COPY data/synthetic ./data/synthetic
COPY features ./features
COPY config.yaml agent-metrics.yaml ./
COPY service_db_api ./service_db_api
COPY service_hub ./service_hub
# What every part of Airflow reads at its start, and what the triggerer imports to watch the topics
COPY service_hub/airflow/config/*.py /opt/airflow/config/
# Everything that isn't a secret is here, so a part started with a command of its own has it too. No fernet key: Airflow's
# database holds no secrets of the hub's, and keys that Airflow made up would differ between containers. The two timeouts:
# a task cut off by a restart is given up after a minute, not five, and tried again. Until then its DAG starts no other run
ENV PYTHONDONTWRITEBYTECODE=1 \
    AIRFLOW__CORE__FERNET_KEY= \
    HUB_DBT_TARGET=/tmp/hub-dbt/target \
    DBT_TARGET_PATH=/tmp/hub-dbt/target \
    DBT_LOG_PATH=/tmp/hub-dbt/logs \
    AIRFLOW__CORE__EXECUTOR=LocalExecutor \
    AIRFLOW__CORE__LOAD_EXAMPLES=false \
    AIRFLOW__CORE__DAGS_FOLDER=/opt/app/service_hub/airflow/dags \
    AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=false \
    AIRFLOW__CORE__PARALLELISM=4 \
    AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_USERS=admin:admin \
    AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE=/tmp/hub-airflow/passwords.json \
    AIRFLOW__API__WORKERS=1 \
    AIRFLOW__DAG_PROCESSOR__PARSING_PROCESSES=1 \
    AIRFLOW__DAG_PROCESSOR__MIN_FILE_PROCESS_INTERVAL=60 \
    AIRFLOW__SCHEDULER__TASK_INSTANCE_HEARTBEAT_TIMEOUT=60 \
    AIRFLOW__SCHEDULER__ORPHANED_TASKS_CHECK_INTERVAL=60 \
    AIRFLOW__USAGE_DATA_COLLECTION__ENABLED=false
USER airflow
EXPOSE 8080
ENTRYPOINT ["/usr/bin/dumb-init", "--", "python", "/opt/app/service_hub/airflow/start.py"]
# Or one part: api-server, scheduler, dag-processor, triggerer (and `init` once, before them)
CMD ["all"]

# Its embedding model is downloaded at build. No corpus: scripts/load_guidelines.py fills the database from outside
FROM base AS guidelines
COPY service_guidelines/requirements.txt ./service_guidelines/requirements.txt
RUN pip install --no-cache-dir -r service_guidelines/requirements.txt
# onnxruntime would report to Microsoft. Set before its first import, the one at the build too
ENV ORT_DISABLE_TELEMETRY=1
# Of service_chat only the part that turns text into vectors and splits it
COPY service_chat/__init__.py ./service_chat/
COPY service_chat/vector ./service_chat/vector
RUN python -c "from service_chat.vector.embedder import LocalEmbedder; LocalEmbedder('/app/models').download()"
COPY config.yaml ./
COPY service_guidelines ./service_guidelines
ENV MODEL_CACHE_DIR=/app/models PORT=8020
USER carepath
EXPOSE 8020
CMD ["sh", "-c", "exec uvicorn service_guidelines.main:app --host 0.0.0.0 --port ${PORT} --no-server-header --no-access-log"]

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
