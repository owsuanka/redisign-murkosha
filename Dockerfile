FROM python:3.12-slim AS backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

WORKDIR /srv/murkosha

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --no-create-home --user-group murkosha \
    && install -d -o murkosha -g murkosha instance

COPY app/ app/
COPY templates/ templates/
COPY static/ static/
COPY schema.sql docker-entrypoint.sh ./

USER murkosha
EXPOSE 8000

ENTRYPOINT ["/bin/sh", "/srv/murkosha/docker-entrypoint.sh"]
CMD ["waitress-serve", "--listen=0.0.0.0:8000", "app:app"]

FROM nginx:1.28-alpine AS proxy
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY static/ /srv/murkosha/static/
