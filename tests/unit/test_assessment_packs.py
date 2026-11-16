"""Cross-pack checks for the foundations, data and ML/search packs (pack-specific tests live beside them)."""

import pytest
from helpers import D, SRC, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.generators.template import TemplateGenerator
from trellis.manifest import add_requirement
from trellis.rules import load_pack_rules, run_rules

IDS = {
    "foundations": [
        "foundations.org-hierarchy", "foundations.project-factory", "foundations.shared-vpc-networking",
        "foundations.hybrid-connectivity", "foundations.identity-federation",
        "foundations.org-policies-security-baseline", "foundations.vpc-service-controls",
        "foundations.logging-monitoring", "foundations.cicd-baseline",
    ],
    "data": [
        "data.bigquery-warehouse", "data.batch-ingestion", "data.cdc-replication", "data.stream-processing",
        "data.sql-transformation", "data.orchestration", "data.governance-catalogue", "data.bi-semantic-layer",
    ],
    "ml_search": [
        "ml.custom-training-pipeline", "ml.online-serving", "ml.batch-prediction", "ml.model-evaluation",
        "ml.rag-corpus", "ml.enterprise-search-app", "ml.vector-search", "ml.document-processing",
    ],
}  # fmt: skip
ALL = [cid for ids in IDS.values() for cid in ids]


@pytest.fixture(scope="module")
def cat():
    return load_catalogue()


def test_all_builtin_packs_load_with_rules(cat):
    assert {p.name for p in cat.packs} == {"agentic", "foundations", "data", "ml_search"}
    for name, ids in IDS.items():
        pack = cat.pack(name)
        assert {c.id for c in pack.components} == set(ids)
        rules = load_pack_rules(pack)
        assert 4 <= len(rules) <= 8, name
        prefix = "ml." if name == "ml_search" else f"{name}."
        assert all(fn._trellis_rule[0].startswith(prefix) for fn in rules), name


@pytest.mark.parametrize("cid", ALL)
def test_component_is_templated(cat, cid):
    c = cat.get(cid)
    assert c.generator in ("composed", "template") and c.route == "none"
    assert (c.generator == "template") == (c.template is not None)
    assert len(c.signals) >= 3 and len(c.questions) >= 2 and c.manual_steps
    assert c.description.endswith(".")


def test_required_questions(cat):
    def q(cid):
        return {x.id: x for x in cat.get(cid).questions}

    assert q("foundations.org-hierarchy")["existing_org"].options == ["yes", "no"]
    assert q("foundations.hybrid-connectivity")["link_type"].options == ["vpn", "interconnect", "none"]
    assert {"location", "source_systems"} <= set(q("data.bigquery-warehouse"))
    assert "source_database" in q("data.cdc-replication")
    assert "sources" in q("ml.enterprise-search-app")
    assert {"document_types", "monthly_volume"} <= set(q("ml.document-processing"))


def test_shared_keys_are_shared_across_packs(cat):
    seen = {}
    for c in cat.components():
        for question in c.questions:
            if question.shared:
                seen.setdefault(question.shared, set()).add(c.pack)
    assert seen["security.cmek"] == {"agentic", "foundations", "data", "ml_search"}
    assert {"agentic", "data", "ml_search"} <= seen["security.data_residency"]
    assert {"agentic", "foundations"} <= seen["identity.idp"]


def test_one_scaffold_can_span_every_pack(cat, tmp_path):
    m = manifest_with(
        ci("lz", "foundations.org-hierarchy", existing_org="yes", environments="dev, prod", business_units="2"),
        ci("dwh", "data.bigquery-warehouse", location="EU", source_systems="SAP"),
        ci("search", "ml.enterprise-search-app", sources="intranet", location="eu"),
        shared={"security.cmek": "no", "security.data_residency": "eu"},
    )
    generate_all(m, cat, tmp_path / "repo", {"template": TemplateGenerator()})
    repo = tmp_path / "repo"
    for area, component in (("foundations", "org-hierarchy"), ("data", "bigquery-warehouse"), ("ml", "enterprise-search-app")):
        root = repo / "infra" / area
        assert (root / f"{component}.tf").is_file(), area
        assert (root / "versions.tf").is_file() and (root / "README.md").is_file(), area
        others = [p.name for p in root.glob("*.tf") if p.name not in (f"{component}.tf", "versions.tf", "variables.tf")]
        assert others == [], f"{area}: files rendered for components that are not in the engagement: {others}"
    assert not (repo / "docs" / "stubs").exists()
    assert "v60.0.0" in (repo / "infra/data/bigquery-warehouse.tf").read_text(encoding="utf-8")


def test_templated_requirement_reads_as_addressed(cat, tmp_path):
    m = manifest_with(ci("lz", "foundations.org-hierarchy", existing_org="yes"))
    r = add_requirement(m, "A landing zone is required", SRC)
    m.components[0].requirement_ids = [r.id]
    assert not [x for x in run_rules(m, cat, D) if x.rule_id == "core.no-template"]
    generate_all(m, cat, tmp_path / "repo", {})
    assert "| addressed |" in (tmp_path / "repo/docs/traceability.md").read_text(encoding="utf-8")


def test_entry_only_component_still_gets_a_stub(cat, tmp_path):
    m = manifest_with(ci("flows", "agentic.workflow-builder-agent", owner="HR ops"))
    assert [x.evidence for x in run_rules(m, cat, D) if x.rule_id == "core.no-template"] == ["flows"]
    generate_all(m, cat, tmp_path / "repo", {})
    stub = (tmp_path / "repo/docs/stubs/flows.md").read_text(encoding="utf-8")
    assert "owner: HR ops" in stub and "No template exists" in stub


def test_starter_code_and_infrastructure_come_from_the_same_component(cat, tmp_path):
    m = manifest_with(
        ci("models", "data.sql-transformation", git_remote="no"),
        ci("train", "ml.custom-training-pipeline", use_case="churn"),
        shared={"security.cmek": "no"},
    )
    generate_all(m, cat, tmp_path / "repo", {"template": TemplateGenerator()})
    repo = tmp_path / "repo"
    assert (repo / "data/dataform/models/workflow_settings.yaml").is_file()
    assert (repo / "infra/data/sql-transformation.tf").is_file()
    assert (repo / "ml/pipelines/train/pipeline.py").is_file()
    assert (repo / "infra/ml/custom-training-pipeline.tf").is_file()


def test_recorded_stages_across_packs_are_well_formed(cat):
    staged = [c for name in IDS for c in cat.pack(name).components if c.stage is not None]
    assert len(staged) >= 15
    for c in staged:
        assert c.stage.value in ("ga", "preview", "private-preview"), c.id
        assert c.stage.source_url.startswith("https://"), c.id
