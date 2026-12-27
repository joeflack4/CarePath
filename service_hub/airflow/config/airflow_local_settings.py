"""
Every part of Airflow reads this when it starts, however it was started. It makes the Kafka connections of the three
watchers from HUB_KAFKA, each with a consumer group of its own.
"""
import json
import os

for _kind in ("hl7", "eligibility", "claim"):
    os.environ.setdefault(f"AIRFLOW_CONN_HUB_WATCH_{_kind.upper()}", json.dumps({"conn_type": "kafka", "extra": {
        "bootstrap.servers": os.environ.get("HUB_KAFKA", "localhost:9092"),
        "group.id": f"airflow-watch-{_kind}",
        "auto.offset.reset": "earliest",  # What arrived while nobody watched counts too
        "enable.auto.commit": False,
        "allow.auto.create.topics": True,
    }}))
