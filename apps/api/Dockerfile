FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Install the workspace packages first (better layer caching than copying everything up front).
COPY packages/appdb packages/appdb
COPY packages/connectors packages/connectors
COPY packages/modelrouter packages/modelrouter
COPY packages/agents packages/agents
COPY packages/orchestrator packages/orchestrator
RUN pip install -e packages/appdb -e "packages/connectors[bigquery,postgres]" -e packages/modelrouter -e packages/agents -e packages/orchestrator

COPY apps/api apps/api
WORKDIR /srv/apps/api
RUN pip install -e .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
