"""Run one evaluation and append its measures to the results table in BigQuery.

    python evaluate.py --subject NAME

NAME says what was evaluated, for example a model version. The table holds one row per measure and run, so
runs can be compared over time. The evaluation itself is a placeholder: see compute_metrics.
"""

import argparse
import uuid
from datetime import UTC, datetime

from google.cloud import bigquery

import settings

SCHEMA = [
    bigquery.SchemaField("run_id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("evaluated_at", "TIMESTAMP", mode="REQUIRED"),
    bigquery.SchemaField("subject", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("metric", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("value", "FLOAT", mode="REQUIRED"),
]


def compute_metrics(subject: str) -> dict[str, float]:
    """Evaluate the subject and return its measures by name."""
    # trellis: manual — read the evaluation data, score the subject and return the measures the client
    # cares about (see README.md for what the engagement recorded).
    raise NotImplementedError("compute_metrics is a placeholder; see evaluate.py.")


def metric_rows(subject: str, metrics: dict[str, float]) -> list[dict]:
    run_id = uuid.uuid4().hex
    evaluated_at = datetime.now(UTC).isoformat()
    return [
        {"run_id": run_id, "evaluated_at": evaluated_at, "subject": subject, "metric": name, "value": float(value)}
        for name, value in metrics.items()
    ]


def write_rows(rows: list[dict]) -> None:
    client = bigquery.Client(project=settings.PROJECT_ID, location=settings.REGION)
    table = f"{settings.PROJECT_ID}.{settings.DATASET}.{settings.RESULTS_TABLE}"
    config = bigquery.LoadJobConfig(schema=SCHEMA, write_disposition=bigquery.WriteDisposition.WRITE_APPEND)
    client.load_table_from_json(rows, table, job_config=config).result()
    print(f"Appended {len(rows)} rows to {table}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one evaluation and store its measures in BigQuery.")
    parser.add_argument("--subject", required=True, help="what is evaluated, for example a model version")
    args = parser.parse_args()

    if settings.unset():
        raise SystemExit(f"Set {', '.join(settings.unset())} in settings.py, then run this again.")
    write_rows(metric_rows(args.subject, compute_metrics(args.subject)))


if __name__ == "__main__":
    main()
