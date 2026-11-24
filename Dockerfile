# Airflow image with the NairaWatch Python dependencies baked in.
# The DAG and pipeline code are NOT copied in - docker-compose mounts ./dags, so
# edits show up without rebuilding.
FROM apache/airflow:2.10.5-python3.12

COPY requirements.txt /requirements.txt

# The official Airflow constraint file keeps pandas / SQLAlchemy / psycopg2 on
# versions that are known to work with this Airflow release.
RUN pip install --no-cache-dir -r /requirements.txt \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt"

ENV PYTHONPATH=/opt/airflow/dags
