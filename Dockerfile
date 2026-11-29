FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY database ./database

RUN pip install --no-cache-dir . \
    && groupadd --system --gid 10001 doc01 \
    && useradd --system --uid 10001 --gid doc01 --home-dir /app --no-create-home doc01 \
    && mkdir -p /var/lib/doc01/evidence \
    && chown -R doc01:doc01 /app /var/lib/doc01/evidence

USER doc01

EXPOSE 8000

CMD ["sh", "-c", "python -m autotrade.migrate && exec uvicorn autotrade.main:app --host ${API_HOST:-0.0.0.0} --port ${API_PORT:-8000}"]
