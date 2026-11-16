"""Submit one batch prediction job and wait for it.

    python submit_batch_prediction.py --model MODEL --source bq://project.dataset.table
    python submit_batch_prediction.py --model MODEL --source gs://bucket/instances.jsonl

MODEL is a model in the Model Registry: its id or its full resource name. Results go where settings.py says:
the results dataset in BigQuery, or the batch bucket.
"""

import argparse
from datetime import UTC, datetime

from google.cloud import aiplatform

import settings


def job_arguments(model: str, source: str, machine_type: str | None = None) -> dict:
    """Arguments of the batch prediction job for one run."""
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    arguments = {
        "job_display_name": f"{settings.INSTANCE}-{stamp}",
        "model_name": model,
        "machine_type": machine_type,
        "service_account": settings.SERVICE_ACCOUNT,
        "encryption_spec_key_name": settings.KMS_KEY,
    }
    if source.startswith("bq://"):
        arguments |= {"bigquery_source": source, "instances_format": "bigquery"}
    elif source.startswith("gs://"):
        # trellis: manual — set instances_format if the input files are not JSON Lines.
        arguments |= {"gcs_source": source, "instances_format": "jsonl"}
    else:
        raise SystemExit("--source must start with bq:// or gs://")
    if settings.RESULTS_DATASET:
        arguments |= {
            "bigquery_destination_prefix": f"bq://{settings.PROJECT_ID}.{settings.RESULTS_DATASET}",
            "predictions_format": "bigquery",
        }
    else:
        arguments |= {
            "gcs_destination_prefix": f"gs://{settings.BUCKET}/predictions",
            "predictions_format": "jsonl",
        }
    return arguments


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit one batch prediction job and wait for it.")
    parser.add_argument("--model", required=True, help="model id or resource name in the Model Registry")
    parser.add_argument("--source", required=True, help="input: bq://project.dataset.table or gs://bucket/path")
    parser.add_argument("--machine-type", help="required for custom-trained models, for example n1-standard-4")
    args = parser.parse_args()

    if settings.unset():
        raise SystemExit(f"Set {', '.join(settings.unset())} in settings.py, then run this again.")
    aiplatform.init(project=settings.PROJECT_ID, location=settings.REGION)
    job = aiplatform.BatchPredictionJob.create(**job_arguments(args.model, args.source, args.machine_type))
    print(f"{job.resource_name}: {job.state.name}")


if __name__ == "__main__":
    main()
