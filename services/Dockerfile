# One Dockerfile for every Python service. Build from the services/ directory:
#   docker build -f services/Dockerfile --build-arg SERVICE=auth -t budget/auth services
FROM python:3.12-slim

ARG SERVICE
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORKERS=1

WORKDIR /srv
COPY common /srv/common
RUN pip install --no-cache-dir "/srv/common[kafka,postgres]"

COPY ${SERVICE}/requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt

COPY ${SERVICE}/app /srv/app

RUN useradd --system --uid 10001 app
USER 10001

EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS} --proxy-headers"]
