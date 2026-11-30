# M6 Knowledge Base. Build from the repository root:
#   docker build -f services/kb/Dockerfile -t idea-kb:$(git rev-parse --short HEAD) .

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY services/kb/requirements-runtime.txt ./requirements-runtime.txt
RUN pip install --prefix=/install -r requirements-runtime.txt
# Shared contracts (Card and Evidence models).
COPY libs/schemas /build/schemas
RUN pip install --prefix=/install --no-deps /build/schemas
# Bake the embedding and rerank models into the image so the container needs no internet.
ENV PYTHONPATH=/install/lib/python3.12/site-packages FASTEMBED_CACHE_PATH=/models
RUN python -c "from fastembed import TextEmbedding; from fastembed.rerank.cross_encoder import TextCrossEncoder; TextEmbedding('BAAI/bge-small-en-v1.5'); TextCrossEncoder('Xenova/ms-marco-MiniLM-L-6-v2')"

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/models
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /install /usr/local
COPY --from=build --chown=10001:10001 /models /models
WORKDIR /app
COPY services/kb/kb_service /app/kb_service
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "kb_service.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
