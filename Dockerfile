FROM node:24-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.10.11 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
ARG LAB_INCLUDE_SERVICES=0
COPY pyproject.toml uv.lock ./
RUN if [ "$LAB_INCLUDE_SERVICES" = "1" ]; then uv sync --locked --no-dev --extra services; else uv sync --locked --no-dev; fi
COPY agent_lab/ agent_lab/
COPY --from=frontend /app/frontend/dist frontend/dist
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "agent_lab.main:app", "--host", "0.0.0.0", "--port", "8000"]
