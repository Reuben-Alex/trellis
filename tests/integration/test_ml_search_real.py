"""Real `terraform validate` of the ML and search root. Needs terraform on PATH and network (Fabric modules)."""

import shutil

import pytest
from helpers import ci, manifest_with

from trellis import proc
from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("terraform") is None, reason="terraform is not on PATH"),
]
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
    generate_all(manifest_with(*components, shared=shared), load_catalogue(), out, {})
    root = out / "infra" / "ml"
    proc.run(["terraform", "init", "-backend=false", "-input=false"], cwd=root)
    result = proc.run(["terraform", "validate", "-no-color"], cwd=root)
    assert "Success! The configuration is valid." in result.stdout
    return root


def test_root_with_every_component_validates(tmp_path):
    root = validate(tmp_path, *[ci(cid.split(".")[-1][:12].rstrip("-"), cid, **a) for cid, a in ANSWERS.items()])
    assert len(list(root.glob("*.tf"))) == 10


@pytest.mark.parametrize("cid", [M + "rag-corpus", M + "enterprise-search-app", M + "vector-search"])
def test_single_component_root_validates(tmp_path, cid):
    root = validate(tmp_path, ci("only-one", cid, **ANSWERS[cid]))
    assert {p.name for p in root.glob("*.tf")} - {"variables.tf"} == {cid.split(".")[-1] + ".tf", "versions.tf"}


def test_root_without_answers_validates(tmp_path):
    validate(tmp_path, *[ci(cid.split(".")[-1][:12].rstrip("-"), cid) for cid in ANSWERS], shared={})
