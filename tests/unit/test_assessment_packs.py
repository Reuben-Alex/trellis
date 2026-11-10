import pytest
from helpers import D, SRC, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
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


def test_all_builtin_packs_load(cat):
    assert {p.name for p in cat.packs} == {"agentic", "foundations", "data", "ml_search"}
    for name, ids in IDS.items():
        pack = cat.pack(name)
        assert pack.version == "0.1.0" and {c.id for c in pack.components} == set(ids)
        assert load_pack_rules(pack) == []


@pytest.mark.parametrize("cid", ALL)
def test_component_present_and_assess_only(cat, cid):
    c = cat.get(cid)
    assert c.generator == "none" and c.route == "none" and c.stage is None
    assert 3 <= len(c.signals) <= 6 and 2 <= len(c.questions) <= 4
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


def test_shared_keys_consistent_across_packs(cat):
    seen = {}
    for c in cat.components():
        for question in c.questions:
            if question.shared:
                seen.setdefault(question.shared, set()).add(c.pack)
    assert {"agentic", "foundations"} <= seen["security.vpc_sc"]
    assert {"agentic", "data"} <= seen["security.data_residency"]
    assert {"agentic", "foundations"} <= seen["identity.idp"]
    assert len(seen["security.cmek"]) >= 2


def test_scaffold_emits_stub_for_assess_only_component(cat, tmp_path):
    m = manifest_with(ci("lz", "foundations.org-hierarchy", existing_org="no"))
    r = add_requirement(m, "A landing zone is required", SRC)
    m.components[0].requirement_ids = [r.id]
    risks = run_rules(m, cat, D)
    assert [x.evidence for x in risks if x.rule_id == "core.no-template"] == ["lz"]
    assert not [x for x in risks if x.rule_id.startswith("core.stage")]
    generate_all(m, cat, tmp_path / "repo", {})
    stub = (tmp_path / "repo/docs/stubs/lz.md").read_text(encoding="utf-8")
    assert "existing_org: no" in stub and "No template exists" in stub
