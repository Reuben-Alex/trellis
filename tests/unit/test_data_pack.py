import re

import pytest
from helpers import D, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.rules import load_pack_rules, run_rules

P = "data."
WH, BATCH, CDC, STREAM = P + "bigquery-warehouse", P + "batch-ingestion", P + "cdc-replication", P + "stream-processing"
SQL, ORCH, GOV, BI = P + "sql-transformation", P + "orchestration", P + "governance-catalogue", P + "bi-semantic-layer"
ALL = [WH, BATCH, CDC, STREAM, SQL, ORCH, GOV, BI]
ROOT = "infra/data"
FABRIC = "github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/"
HOSTILE = 'EU"\n${file("/etc/passwd")} %{if true}x%{endif}'


@pytest.fixture(scope="module")
def cat():
    return load_catalogue()


def fired(cat, m, rule_id):
    return [r.evidence for r in run_rules(m, cat, D) if r.rule_id == rule_id]


def full_manifest(**shared):
    return manifest_with(
        ci("wh", WH, location="EU", source_systems="SAP"),
        ci("files", BATCH, schedule="hourly", file_format="parquet"),
        ci("orders-cdc", CDC, source_database="PostgreSQL 15", source_engine="postgresql", private_connectivity="yes"),
        ci("events", STREAM, throughput="100"),
        ci("models", SQL, existing_models="no", git_remote="yes"),
        ci("airflow", ORCH, existing_airflow="no", airflow_version="none", environment_size="medium"),
        ci("gov", GOV, sensitive_data="yes"),
        ci("looker", BI, bi_tool="Looker", user_count="200", looker_edition="enterprise", network="private"),
        shared={"security.cmek": "yes", "security.data_residency": "eu", "security.vpc_sc": "no", **shared},
    )


def render(cat, tmp_path, m):
    out = tmp_path / "repo"
    generate_all(m, cat, out, {})
    return out / ROOT


def tf_files(root):
    return {p.name: p.read_text(encoding="utf-8") for p in root.glob("*.tf")}


def strip_strings_and_comments(text):
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', text)
    return re.sub(r"#[^\n]*", "", text)


def assert_well_formed(files):
    for name, text in files.items():
        assert "{{" not in text and "{%" not in text and "%}" not in text, name
        code = strip_strings_and_comments(text)
        assert code.count("{") == code.count("}"), name
        assert code.count("[") == code.count("]"), name
        assert code.count("(") == code.count(")"), name
        assert code.count('"') % 2 == 0, name
        assert "\r" not in text, name


# --- catalogue ---------------------------------------------------------------------------------------------


def test_pack_loads_with_all_components_templated(cat):
    pack = cat.pack("data")
    assert pack.version == "0.1.0"
    assert {c.id for c in pack.components} == set(ALL)
    for cid in ALL:
        c = cat.get(cid)
        assert c.generator == "composed" and c.route == "none", cid
        assert c.manual_steps and c.description.endswith("."), cid
        assert c.stage is None or c.stage.verified_on.isoformat() == "2026-11-16", cid
    assert 4 <= len(load_pack_rules(pack)) <= 8


def test_questions_kept_and_added(cat):
    def q(cid):
        return {x.id: x for x in cat.get(cid).questions}

    assert {"location", "source_systems", "data_volume", "data_residency", "cmek"} <= set(q(WH))
    assert {"source_database", "table_count", "private_connectivity"} <= set(q(CDC))
    assert q(CDC)["source_engine"].options == ["mysql", "postgresql", "oracle", "sql-server", "mongodb", "spanner", "other"]
    assert q(BATCH)["schedule"].options == ["under-15-minutes", "every-15-minutes", "hourly", "daily", "weekly"]
    assert q(BATCH)["file_format"].options == ["csv", "json", "avro", "parquet", "orc"]
    assert q(ORCH)["airflow_version"].options == ["none", "1", "2", "3"]
    assert q(ORCH)["environment_size"].options == ["small", "medium", "large"]
    assert q(BI)["looker_edition"].options == ["standard", "enterprise", "embed"]
    assert q(BI)["network"].options == ["public", "private"]
    assert q(SQL)["git_remote"].options == ["yes", "no"]
    assert q(WH)["cmek"].shared == q(SQL)["cmek"].shared == q(BI)["cmek"].shared == "security.cmek"
    assert q(BI)["vpc_sc"].shared == "security.vpc_sc"
    assert q(STREAM)["data_residency"].shared == "security.data_residency"


# --- rules -------------------------------------------------------------------------------------------------


def test_residency_location_mismatch(cat):
    rid = "data.residency-location-mismatch"
    eu = {"security.data_residency": "eu"}
    assert fired(cat, manifest_with(ci("wh", WH, location="US"), shared=eu), rid) == ["wh"]
    assert fired(cat, manifest_with(ci("wh", WH, location="us-central1"), shared=eu), rid) == ["wh"]
    assert fired(cat, manifest_with(ci("wh", WH, location="europe-west1"), shared={"security.data_residency": "us"}), rid) == ["wh"]
    assert fired(cat, manifest_with(ci("wh", WH, location="EU"), shared=eu), rid) == []
    assert fired(cat, manifest_with(ci("wh", WH, location=" europe-west4 "), shared=eu), rid) == []
    assert fired(cat, manifest_with(ci("wh", WH, location="US"), shared={"security.data_residency": "none"}), rid) == []
    assert fired(cat, manifest_with(ci("wh", WH, location="US"), shared={"security.data_residency": "in-country"}), rid) == []
    assert fired(cat, manifest_with(ci("wh", WH, location="US")), rid) == []
    assert fired(cat, manifest_with(ci("wh", WH), shared=eu), rid) == []


def test_transfer_min_interval(cat):
    rid = "data.transfer-min-interval"
    assert fired(cat, manifest_with(ci("files", BATCH, schedule="under-15-minutes")), rid) == ["files"]
    assert fired(cat, manifest_with(ci("files", BATCH, schedule="every-15-minutes")), rid) == []
    assert fired(cat, manifest_with(ci("files", BATCH)), rid) == []


def test_cdc_unsupported_source(cat):
    rid = "data.cdc-unsupported-source"
    assert fired(cat, manifest_with(ci("cdc", CDC, source_engine="other")), rid) == ["cdc"]
    for engine in ("mysql", "postgresql", "oracle", "sql-server", "mongodb", "spanner"):
        assert fired(cat, manifest_with(ci("cdc", CDC, source_engine=engine)), rid) == []
    assert fired(cat, manifest_with(ci("cdc", CDC)), rid) == []


def test_cdc_no_private_connectivity(cat):
    rid = "data.cdc-no-private-connectivity"
    assert fired(cat, manifest_with(ci("cdc", CDC, private_connectivity="no")), rid) == ["cdc"]
    assert fired(cat, manifest_with(ci("cdc", CDC, private_connectivity="yes")), rid) == []
    assert fired(cat, manifest_with(ci("cdc", CDC)), rid) == []


def test_airflow_1_not_supported(cat):
    rid = "data.airflow-1-not-supported"
    assert fired(cat, manifest_with(ci("af", ORCH, existing_airflow="yes", airflow_version="1")), rid) == ["af"]
    assert fired(cat, manifest_with(ci("af", ORCH, existing_airflow="yes", airflow_version="2")), rid) == []
    assert fired(cat, manifest_with(ci("af", ORCH, existing_airflow="yes")), rid) == []


def test_looker_standard_user_limit(cat):
    rid = "data.looker-standard-user-limit"
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard", user_count="51")), rid) == ["bi"]
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard", user_count=" 50 ")), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="enterprise", user_count="500")), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard", user_count="about a hundred")), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, user_count="500")), rid) == []


def test_looker_standard_private_or_vpc_sc(cat):
    rid = "data.looker-standard-no-private-networking"
    vpc_sc = {"security.vpc_sc": "yes"}
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard", network="private")), rid) == ["bi"]
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard", network="public"), shared=vpc_sc), rid) == ["bi"]
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard", network="public")), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="embed", network="private"), shared=vpc_sc), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, network="private"), shared=vpc_sc), rid) == []


def test_looker_cmek_edition(cat):
    rid = "data.looker-cmek-edition"
    cmek = {"security.cmek": "yes"}
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard"), shared=cmek), rid) == ["bi"]
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="enterprise"), shared=cmek), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard"), shared={"security.cmek": "no"}), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI, looker_edition="standard")), rid) == []
    assert fired(cat, manifest_with(ci("bi", BI), shared=cmek), rid) == []


def test_every_finding_cites_an_official_page(cat):
    m = manifest_with(
        ci("wh", WH, location="US"),
        ci("files", BATCH, schedule="under-15-minutes"),
        ci("cdc", CDC, source_engine="other", private_connectivity="no"),
        ci("af", ORCH, existing_airflow="yes", airflow_version="1"),
        ci("bi", BI, looker_edition="standard", user_count="900", network="private"),
        shared={"security.data_residency": "eu", "security.cmek": "yes", "security.vpc_sc": "yes"},
    )
    risks = [r for r in run_rules(m, cat, D) if r.rule_id.startswith("data.")]
    declared = {fn._trellis_rule[0] for fn in load_pack_rules(cat.pack("data"))}
    assert {r.rule_id for r in risks} == declared
    for r in risks:
        assert r.source_url and r.source_url.startswith("https://docs.cloud.google.com/"), r.rule_id
        assert r.message.endswith("."), r.rule_id
    assert not [r for r in run_rules(m, cat, D) if r.rule_id == "core.rule-error"]


def test_no_data_rule_fires_on_clean_or_empty_manifest(cat):
    for m in (full_manifest(), manifest_with(*[ci(f"c{i}", cid) for i, cid in enumerate(ALL)])):
        risks = run_rules(m, cat, D)
        assert not [r for r in risks if r.rule_id.startswith("data.") or r.rule_id == "core.rule-error"]
        assert not [r for r in risks if r.rule_id == "core.no-template"]


# --- templates ---------------------------------------------------------------------------------------------


def test_full_root_renders_every_component(cat, tmp_path):
    root = render(cat, tmp_path, full_manifest())
    files = tf_files(root)
    assert set(files) == {cid.removeprefix(P) + ".tf" for cid in ALL} | {"versions.tf", "variables.tf"}
    assert_well_formed(files)
    assert not (tmp_path / "repo/docs/stubs").exists()
    everything = "\n".join(files.values())
    for source in re.findall(r'^  source\s*=\s*"([^"]+)"', everything, flags=re.M):
        assert source.startswith(FABRIC) and source.endswith("?ref=v60.0.0"), source
    assert "REPLACE_ME" in everything and "# trellis: manual — " in everything
    for line in everything.splitlines():
        if "REPLACE_ME" in line:
            assert "# trellis: manual — " in line, line

    assert 'location   = "EU"' in files["bigquery-warehouse.tf"]
    assert 'toset(["raw", "curated", "serving"])' in files["bigquery-warehouse.tf"]
    assert "encryption_key" in files["bigquery-warehouse.tf"]
    assert 'module.wh_datasets["raw"].dataset_id' in files["batch-ingestion.tf"]
    assert 'file_format                     = "PARQUET"' in files["batch-ingestion.tf"]
    assert "postgresql_profile" in files["cdc-replication.tf"] and "google_datastream_private_connection" in files["cdc-replication.tf"]
    assert 'resource "google_datastream_stream" "orders_cdc"' in files["cdc-replication.tf"]
    assert "regions    = [var.region]" in files["stream-processing.tf"]
    assert "kms_key_name" in files["sql-transformation.tf"] and "git_remote_settings" in files["sql-transformation.tf"]
    assert 'image_version = "composer-3-airflow-2"' in files["orchestration.tf"]
    assert 'environment_size = "ENVIRONMENT_SIZE_MEDIUM"' in files["orchestration.tf"]
    assert "data-catalog-policy-tag" in files["governance-catalogue.tf"] and "dataplex-aspect-types" in files["governance-catalogue.tf"]
    assert 'platform_edition = "LOOKER_CORE_ENTERPRISE_ANNUAL"' in files["bi-semantic-layer.tf"]
    assert "psc_config" in files["bi-semantic-layer.tf"]
    assert "looker_oauth_client_secret" in files["variables.tf"]

    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "core.longpaths true" in readme and "terraform apply" in readme and "foundations" in readme
    for cid in ALL:
        assert cat.get(cid).manual_steps[0] in readme, cid


@pytest.mark.parametrize("cid", ALL)
def test_single_component_root(cat, tmp_path, cid):
    root = render(cat, tmp_path, manifest_with(ci("only-one", cid)))
    files = tf_files(root)
    assert set(files) == {cid.removeprefix(P) + ".tf", "versions.tf", "variables.tf"}
    assert_well_formed(files)
    text = files[cid.removeprefix(P) + ".tf"]
    assert "only_one" in text
    assert not re.search(r"\bmodule\.(?!only_one_)", text), "reference into another component's file"
    assert ("looker_oauth_client_id" in files["variables.tf"]) == (cid == BI)
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert cat.get(cid).manual_steps[0] in readme
    for other in ALL:
        if other != cid:
            assert cat.get(other).manual_steps[0] not in readme


def test_other_packs_do_not_get_a_data_root(cat, tmp_path):
    generate_all(manifest_with(ci("ge", "agentic.ge-app"), shared={"ge.location": "eu"}), cat, tmp_path / "repo", {})
    assert not (tmp_path / "repo" / ROOT).exists()


def test_several_instances_of_one_component(cat, tmp_path):
    m = manifest_with(ci("sales-wh", WH, location="EU"), ci("ops-wh", WH, location="us-central1"), ci("a", STREAM), ci("b", STREAM))
    files = tf_files(render(cat, tmp_path, m))
    assert_well_formed(files)
    wh = files["bigquery-warehouse.tf"]
    assert 'module "sales_wh_datasets"' in wh and 'module "ops_wh_datasets"' in wh
    assert '"sales_wh_${each.key}"' in wh and 'location   = "us-central1"' in wh
    assert 'module "a_topic"' in files["stream-processing.tf"] and 'module "b_topic"' in files["stream-processing.tf"]


def test_answers_change_the_output(cat, tmp_path):
    m = manifest_with(
        ci("wh", WH),
        ci("cdc", CDC, source_engine="mysql", private_connectivity="no"),
        ci("spanner-cdc", CDC, source_engine="spanner"),
        ci("events", STREAM),
        ci("models", SQL, git_remote="no"),
        ci("airflow", ORCH, airflow_version="3"),
        ci("gov", GOV, sensitive_data="no"),
        ci("looker", BI, looker_edition="standard", network="public"),
        shared={"security.cmek": "no", "security.data_residency": "none"},
    )
    files = tf_files(render(cat, tmp_path, m))
    assert_well_formed(files)
    assert 'location   = "REPLACE_ME" # trellis: manual — ' in files["bigquery-warehouse.tf"]
    assert "encryption_key" not in files["bigquery-warehouse.tf"]
    cdc = files["cdc-replication.tf"]
    assert "mysql_profile" in cdc and "google_datastream_private_connection" not in cdc
    assert 'resource "google_datastream_stream" "cdc"' in cdc
    assert 'resource "google_datastream_stream" "spanner_cdc"' not in cdc
    assert 'resource "google_datastream_connection_profile" "spanner_cdc_destination"' in cdc
    assert "regions" not in files["stream-processing.tf"] and "kms_key" not in files["stream-processing.tf"]
    assert FABRIC + "dataform-repository?ref=v60.0.0" in files["sql-transformation.tf"]
    assert "remote_repository_settings" not in files["sql-transformation.tf"]
    assert 'image_version = "composer-3-airflow-3"' in files["orchestration.tf"]
    assert "encryption_config" not in files["orchestration.tf"]
    assert "data-catalog-policy-tag" not in files["governance-catalogue.tf"]
    assert 'platform_edition = "LOOKER_CORE_STANDARD_ANNUAL"' in files["bi-semantic-layer.tf"]
    assert "public = true" in files["bi-semantic-layer.tf"]


def test_hostile_answer_stays_inside_its_string(cat, tmp_path):
    m = manifest_with(ci("wh", WH, location=HOSTILE), ci("files", BATCH), ci("cdc", CDC, source_engine="mysql"), ci("gov", GOV, sensitive_data="yes"))
    files = tf_files(render(cat, tmp_path, m))
    assert_well_formed(files)
    escaped = r'"EU\"\n$${file(\"/etc/passwd\")} %%{if true}x%%{endif}"'
    for name in ("bigquery-warehouse.tf", "batch-ingestion.tf", "cdc-replication.tf"):
        assert escaped in files[name], name
        assert "\n${file" not in files[name] and '"EU"' not in files[name], name
    assert r'"eu\"\n$${file(\"/etc/passwd\")} %%{if true}x%%{endif}"' in files["governance-catalogue.tf"]
