FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# psycopg[binary] ships its own libpq, so no system build deps are needed.
COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
# The Anthropic extra ships in the image so LLM_TARGET=anthropic is a matter of
# setting a key, not of rebuilding. It is an optional dependency of the package,
# imported only by app/llm/adapters/anthropic_adapter.py.
RUN pip install --no-cache-dir ".[anthropic]"

COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
