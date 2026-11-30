# M4 Scouts and M6i Ingestion. Build from the repository root:
#   docker build -f services/scouts/Dockerfile -t idea-scouts:$(git rev-parse --short HEAD) .

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY services/scouts/requirements-runtime.txt ./requirements-runtime.txt
RUN pip install --prefix=/install -r requirements-runtime.txt
# Shared contracts (Card model).
COPY libs/schemas /build/schemas
RUN pip install --prefix=/install --no-deps /build/schemas

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SCOUTS_CONFIG_PATH=/app/config/scouts-config.yaml \
    SNAPSHOT_PATH=/data/cards.jsonl
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /data && chown 10001:10001 /data
COPY --from=build /install /usr/local
WORKDIR /app
COPY services/scouts/scouts /app/scouts
COPY services/scouts/config /app/config
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
# The API serves on demand runs. The CronJob overrides this with: python -m scouts.cli run
CMD ["uvicorn", "scouts.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
