"""Real toolchain checks of what the data pack generates. Needs network; no Google Cloud credentials.

- `terraform init` and `terraform validate` of the generated root (needs terraform).
- `dataform compile` of the starter Dataform project (needs Node.js).
- Building the starter Beam pipeline's graph with the pinned apache-beam (needs uv).
- Loading the starter DAGs with real Airflow 2 and Airflow 3 (needs uv).
"""

import json
import shutil

import pytest
from helpers import ci, manifest_with

from trellis import proc
from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.generators.template import TemplateGenerator

pytestmark = pytest.mark.integration
needs_terraform = pytest.mark.skipif(shutil.which("terraform") is None, reason="terraform is not on PATH")
needs_npx = pytest.mark.skipif(shutil.which("npx") is None, reason="npx (Node.js) is not on PATH")
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
GENS = {"template": TemplateGenerator()}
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


@needs_terraform
@pytest.mark.parametrize("name", list(ROOTS))
def test_generated_root_validates(name, tmp_path_factory):
    out = tmp_path_factory.mktemp("d") / "r"  # short path: Fabric module checkouts are deep
    generate_all(ROOTS[name], load_catalogue(), out, GENS)
    root = out / "infra" / "data"
    proc.run(["terraform", "init", "-backend=false", "-input=false"], cwd=root)
    result = proc.run(["terraform", "validate", "-no-color"], cwd=root)
    assert "Success! The configuration is valid." in result.stdout


# --- starter code ------------------------------------------------------------------------------------------

DATAFORM = {
    "one-warehouse": ([ci("sales-wh", P + "bigquery-warehouse", location="EU")], "sales_wh_curated", "sales_wh_raw", "EU"),
    "no-warehouse": ([], "REPLACE_ME", "REPLACE_ME", "REPLACE_ME"),
    "hostile-location": ([ci("wh", P + "bigquery-warehouse", location=HOSTILE)], "wh_curated", "wh_raw", HOSTILE),
}


@needs_npx
@pytest.mark.parametrize("name", list(DATAFORM))
def test_dataform_project_compiles(name, tmp_path):
    warehouses, dataset, raw_dataset, location = DATAFORM[name]
    generate_all(manifest_with(*warehouses, ci("models", P + "sql-transformation")), load_catalogue(), tmp_path / "r", GENS)
    project = tmp_path / "r" / "data" / "dataform" / "models"
    version = (project / "workflow_settings.yaml").read_text(encoding="utf-8").split("dataformCoreVersion: ")[1].strip()
    result = proc.run([shutil.which("npx"), "--yes", f"@dataform/cli@{version}", "compile", "--json"], cwd=project)
    graph = json.loads(result.stdout)
    assert not graph.get("graphErrors"), graph.get("graphErrors")
    assert graph["projectConfig"]["defaultLocation"] == location
    assert [t["target"] for t in graph["tables"]] == [{"schema": dataset, "name": "stg_example"}]
    assert graph["tables"][0]["type"] == "view"
    assert [d["target"] for d in graph["declarations"]] == [{"schema": raw_dataset, "name": "REPLACE_ME"}]
    assert graph["tables"][0]["dependencyTargets"] == [{"schema": raw_dataset, "name": "REPLACE_ME"}]
    assert [a["target"]["name"] for a in graph["assertions"]] == ["assert_stg_example_has_rows"]
    assert graph["assertions"][0]["dependencyTargets"] == [{"schema": dataset, "name": "stg_example"}]


BEAM_CHECK = """
import sys, apache_beam as beam, pipeline
from apache_beam.options.pipeline_options import PipelineOptions
p = beam.Pipeline(options=PipelineOptions([], streaming=True))
pipeline.build(p, "projects/my-project/subscriptions/events-dataflow", "my-project:wh_raw.events")
steps = [t.unique_name for t in p.to_runner_api().components.transforms.values()]
print("STEPS", " ".join(s for s in steps if "/" not in s))
print("ROW", pipeline.parse_event(b'{"a": 1}'))
"""


@needs_uv
def test_beam_pipeline_builds_its_graph_with_the_pinned_beam(tmp_path):
    generate_all(manifest_with(ci("events", P + "stream-processing")), load_catalogue(), tmp_path / "r", GENS)
    project = tmp_path / "r" / "data" / "streaming" / "events"
    result = proc.run(
        ["uv", "run", "--no-project", "--python", "3.12", "--with-requirements", "requirements.txt", "python", "-c", BEAM_CHECK],
        cwd=project,
    )
    assert "STEPS ReadEvents ParseEvents WriteRows" in result.stdout
    assert "ROW {'a': 1}" in result.stdout
    help_text = proc.run(
        ["uv", "run", "--no-project", "--python", "3.12", "--with-requirements", "requirements.txt", "python", "pipeline.py", "--help"],
        cwd=project,
    ).stdout
    assert "--input_subscription" in help_text and "--output_table" in help_text


DAG_CHECK = """
import airflow, example_dag
dag = example_dag.example()
print("AIRFLOW", airflow.__version__.split(".")[0])
print("DAG", dag.dag_id, sorted(t.task_id for t in dag.tasks))
"""
DAGBAG_CHECK = """
from airflow.models.dagbag import DagBag
bag = DagBag(dag_folder=".", include_examples=False)
print("ERRORS", bag.import_errors)
print("BAG", sorted(bag.dags))
"""


@needs_uv
@pytest.mark.parametrize(("version", "requirement"), [("2", "apache-airflow>=2.10,<3"), ("3", "apache-airflow>=3.1,<4")])
def test_example_dag_loads_in_its_airflow_version(version, requirement, tmp_path):
    m = manifest_with(ci("jobs", P + "orchestration", airflow_version=version))
    generate_all(m, load_catalogue(), tmp_path / "r", GENS)
    dags = tmp_path / "r" / "data" / "dags" / "jobs"
    uv = ["uv", "run", "--no-project", "--python", "3.12", "--with", requirement, "python", "-c"]
    env = {"AIRFLOW_HOME": str(tmp_path / "airflow_home")}
    result = proc.run([*uv, DAG_CHECK], cwd=dags, env=env)
    assert f"AIRFLOW {version}" in result.stdout
    assert "DAG jobs_example ['extract', 'report']" in result.stdout
    if version == "2":  # Airflow 3's DagBag imports fcntl, which Windows does not have
        result = proc.run([*uv, DAGBAG_CHECK], cwd=dags, env=env)
        assert "ERRORS {}" in result.stdout and "BAG ['jobs_example']" in result.stdout
