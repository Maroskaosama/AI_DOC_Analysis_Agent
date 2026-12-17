# One image for both the app and the MCP tool server; compose picks the command.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

RUN useradd --create-home --uid 10001 aidoc
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=aidoc:aidoc . .
RUN mkdir -p /srv/data && chown aidoc:aidoc /srv/data
USER aidoc

EXPOSE 8501 8000
CMD ["streamlit", "run", "app/main.py", "--server.address=0.0.0.0", "--server.port=8501"]
