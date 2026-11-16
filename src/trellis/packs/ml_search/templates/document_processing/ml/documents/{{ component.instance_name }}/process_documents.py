"""Send the documents in the input bucket to the processor and write the results to the output bucket.

    python process_documents.py                    processes everything in the input bucket
    python process_documents.py --prefix 2026/11/  processes one folder of it

Each run writes below its own folder in the output bucket. What happens to the results afterwards (loading
them somewhere, review of low-confidence fields) is not part of this skeleton.
"""

import argparse
from datetime import UTC, datetime

from google.api_core.client_options import ClientOptions
from google.cloud import documentai

import settings


def batch_request(processor: str, prefix: str, run: str) -> documentai.BatchProcessRequest:
    return documentai.BatchProcessRequest(
        name=processor,
        input_documents=documentai.BatchDocumentsInputConfig(
            gcs_prefix=documentai.GcsPrefix(gcs_uri_prefix=f"gs://{settings.INPUT_BUCKET}/{prefix}")
        ),
        document_output_config=documentai.DocumentOutputConfig(
            gcs_output_config=documentai.DocumentOutputConfig.GcsOutputConfig(
                gcs_uri=f"gs://{settings.OUTPUT_BUCKET}/{run}/"
            )
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Process the documents in the input bucket.")
    parser.add_argument("--prefix", default="", help="only documents below this folder of the input bucket")
    parser.add_argument("--timeout", type=int, default=3600, help="seconds to wait for the batch to finish")
    args = parser.parse_args()

    if settings.unset():
        raise SystemExit(f"Set {', '.join(settings.unset())} in settings.py, then run this again.")
    client = documentai.DocumentProcessorServiceClient(
        client_options=ClientOptions(api_endpoint=f"{settings.LOCATION}-documentai.googleapis.com")
    )
    # Uses the processor's default version.
    processor = client.processor_path(settings.PROJECT_ID, settings.LOCATION, settings.PROCESSOR_ID)
    run = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    operation = client.batch_process_documents(request=batch_request(processor, args.prefix, run))
    print(f"Waiting for {operation.operation.name}")
    operation.result(timeout=args.timeout)

    metadata = documentai.BatchProcessMetadata(operation.metadata)
    for status in metadata.individual_process_statuses:
        outcome = status.output_gcs_destination or status.status.message
        print(f"{status.input_gcs_source} -> {outcome}")
    if metadata.state != documentai.BatchProcessMetadata.State.SUCCEEDED:
        raise SystemExit(f"The batch ended as {metadata.state.name}: {metadata.state_message}")


if __name__ == "__main__":
    main()
