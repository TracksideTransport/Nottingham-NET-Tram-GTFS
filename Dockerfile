# Serves the published static GTFS zip and a live GTFS-Realtime alerts feed.
# The zip is copied in at build time (see docker/gtfs.zip). It is the GitHub
# release asset, not a TNDS rebuild, so CI does not need the Traveline FTP.
FROM python:3.13-slim

WORKDIR /app
COPY requirements-alerts.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /data \
    && chown app:app /data

COPY net_gtfs /app/net_gtfs
COPY data/config /app/data/config
COPY data/sources/naptan-net-stops.csv /app/data/sources/naptan-net-stops.csv
COPY docker/gtfs.zip /data/gtfs.zip

RUN chown -R app:app /app /data/gtfs.zip

USER app
EXPOSE 8080
ENTRYPOINT ["python", "-m", "net_gtfs.service_alerts"]
CMD ["--serve", "--bind", "0.0.0.0:8080", "--gtfs-zip", "/data/gtfs.zip", "--interval-seconds", "90"]
