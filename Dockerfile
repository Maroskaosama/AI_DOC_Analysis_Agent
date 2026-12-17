# One image for both the app and the MCP tool server; compose picks the command.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

# Tesseract: OCR fallback for scanned PDF pages
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 aidoc
COPY requirements.txt .
# Optional PyPI mirror for slow networks: docker compose build --build-arg PIP_INDEX_URL=<mirror>/simple
ARG PIP_INDEX_URL
RUN pip install -r requirements.txt

COPY --chown=aidoc:aidoc . .
RUN mkdir -p /srv/data && chown aidoc:aidoc /srv/data
USER aidoc

EXPOSE 8501 8000
CMD ["streamlit", "run", "app/main.py", "--server.address=0.0.0.0", "--server.port=8501"]
