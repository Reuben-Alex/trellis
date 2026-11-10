import pytest
from helpers import D, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.rules import load_pack_rules, run_rules

A = "agentic."
RT = A + "adk-agent-runtime"
REG = A + "ge-agent-registration"
SP = A + "ge-connector.sharepoint"

WITH_TEMPLATES = {
    RT: "agents_cli", A + "adk-agent-cloud-run": "agents_cli", A + "ge-app": "composed", REG: "composed",
    A + "tool.gcp-mcp.bigquery": "composed", A + "tool.gcp-mcp.cloud-storage": "composed",
    A + "tool.vendor-mcp.atlassian": "composed", A + "tool.vendor-mcp.salesforce": "composed",
    A + "tool.vendor-mcp.github": "composed", A + "tool.mcp-toolbox": "template",
    A + "ge-connector.drive": "composed", SP: "composed", A + "ge-connector.confluence-cloud": "composed",
    A + "ge-connector.jira-cloud": "composed", A + "ge-connector.servicenow": "composed",
}  # fmt: skip
ENTRY_ONLY = [
    A + "ge-connector.salesforce", A + "ge-connector.custom-mcp", A + "tool.vendor-mcp.slack",
    A + "tool.vendor-mcp.servicenow", A + "tool.vendor-mcp.workday", A + "tool.vendor-mcp.box",
    A + "tool.vendor-mcp.notion", A + "integration-connector.sap", A + "integration-connector.workday",
    A + "a2a-agent-external", A + "workflow-builder-agent",
]  # fmt: skip


@pytest.fixture(scope="module")
def cat():
    return load_catalogue()


def fired(cat, m, rule_id):
    return [r.evidence for r in run_rules(m, cat, D) if r.rule_id == rule_id]


def test_pack_loads_with_expected_components(cat):
    pack = cat.pack("agentic")
    assert pack.version == "0.1.0"
    assert {c.id for c in pack.components} == set(WITH_TEMPLATES) | set(ENTRY_ONLY)
    for cid, generator in WITH_TEMPLATES.items():
        assert cat.get(cid).generator == generator, cid
    for cid in ENTRY_ONLY:
        assert cat.get(cid).generator == "none", cid


def test_every_component_has_stage_signals_and_description(cat):
    for c in cat.pack("agentic").components:
        assert c.stage is not None and c.stage.verified_on.isoformat() == "2026-11-10", c.id
        assert c.stage.source_url.startswith("https://"), c.id
        assert len(c.signals) >= 3 and c.description, c.id


def test_routes_and_defaults(cat):
    assert cat.get(A + "tool.gcp-mcp.bigquery").route == "gcp-mcp"
    assert cat.get(A + "tool.vendor-mcp.atlassian").route == "vendor-mcp"
    assert cat.get(SP).route == "ge-native"
    assert cat.get(A + "integration-connector.sap").route == "integration-connectors"
    assert cat.get(A + "tool.mcp-toolbox").route == "self-hosted-mcp"
    defaults = {q.id: q.default for q in cat.get(A + "tool.vendor-mcp.atlassian").questions}
    assert defaults["mcp_url"] == "https://mcp.atlassian.com/v2/mcp"
    assert {q.id: q.default for q in cat.get(A + "tool.gcp-mcp.cloud-storage").questions}["mcp_url"] is None
    assert {q.id: q.default for q in cat.get(RT).questions}["region"] == "us-central1"


def test_stage_conflicts_recorded_as_unknown(cat):
    for cid in (A + "ge-connector.salesforce", A + "ge-connector.custom-mcp", A + "a2a-agent-external"):
        assert cat.get(cid).stage.value == "unknown"


def test_manual_steps_present(cat):
    assert "Model Armor" in cat.get(RT).manual_steps[0]
    assert "terraform import" in cat.get(A + "ge-app").manual_steps[0]
    assert "OAuth" in cat.get(A + "tool.vendor-mcp.github").manual_steps[0]
    assert "Secret Manager" in cat.get(SP).manual_steps[0]


def test_every_rule_with_platform_claim_has_source_url(cat):
    m = manifest_with(
        ci("agent", RT, region="europe-west1", google_search_grounding="yes", expected_qpm="500"),
        ci("reg", REG, agent="agent"),
        ci("orphan", REG, agent="nobody"),
        ci("sp", SP, mode="ingestion"),
        ci("drive", A + "ge-connector.drive"),
        ci("mcp", A + "ge-connector.custom-mcp"),
        shared={
            "security.cmek": "yes", "ge.location": "global", "security.data_residency": "eu", "identity.idp": "other",
            "ge.edition": "frontline", "security.vpc_sc": "yes", "ge.existing_data_stores": "yes",
        },
    )  # fmt: skip
    risks = [r for r in run_rules(m, cat, D) if r.rule_id.startswith("agentic.")]
    fired_ids = {r.rule_id for r in risks}
    declared = {fn._trellis_rule[0] for fn in load_pack_rules(cat.pack("agentic"))}
    assert len(declared) == 11
    # everything except the two location-dependent rules fires on this manifest
    assert declared - fired_ids == {"agentic.connector-location", "agentic.region-mismatch"}
    for r in risks:
        if r.rule_id != "agentic.registration-target-missing":
            assert r.source_url and r.source_url.startswith("https://"), r.rule_id
        assert r.message.endswith("."), r.rule_id


def test_cmek_global(cat):
    m = manifest_with(shared={"security.cmek": "yes", "ge.location": "global"})
    assert fired(cat, m, "agentic.cmek-global") == ["ge.location=global"]
    m.shared_answers["ge.location"] = "eu"
    assert fired(cat, m, "agentic.cmek-global") == []


def test_residency_search_grounding(cat):
    m = manifest_with(ci("a", RT, google_search_grounding="yes"), shared={"security.data_residency": "eu"})
    assert fired(cat, m, "agentic.residency-search-grounding") == ["a"]
    m.shared_answers["security.data_residency"] = "none"
    assert fired(cat, m, "agentic.residency-search-grounding") == []
    del m.shared_answers["security.data_residency"]
    assert fired(cat, m, "agentic.residency-search-grounding") == []
    m = manifest_with(ci("a", A + "adk-agent-cloud-run", google_search_grounding="yes"), shared={"security.data_residency": "us"})
    assert fired(cat, m, "agentic.residency-search-grounding") == ["a"]


def test_m365_ingestion_rule(cat):
    m = manifest_with(ci("sp", SP, mode="ingestion"), shared={"identity.idp": "google"})
    assert fired(cat, m, "agentic.m365-ingestion-needs-entra-wif") == ["sp"]
    m.shared_answers["identity.idp"] = "entra"
    assert fired(cat, m, "agentic.m365-ingestion-needs-entra-wif") == []
    m.shared_answers["identity.idp"] = "google"
    m.component("sp").answers["mode"] = "federated"
    assert fired(cat, m, "agentic.m365-ingestion-needs-entra-wif") == []


def test_m365_rule_silent_when_idp_unanswered(cat):
    assert fired(cat, manifest_with(ci("sp", SP, mode="ingestion")), "agentic.m365-ingestion-needs-entra-wif") == []


def test_workspace_needs_google_identity(cat):
    m = manifest_with(ci("drive", A + "ge-connector.drive"), shared={"identity.idp": "entra"})
    assert fired(cat, m, "agentic.workspace-needs-google-identity") == ["drive"]
    m.shared_answers["identity.idp"] = "google"
    assert fired(cat, m, "agentic.workspace-needs-google-identity") == []


def test_frontline_agent_registration(cat):
    m = manifest_with(ci("a", RT), ci("reg", REG, agent="a"), shared={"ge.edition": "frontline"})
    assert fired(cat, m, "agentic.frontline-agent-registration") == ["reg"]
    m.shared_answers["ge.edition"] = "plus"
    assert fired(cat, m, "agentic.frontline-agent-registration") == []


def test_connector_location(cat):
    m = manifest_with(ci("sp", SP), shared={"ge.location": "other"})
    assert fired(cat, m, "agentic.connector-location") == ["sp"]
    m.shared_answers["ge.location"] = "eu"
    assert fired(cat, m, "agentic.connector-location") == []


def test_vpc_sc_existing_data_stores(cat):
    m = manifest_with(shared={"security.vpc_sc": "yes", "ge.existing_data_stores": "yes"})
    assert fired(cat, m, "agentic.vpc-sc-existing-data-stores") == ["ge.existing_data_stores=yes"]
    m.shared_answers["ge.existing_data_stores"] = "no"
    assert fired(cat, m, "agentic.vpc-sc-existing-data-stores") == []


@pytest.mark.parametrize("qpm,expected", [("90", []), ("91", ["a"]), ("lots", []), ("", [])])
def test_quota_boundary(cat, qpm, expected):
    assert fired(cat, manifest_with(ci("a", RT, expected_qpm=qpm)), "agentic.agent-runtime-quota") == expected


def test_quota_rule_ignores_cloud_run_agents(cat):
    m = manifest_with(ci("a", A + "adk-agent-cloud-run", expected_qpm="500"))
    assert fired(cat, m, "agentic.agent-runtime-quota") == []


@pytest.mark.parametrize(
    "location,region,expected",
    [("us", "europe-west1", ["reg"]), ("us", "us-central1", []), ("eu", "europe-west1", []),
     ("eu", "us-central1", ["reg"]), ("global", "asia-south1", [])],
)  # fmt: skip
def test_region_mismatch(cat, location, region, expected):
    m = manifest_with(ci("a", RT, region=region), ci("reg", REG, agent="a"), shared={"ge.location": location})
    assert fired(cat, m, "agentic.region-mismatch") == expected


def test_registration_target_missing(cat):
    m = manifest_with(ci("a", RT), ci("reg", REG, agent="ghost"), ci("bq", A + "tool.gcp-mcp.bigquery", agent="a"))
    assert fired(cat, m, "agentic.registration-target-missing") == ["reg"]
    m.component("reg").answers["agent"] = "a"
    m.component("bq").answers["agent"] = "ghost"
    assert fired(cat, m, "agentic.registration-target-missing") == ["bq"]
    del m.component("bq").answers["agent"]
    assert fired(cat, m, "agentic.registration-target-missing") == []


def test_custom_mcp_policy(cat):
    m = manifest_with(ci("mcp", A + "ge-connector.custom-mcp"))
    assert fired(cat, m, "agentic.custom-mcp-policy") == ["mcp"]
    m.shared_answers["ge.custom_mcp_policy_confirmed"] = "yes"
    assert fired(cat, m, "agentic.custom-mcp-policy") == []
