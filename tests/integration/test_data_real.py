"""Real `terraform init` and `terraform validate` of the data pack's generated root. Needs network and terraform."""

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
P = "data."
HOSTILE = 'EU"\n${file("/etc/passwd")} %{if true}x%{endif}'

ROOTS = {
    "every-component": manifest_with(
        ci("wh", P + "bigquery-warehouse", location="EU", source_systems="SAP"),
        ci("files", P + "batch-ingestion", schedule="hourly", file_format="parquet"),
        ci("orders-cdc", P + "cdc-replication", source_engine="postgresql", private_connectivity="yes"),
        ci("events", P + "stream-processing"),
        ci("models", P + "sql-transformation", git_remote="yes"),
        ci("airflow", P + "orchestration", airflow_version="2", environment_size="medium"),
        ci("gov", P + "governance-catalogue", sensitive_data="yes"),
        ci("looker", P + "bi-semantic-layer", looker_edition="enterprise", network="private", user_count="200"),
        shared={"security.cmek": "yes", "security.data_residency": "eu"},
    ),
    "warehouse-only-hostile-location": manifest_with(ci("wh", P + "bigquery-warehouse", location=HOSTILE)),
    "cdc-only": manifest_with(ci("crm-cdc", P + "cdc-replication", source_engine="sql-server", private_connectivity="no")),
    "sql-transformation-only": manifest_with(ci("models", P + "sql-transformation", git_remote="no")),
}


@pytest.mark.parametrize("name", list(ROOTS))
def test_generated_root_validates(name, tmp_path_factory):
    out = tmp_path_factory.mktemp("d") / "r"  # short path: Fabric module checkouts are deep
    generate_all(ROOTS[name], load_catalogue(), out, {})
    root = out / "infra" / "data"
    proc.run(["terraform", "init", "-backend=false", "-input=false"], cwd=root)
    result = proc.run(["terraform", "validate", "-no-color"], cwd=root)
    assert "Success! The configuration is valid." in result.stdout
