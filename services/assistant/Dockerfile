# Built from the repository root because it bundles the shared agent package:
#   docker build -f services/assistant/Dockerfile -t budget/assistant .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORKERS=1
WORKDIR /srv

COPY services/common /srv/common
RUN pip install --no-cache-dir "/srv/common[kafka,postgres]"
COPY services/assistant/requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt

COPY agent/budget_agent /srv/budget_agent
COPY services/assistant/app /srv/app

RUN useradd --system --uid 10001 app
USER 10001
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS} --proxy-headers"]
