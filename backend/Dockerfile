FROM python:3.13-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

RUN groupadd --gid 10001 pbdmps \
    && useradd --uid 10001 --gid pbdmps --no-create-home --shell /usr/sbin/nologin pbdmps \
    && install -d -m 0700 -o pbdmps -g pbdmps /var/lib/pbdmps/work \
    && install -d -m 0700 -o pbdmps -g pbdmps /var/lib/pbdmps/files \
    && install -d -m 0755 -o pbdmps -g pbdmps /srv/published

COPY app/ ./app/
COPY migrations/ ./migrations/
USER 10001:10001
EXPOSE 3000
CMD ["python", "-m", "app.main"]

FROM runtime AS translation-worker

USER root
COPY requirements-translation-worker.txt .
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements-translation-worker.txt \
    && python -c "import ctranslate2, onnxruntime, sentencepiece"
USER 10001:10001
CMD ["python", "-m", "app.worker"]
