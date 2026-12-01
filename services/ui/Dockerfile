# M1 Web UI. Build from the repository root:
#   docker build -f services/ui/Dockerfile -t idea-ui:$(git rev-parse --short HEAD) .
# Run with GATEWAY_URL set, for example http://gateway:8000 (no trailing slash).

FROM node:22-alpine AS build
WORKDIR /build
COPY services/ui/package.json services/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY services/ui/index.html services/ui/vite.config.js ./
COPY services/ui/public ./public
COPY services/ui/src ./src
RUN npx vite build

FROM nginxinc/nginx-unprivileged:1.27-alpine
# Pull the patched Alpine packages (the base image can lag behind security fixes),
# then drop back to the unprivileged nginx user.
USER root
RUN apk upgrade --no-cache
USER 101
ENV GATEWAY_URL=http://gateway:8000 NGINX_ENVSUBST_FILTER=GATEWAY_URL
COPY services/ui/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /build/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["wget", "-qO-", "http://127.0.0.1:8080/health"]
