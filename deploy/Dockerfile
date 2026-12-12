FROM node:22-bookworm-slim AS packages
WORKDIR /build/frontend
COPY frontend/package*.json ./
ARG NPM_REGISTRY=https://registry.npmjs.org/
RUN npm ci --no-audit --no-fund --maxsockets=5 --registry="$NPM_REGISTRY" --replace-registry-host=always

FROM python:3.12-slim-bookworm AS runtime
WORKDIR /app/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN pip install --no-cache-dir "uvicorn[standard]>=0.30" "httpx>=0.27" "starlette>=0.37"

FROM runtime AS dependencies
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends fonts-wqy-zenhei tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check

FROM packages AS assets
COPY frontend/ ./
ARG ENTITY_INFORMATION_ENABLED=false
RUN ENTITY_INFORMATION_ENABLED="$ENTITY_INFORMATION_ENABLED" npm run build

FROM runtime AS frontend
COPY backend/config.py backend/frontend_server.py ./
COPY backend/services/runtime_settings/boundary.py backend/services/runtime_settings/catalog.py backend/services/runtime_settings/document_service_settings.py backend/services/runtime_settings/document_service_target.py backend/services/runtime_settings/env_file.py services/runtime_settings/
COPY --from=assets /build/frontend/dist /app/frontend/dist
USER 10001:10001
CMD ["python", "frontend_server.py"]

FROM dependencies AS backend
ENV PLATFORM_DEPLOYMENT_MODE=container
RUN install -d -o 10001 -g 10001 -m 0700 /app/uploads /app/outputs /app/logs /app/data /app/settings
COPY backend/ ./
COPY resources/material-templates/*.zip /app/resources/material-templates/
COPY --from=assets /build/frontend/dist/settings-build.json /app/frontend/dist/
USER 10001:10001
CMD ["python", "main.py"]
