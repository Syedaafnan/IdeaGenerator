# M10 scoring model service (the thin API in front of the model container).
# Build from the repository root:
#   docker build -f services/scorer/Dockerfile -t idea-scorer:$(git rev-parse --short HEAD) .

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY services/scorer/requirements-runtime.txt ./requirements-runtime.txt
RUN pip install --prefix=/install -r requirements-runtime.txt
# Shared contracts.
COPY libs/schemas /build/schemas
RUN pip install --prefix=/install --no-deps /build/schemas

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RUBRIC_DIR=/app/rubrics
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /install /usr/local
WORKDIR /app
COPY services/scorer/scorer_service /app/scorer_service
# The prompt format is shared with training so the two can never drift apart.
COPY jobs/finetune/finetune_jobs /app/finetune_jobs
COPY rubrics /app/rubrics
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "scorer_service.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
