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

# Nothing here needs root once the dependencies are installed: the process binds
# a port above 1024, reads its code, and writes nothing to the image. Cloud Run
# sandboxes the container either way, so this is defence in depth rather than
# the only thing standing between a bug and the host.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001

# Cloud Run and most container platforms inject the port to listen on. A
# hardcoded 8000 means the platform routes to a port nothing is bound to, and
# the only symptom is a container failing its health check for no stated
# reason. Defaulted so a plain `docker run` still works.
ENV PORT=8000
EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
