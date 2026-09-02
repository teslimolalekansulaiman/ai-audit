# --- frontend -------------------------------------------------------------
# Built here and served by the application, rather than by a second Cloud Run
# service. Two services means the first must authenticate to the second, and
# nginx has no identity to present - so where an organisation forbids allUsers
# the hop cannot be made anonymous and every /api call answers 401.
#
# Requires the build context to be the repository root, not backend/.
FROM node:22-alpine AS frontend

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- application ----------------------------------------------------------
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Paths are relative to the repository root, which is the build context: the
# frontend stage above needs frontend/ and this stage needs backend/.
# psycopg[binary] ships its own libpq, so no system build deps are needed.
COPY backend/pyproject.toml ./
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
# Both adapter extras ship in the image, so choosing a target is a matter of
# setting environment variables rather than rebuilding.
#
# `llm` is LiteLLM, which serves LLM_TARGET=openai_compatible - the target an
# in-project Ollama is reached through. Without it the deployment looks correct
# and fails at the first call: readiness reports model_configured because the
# configuration is present, and the adapter then cannot import. Every embedding
# raises "litellm is not installed", which reads as a model problem rather than
# a missing dependency.
RUN pip install --no-cache-dir ".[anthropic,llm]"

# Served by the application at /, which app/main.py mounts when it is present.
COPY --from=frontend /frontend/dist ./static

COPY backend/docker-entrypoint.sh /usr/local/bin/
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
