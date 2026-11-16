"""Compile the pipeline to a pipeline spec and submit it as a pipeline run.

    python submit.py --compile-only    writes pipeline.yaml; needs no credentials
    python submit.py                   compiles, then submits a run as the pipeline service account
"""

import argparse

from google.cloud import aiplatform
from kfp import compiler

import settings
from pipeline import pipeline


def job_arguments(template_path: str) -> dict:
    """Arguments of the pipeline run."""
    return {
        "display_name": settings.INSTANCE,
        "template_path": template_path,
        "pipeline_root": settings.PIPELINE_ROOT,
        # The steps run a mutable image tag, so a cached result may come from older code.
        "enable_caching": False,
        "encryption_spec_key_name": settings.KMS_KEY,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile the training pipeline and submit a run.")
    parser.add_argument("--compile-only", action="store_true", help="write the pipeline spec and stop")
    parser.add_argument("--output", default="pipeline.yaml", help="where to write the pipeline spec")
    args = parser.parse_args()

    compiler.Compiler().compile(pipeline_func=pipeline, package_path=args.output)
    print(f"Wrote {args.output}")
    if args.compile_only:
        return

    if settings.unset():
        raise SystemExit(f"Set {', '.join(settings.unset())} in settings.py, then run this again.")
    aiplatform.init(project=settings.PROJECT_ID, location=settings.REGION)
    job = aiplatform.PipelineJob(**job_arguments(args.output))
    job.submit(service_account=settings.SERVICE_ACCOUNT)


if __name__ == "__main__":
    main()
