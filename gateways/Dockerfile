FROM python:3.11-slim-bookworm
WORKDIR /srv
RUN pip install --no-cache-dir Flask==3.1.2 gunicorn==23.0.0 cryptography==46.0.3 requests==2.32.5 itsdangerous==2.2.0
COPY languages/ languages/
COPY shared/ shared/
COPY gateways/ gateways/
USER 65534:65534
CMD ["gunicorn","-w","1","--threads","4","-b","127.0.0.1:5010","--timeout","150","gateways.app:app"]
