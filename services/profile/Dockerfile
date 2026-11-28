# Build context is the repo root:
#   docker build -f services/profile/Dockerfile -t idea-profile:<git-sha> .

FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /build
COPY services/profile/requirements.txt ./requirements.txt
COPY libs/schemas ./libs/schemas
RUN pip install -r requirements.txt ./libs/schemas

FROM python:3.12-slim AS runtime
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    PORT=8000
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY services/profile/profile_service ./profile_service
COPY services/profile/alembic ./alembic
COPY services/profile/alembic.ini ./alembic.ini
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'), timeout=2)"]
# Run migrations separately (a Job or init step): alembic upgrade head
CMD ["sh", "-c", "exec uvicorn profile_service.main:app_factory --factory --host 0.0.0.0 --port ${PORT}"]
