# AP Exception Desk API: slim base, no secrets in the image (keys only via runtime environment).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/api
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev \
 && useradd --create-home --uid 10001 app \
 && mkdir -p /data/db /data/outbox \
 && chown -R app:app /data
ENV PATH=/app/api/.venv/bin:$PATH \
    APDESK_MODE=offline \
    APDESK_FIXTURES_DIR=/app/fixtures \
    APDESK_CONFIG_DIR=/app/config \
    APDESK_DATA_DIR=/data/db \
    APDESK_OUTBOX_DIR=/data/outbox
USER app
EXPOSE 8001
CMD ["uvicorn", "apdesk.api:app", "--host", "0.0.0.0", "--port", "8001"]
