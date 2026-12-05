# NOTE: written but not built in the authoring environment (no container runtime there). Test it before relying on it.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GYMOS_ENV=production GYMOS_DB_PATH=/data/gymos.db
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gymos ./gymos
COPY scripts ./scripts
COPY wsgi.py .
RUN useradd --system --uid 10001 gymos && mkdir /data && chown gymos /data
USER gymos
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"
# One worker process, several threads: SQLite is single-writer and the job runner is single-flight per process.
CMD ["sh", "-c", "python -m gymos.cli migrate && exec gunicorn wsgi:app --bind 0.0.0.0:8080 --workers 1 --threads 8 --timeout 60 --access-logfile -"]
