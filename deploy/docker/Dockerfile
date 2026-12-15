# ShelfGuard web app: React front end + FastAPI service + the pipeline blocks, one image.
# Build from the repository root:
#   az acr build --registry <acr> --image shelfguard:<tag> --file deploy/docker/Dockerfile .

# 1. Front end -> frontend/dist
FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. Python packages (no dev tools)
FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --all-extras --no-install-project

# 3. Source, front end, and the made-up dataset (deterministic: same seed, same files)
COPY . .
COPY --from=ui /ui/dist ./frontend/dist
ARG DATA_SEED=42
RUN python data/generate.py --seed "${DATA_SEED}" --out data/out

RUN useradd --uid 10001 --create-home app \
    && mkdir -p /app/runs /app/outbox \
    && chown -R app:app /app/runs /app/outbox /app/data \
    && chmod +x deploy/docker/entrypoint.sh
USER app

# Which commit this image was built from (set by deploy.sh through Terraform)
ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.revision="${GIT_COMMIT}" \
      org.opencontainers.image.title="shelfguard"
ENV DEPLOYED_COMMIT="${GIT_COMMIT}"

EXPOSE 8000
ENTRYPOINT ["/app/deploy/docker/entrypoint.sh"]
