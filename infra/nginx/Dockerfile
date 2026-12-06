# syntax=docker/dockerfile:1

FROM nginxinc/nginx-unprivileged:1.27-alpine

ENV API_UPSTREAM=api:8000 \
    NGINX_ENVSUBST_FILTER=API_UPSTREAM

COPY infra/nginx/nginx.conf /etc/nginx/templates/default.conf.template
COPY frontend/ /usr/share/nginx/html/

EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/nginx-health || exit 1
