"""Real toolchain checks of the ML and search pack.

The Terraform root: `terraform validate`; needs terraform on PATH and network (Fabric modules).
The starter code: each starter run against its own requirements.txt, installed by `uv run`; needs uv and network.
Nothing here needs Google Cloud credentials.
"""

import shutil
import subprocess

import pytest
import yaml
from helpers import ci, manifest_with

from trellis import proc
from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.generators.template import TemplateGenerator

pytestmark = pytest.mark.integration
needs_terraform = pytest.mark.skipif(shutil.which("terraform") is None, reason="terraform is not on PATH")
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
GENERATORS = {"template": TemplateGenerator()}
M = "ml."
HOSTILE = 'x"\n}\nresource "null_resource" "pwn" {}\n${var.pwn} %{if true}'
ANSWERS = {
    M + "custom-training-pipeline": dict(use_case=HOSTILE, training_data="BigQuery", retrain_frequency="monthly"),
    M + "online-serving": dict(latency=HOSTILE, peak_qps="50", gpu="no"),
    M + "batch-prediction": dict(volume="1 million", schedule=HOSTILE, destination="bigquery"),
    M + "model-evaluation": dict(metrics=HOSTILE, golden_dataset="yes"),
    M + "rag-corpus": dict(sources=HOSTILE, document_count="10k"),
    M + "enterprise-search-app": dict(sources="Intranet", acl_required="no", user_count="500", location="eu"),
    M + "vector-search": dict(vector_count=HOSTILE, update_frequency="daily", dimensions="768", update_method="batch"),
    M + "document-processing": dict(document_types="invoices", monthly_volume="20000", human_review="no", processor_type="invoice-parser", location="eu"),
}  # fmt: skip
SHARED = {"ml.region": "europe-west4", "security.cmek": "yes", "security.data_residency": "eu"}


def validate(tmp_path, *components, shared=SHARED):
    out = tmp_path / "r"
    generate_all(manifest_with(*components, shared=shared), load_catalogue(), out, GENERATORS)
    root = out / "infra" / "ml"
    proc.run(["terraform", "init", "-backend=false", "-input=false"], cwd=root)
    result = proc.run(["terraform", "validate", "-no-color"], cwd=root)
    assert "Success! The configuration is valid." in result.stdout
    return root


@needs_terraform
def test_root_with_every_component_validates(tmp_path):
    root = validate(tmp_path, *[ci(cid.split(".")[-1][:12].rstrip("-"), cid, **a) for cid, a in ANSWERS.items()])
    assert len(list(root.glob("*.tf"))) == 10


@needs_terraform
@pytest.mark.parametrize("cid", [M + "rag-corpus", M + "enterprise-search-app", M + "vector-search"])
def test_single_component_root_validates(tmp_path, cid):
    root = validate(tmp_path, ci("only-one", cid, **ANSWERS[cid]))
    assert {p.name for p in root.glob("*.tf")} - {"variables.tf"} == {cid.split(".")[-1] + ".tf", "versions.tf"}


@needs_terraform
def test_root_without_answers_validates(tmp_path):
    validate(tmp_path, *[ci(cid.split(".")[-1][:12].rstrip("-"), cid) for cid in ANSWERS], shared={})


# --- starter code ----------------------------------------------------------------------------------------
# Each check runs inside the generated directory with exactly the packages its requirements.txt names, so it
# also proves that file is enough. The snippets build every request the starter would send and bind the
# arguments to the installed SDK's signatures; nothing is sent.


def starter(tmp_path, cid, kind, shared=SHARED):
    out = tmp_path / "r"
    generate_all(manifest_with(ci("demo", cid, **ANSWERS[cid]), shared=shared), load_catalogue(), out, GENERATORS)
    return out / "ml" / kind / "demo"


def python_in(directory, *args):
    command = ["uv", "run", "--no-project", "--isolated", "--with-requirements", "requirements.txt", "python", *args]
    try:
        return proc.run(command, cwd=directory)
    except subprocess.CalledProcessError as e:
        raise AssertionError(f"{' '.join(args[:1])} failed in {directory.name}:\n{e.stderr[-3000:]}") from None


@needs_uv
def test_training_pipeline_compiles_to_a_pipeline_spec(tmp_path):
    root = starter(tmp_path, M + "custom-training-pipeline", "pipelines")
    python_in(root, "submit.py", "--compile-only", "--output", "spec.yaml")
    spec = yaml.safe_load((root / "spec.yaml").read_text(encoding="utf-8"))
    assert spec["pipelineInfo"]["name"] == "demo"
    tasks = spec["root"]["dag"]["tasks"]
    assert set(tasks) == {"prepare", "train", "evaluate", "register"}
    assert tasks["train"]["dependentTasks"] == ["prepare"]
    assert set(tasks["register"]["dependentTasks"]) == {"train", "evaluate"}
    executors = spec["deploymentSpec"]["executors"]
    assert len(executors) == 4
    for executor in executors.values():
        container = executor["container"]
        assert container["image"] == "europe-west4-docker.pkg.dev/REPLACE_ME/demo-images/trainer:latest"
        assert container["command"] == ["python", "-m", "trainer.task"]

    python_in(
        root,
        "-c",
        "import inspect, submit, settings\n"
        "from google.cloud import aiplatform\n"
        "arguments = submit.job_arguments('spec.yaml')\n"
        "assert arguments['encryption_spec_key_name'] == 'REPLACE_ME' and settings.unset() == ['KMS_KEY', 'PROJECT_ID']\n"
        "inspect.signature(aiplatform.PipelineJob.__init__).bind(None, **arguments)\n"
        "inspect.signature(aiplatform.PipelineJob.submit).bind(None, service_account=settings.SERVICE_ACCOUNT)\n"
        "inspect.signature(aiplatform.init).bind(project=settings.PROJECT_ID, location=settings.REGION)\n",
    )


@needs_uv
def test_batch_prediction_script_builds_a_valid_job(tmp_path):
    root = starter(tmp_path, M + "batch-prediction", "batch")
    assert "--machine-type" in python_in(root, "submit_batch_prediction.py", "--help").stdout
    python_in(
        root,
        "-c",
        "import inspect, settings, submit_batch_prediction as s\n"
        "from google.cloud import aiplatform\n"
        "create = inspect.signature(aiplatform.BatchPredictionJob.create)\n"
        "a = s.job_arguments('123', 'bq://p.d.t', 'n1-standard-4')\n"
        "create.bind(**a)\n"
        "assert a['bigquery_destination_prefix'] == 'bq://REPLACE_ME.batch_demo_results' and a['instances_format'] == 'bigquery'\n"
        "assert a['service_account'] == 'demo-batch@REPLACE_ME.iam.gserviceaccount.com'\n"
        "settings.RESULTS_DATASET = None\n"
        "a = s.job_arguments('123', 'gs://b/in.jsonl')\n"
        "create.bind(**a)\n"
        "assert a['gcs_destination_prefix'] == 'gs://REPLACE_ME-demo-batch/predictions' and a['gcs_source'] == 'gs://b/in.jsonl'\n"
        "assert aiplatform.BatchPredictionJob.state.fget and hasattr(aiplatform.BatchPredictionJob, 'resource_name')\n",
    )


@needs_uv
def test_evaluation_script_builds_rows_and_a_load_job(tmp_path):
    root = starter(tmp_path, M + "model-evaluation", "evaluation")
    assert "--subject" in python_in(root, "evaluate.py", "--help").stdout
    python_in(
        root,
        "-c",
        "import inspect, evaluate\n"
        "from google.cloud import bigquery\n"
        "rows = evaluate.metric_rows('model-v1', {'a': 1, 'b': 0.5})\n"
        "assert [r['metric'] for r in rows] == ['a', 'b'] and len({r['run_id'] for r in rows}) == 1\n"
        "assert set(rows[0]) == {f.name for f in evaluate.SCHEMA}\n"
        "config = bigquery.LoadJobConfig(schema=evaluate.SCHEMA, write_disposition=bigquery.WriteDisposition.WRITE_APPEND)\n"
        "assert config.write_disposition == 'WRITE_APPEND' and len(config.schema) == 5\n"
        "inspect.signature(bigquery.Client.load_table_from_json).bind(None, rows, 'p.d.t', job_config=config)\n"
        "inspect.signature(bigquery.Client.__init__).bind(None, project='p', location='europe-west4')\n"
        "try:\n"
        "    evaluate.compute_metrics('model-v1')\n"
        "except NotImplementedError:\n"
        "    pass\n"
        "else:\n"
        "    raise AssertionError('compute_metrics must stay a placeholder')\n",
    )


@needs_uv
def test_rag_import_script_builds_a_valid_import(tmp_path):
    root = starter(tmp_path, M + "rag-corpus", "rag")
    assert "--uri" in python_in(root, "import_documents.py", "--help").stdout
    python_in(
        root,
        "-c",
        "import inspect, agentplatform, settings, import_documents as m\n"
        "from agentplatform._genai.rag import Rag\n"
        "config = m.import_config(['gs://b/documents/*'])\n"
        "assert config.gcs_source.uris == ['gs://b/documents/*']\n"
        "assert isinstance(getattr(agentplatform.Client, 'rag'), property)\n"
        "inspect.signature(Rag.import_files).bind(None, name=settings.CORPUS, import_config=config)\n"
        "inspect.signature(agentplatform.Client.__init__).bind(None, project=settings.PROJECT_ID, location=settings.REGION)\n"
        "assert settings.CORPUS == 'projects/REPLACE_ME/locations/europe-west4/ragCorpora/REPLACE_ME'\n",
    )


@needs_uv
def test_document_processing_script_builds_a_valid_batch_request(tmp_path):
    root = starter(tmp_path, M + "document-processing", "documents")
    assert "--prefix" in python_in(root, "process_documents.py", "--help").stdout
    python_in(
        root,
        "-c",
        "import inspect, process_documents as m\n"
        "from google.cloud import documentai\n"
        "client = documentai.DocumentProcessorServiceClient\n"
        "name = client.processor_path('p', 'eu', 'abc')\n"
        "request = m.batch_request(name, '2026/', 'run1')\n"
        "assert request.name == 'projects/p/locations/eu/processors/abc'\n"
        "assert request.input_documents.gcs_prefix.gcs_uri_prefix == 'gs://REPLACE_ME-demo-input/2026/'\n"
        "assert request.document_output_config.gcs_output_config.gcs_uri == 'gs://REPLACE_ME-demo-output/run1/'\n"
        "inspect.signature(client.batch_process_documents).bind(None, request=request)\n"
        "status = documentai.BatchProcessMetadata.IndividualProcessStatus(input_gcs_source='a', output_gcs_destination='b')\n"
        "done = documentai.BatchProcessMetadata(state=documentai.BatchProcessMetadata.State.SUCCEEDED, individual_process_statuses=[status])\n"
        "copy = documentai.BatchProcessMetadata(done)\n"
        "assert copy.state.name == 'SUCCEEDED' and copy.state_message == ''\n"
        "assert copy.individual_process_statuses[0].status.message == ''\n",
    )
