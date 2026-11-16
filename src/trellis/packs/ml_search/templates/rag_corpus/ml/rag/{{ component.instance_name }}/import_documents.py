"""Import documents from Cloud Storage into the RAG corpus.

    python import_documents.py                         imports gs://<source bucket>/documents/*
    python import_documents.py --uri gs://bucket/dir/*

Run it again whenever the documents change. Parsing and chunking are left at the service defaults.
"""

import argparse

import agentplatform
from agentplatform import types
from google.genai import types as genai_types

import settings


def import_config(uris: list[str]) -> types.ImportRagFilesConfig:
    # trellis: manual — add rag_file_transformation_config (chunk size and overlap) and a parser here once
    # the client's documents and the retrieval quality they need are known.
    return types.ImportRagFilesConfig(gcs_source=genai_types.GcsSource(uris=uris))


def main() -> None:
    parser = argparse.ArgumentParser(description="Import documents from Cloud Storage into the RAG corpus.")
    parser.add_argument("--uri", action="append", help="Cloud Storage path to import; may be repeated")
    args = parser.parse_args()

    if settings.unset():
        raise SystemExit(f"Set {', '.join(settings.unset())} in settings.py, then run this again.")
    uris = args.uri or [f"gs://{settings.SOURCE_BUCKET}/documents/*"]
    client = agentplatform.Client(project=settings.PROJECT_ID, location=settings.REGION)
    response = client.rag.import_files(name=settings.CORPUS, import_config=import_config(uris))
    print(response)


if __name__ == "__main__":
    main()
