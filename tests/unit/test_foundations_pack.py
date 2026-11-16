import re

import pytest
from helpers import D, ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.base import generate_all
from trellis.rules import load_pack_rules, run_rules

F = "foundations."
ORG, PF, VPC, HYB, IDF, POL, SC, LOG, CICD = (
    F + "org-hierarchy", F + "project-factory", F + "shared-vpc-networking", F + "hybrid-connectivity",
    F + "identity-federation", F + "org-policies-security-baseline", F + "vpc-service-controls",
    F + "logging-monitoring", F + "cicd-baseline",
)  # fmt: skip
ALL = [ORG, PF, VPC, HYB, IDF, POL, SC, LOG, CICD]
ROOT = "infra/foundations"
ROOT_FILES = {"versions.tf", "variables.tf", "README.md"}
FABRIC = "github.com/GoogleCloudPlatform/cloud-foundation-fabric//modules/"

INSTANCES = {
    ORG: ci("lz", ORG, existing_org="yes", environments="dev, prod", business_units="2"),
    PF: ci("factory", PF, project_count="12", billing_ready="yes"),
    VPC: ci("core-net", VPC, regions="europe-west1, europe-west4", internet_egress="yes", ip_ranges="10.0.0.0/16"),
    HYB: ci("dc-link", HYB, link_type="vpn", on_prem_locations="London DC", bandwidth="1 Gbps", bandwidth_gbps="1", interconnect_type="partner"),
    IDF: ci("sso", IDF, group_sync="no", admin_model="central IT"),
    POL: ci("baseline", POL, frameworks="ISO 27001"),
    SC: ci("perimeter", SC, protected_services="BigQuery", dry_run_phase="yes"),
    LOG: ci("central-logs", LOG, retention="1 year", retention_days="365", log_bucket_location="regional", siem_export="yes", on_call="platform team"),
    CICD: ci("iac", CICD, existing_iac="no", approval_process="platform lead", ci_platform="github"),
}  # fmt: skip
SHARED = {"identity.idp": "entra", "security.cmek": "yes", "security.data_residency": "eu", "security.vpc_sc": "yes"}


def tf_name(cid):
    return cid.removeprefix(F) + ".tf"


@pytest.fixture(scope="module")
def cat():
    return load_catalogue()


def render(cat, tmp_path, *components, shared=None):
    out = tmp_path / "repo"
    generate_all(manifest_with(*components, shared=SHARED if shared is None else shared), cat, out, {})
    root = out / ROOT
    return {p.name: p.read_text(encoding="utf-8") for p in root.iterdir()} if root.is_dir() else {}


def fired(cat, rule_id, *components, shared=None):
    return [r.evidence for r in run_rules(manifest_with(*components, shared=shared or {}), cat, D) if r.rule_id == rule_id]


def assert_clean_hcl(name, text):
    assert "{{" not in text and "{%" not in text and "%}" not in text, name
    for a, b in ("{}", "[]", "()"):
        assert text.count(a) == text.count(b), f"{name}: unbalanced {a}{b}"
    assert text.count('"') % 2 == 0, name


# --- catalogue ---------------------------------------------------------------------------------


def test_pack_loads_with_templates_and_rules(cat):
    pack = cat.pack("foundations")
    assert {c.id for c in pack.components} == set(ALL)
    for c in pack.components:
        assert c.generator == "composed", c.id
        assert c.manual_steps, c.id
        assert c.description.endswith(".")
    rules = load_pack_rules(pack)
    assert 4 <= len(rules) <= 8
    assert all(fn._trellis_rule[0].startswith(F) for fn in rules)


def test_kept_and_added_questions(cat):
    def q(cid):
        return {x.id: x for x in cat.get(cid).questions}

    assert q(ORG)["existing_org"].options == ["yes", "no"]
    assert q(HYB)["link_type"].options == ["vpn", "interconnect", "none"]
    assert q(HYB)["interconnect_type"].options == ["dedicated", "partner"]
    assert q(HYB)["bandwidth_gbps"].type == "text"
    assert q(LOG)["retention_days"].default == "30"
    assert q(LOG)["log_bucket_location"].options == ["regional", "global"]
    assert q(CICD)["ci_platform"].options == ["github", "gitlab", "other"]
    assert q(IDF)["idp"].shared == "identity.idp"
    assert q(POL)["cmek"].shared == "security.cmek" and q(SC)["vpc_sc"].shared == "security.vpc_sc"


# --- rules -------------------------------------------------------------------------------------


def test_every_rule_with_a_platform_claim_cites_an_official_page(cat):
    m = manifest_with(
        ci("lz", ORG, existing_org="no"),
        ci("factory", PF, billing_ready="no"),
        ci("net", VPC),
        ci("sso", IDF),
        ci("vpn", HYB, link_type="vpn", bandwidth_gbps="10"),
        ci("ic", HYB, link_type="interconnect", interconnect_type="dedicated"),
        ci("perimeter", SC, dry_run_phase="no"),
        ci("logs", LOG, retention_days="4000", log_bucket_location="global"),
        shared={"identity.idp": "entra", "security.cmek": "yes"},
    )
    risks = [r for r in run_rules(m, cat, D) if r.rule_id.startswith(F)]
    assert len({r.rule_id for r in risks}) == len(load_pack_rules(cat.pack("foundations")))
    for r in risks:
        assert r.source_url and re.match(r"https://(docs\.)?cloud\.google\.com/", r.source_url), r.rule_id


def test_organization_prerequisite(cat):
    rid = F + "organization-prerequisite"
    assert fired(cat, rid, ci("lz", ORG, existing_org="no")) == ["lz"]
    assert fired(cat, rid, ci("lz", ORG, existing_org="yes")) == []
    assert fired(cat, rid, ci("lz", ORG)) == []


def test_needs_organization(cat):
    rid = F + "needs-organization"
    lz = ci("lz", ORG, existing_org="no")
    assert fired(cat, rid, lz, ci("net", VPC), ci("sso", IDF), shared={"identity.idp": "entra"}) == ["net", "sso"]
    assert fired(cat, rid, lz, ci("sso", IDF), shared={"identity.idp": "google"}) == []
    assert fired(cat, rid, lz, ci("sso", IDF)) == []
    assert fired(cat, rid, ci("lz", ORG, existing_org="yes"), ci("net", VPC)) == []
    assert fired(cat, rid, ci("net", VPC)) == []


def test_billing_account_missing(cat):
    rid = F + "billing-account-missing"
    assert fired(cat, rid, ci("factory", PF, billing_ready="no")) == ["factory"]
    assert fired(cat, rid, ci("factory", PF, billing_ready="yes")) == []
    assert fired(cat, rid, ci("factory", PF)) == []


def test_vpc_sc_no_dry_run(cat):
    rid = F + "vpc-sc-no-dry-run"
    assert fired(cat, rid, ci("perimeter", SC, dry_run_phase="no")) == ["perimeter"]
    assert fired(cat, rid, ci("perimeter", SC, dry_run_phase="yes")) == []
    assert fired(cat, rid, ci("perimeter", SC)) == []


def test_vpn_tunnel_bandwidth(cat):
    rid = F + "vpn-tunnel-bandwidth"
    assert fired(cat, rid, ci("link", HYB, link_type="vpn", bandwidth_gbps="10")) == ["link"]
    assert fired(cat, rid, ci("link", HYB, link_type="vpn", bandwidth_gbps="3")) == []
    assert fired(cat, rid, ci("link", HYB, link_type="vpn", bandwidth_gbps="lots")) == []
    assert fired(cat, rid, ci("link", HYB, link_type="vpn")) == []
    assert fired(cat, rid, ci("link", HYB, link_type="interconnect", bandwidth_gbps="10")) == []


def test_dedicated_interconnect_colocation(cat):
    rid = F + "dedicated-interconnect-colocation"
    assert fired(cat, rid, ci("link", HYB, link_type="interconnect", interconnect_type="dedicated")) == ["link"]
    assert fired(cat, rid, ci("link", HYB, link_type="interconnect", interconnect_type="partner")) == []
    assert fired(cat, rid, ci("link", HYB, link_type="interconnect")) == []
    assert fired(cat, rid, ci("link", HYB, link_type="vpn", interconnect_type="dedicated")) == []


def test_log_retention_max(cat):
    rid = F + "log-retention-max"
    assert fired(cat, rid, ci("logs", LOG, retention_days="3651")) == ["logs"]
    assert fired(cat, rid, ci("logs", LOG, retention_days="3650")) == []
    assert fired(cat, rid, ci("logs", LOG, retention_days="ten years")) == []
    assert fired(cat, rid, ci("logs", LOG)) == []


def test_cmek_log_bucket_global(cat):
    rid = F + "cmek-log-bucket-global"
    logs = ci("logs", LOG, log_bucket_location="global")
    assert fired(cat, rid, logs, shared={"security.cmek": "yes"}) == ["logs"]
    assert fired(cat, rid, logs, shared={"security.cmek": "no"}) == []
    assert fired(cat, rid, logs) == []
    assert fired(cat, rid, ci("logs", LOG, log_bucket_location="regional"), shared={"security.cmek": "yes"}) == []
    assert fired(cat, rid, ci("logs", LOG), shared={"security.cmek": "yes"}) == []


# --- templates ---------------------------------------------------------------------------------


def test_full_root_renders_one_file_per_component(cat, tmp_path):
    files = render(cat, tmp_path, *INSTANCES.values())
    assert set(files) == ROOT_FILES | {tf_name(cid) for cid in ALL}
    for name, text in files.items():
        if name.endswith(".tf"):
            assert_clean_hcl(name, text)
    sources = re.findall(r'source\s*=\s*"([^"]+)"', "".join(v for k, v in files.items() if k != "versions.tf"))
    assert sources and all(s.startswith(FABRIC) and s.endswith("?ref=v60.0.0") for s in sources)
    for var in ("organization_id", "billing_account", "project_id", "region"):
        assert f'variable "{var}"' in files["variables.tf"]
    readme = files["README.md"]
    assert "core.longpaths" in readme and "terraform apply" in readme and "trellis: manual" in readme
    assert "infra/data" in readme and "{{" not in readme


@pytest.mark.parametrize("cid", ALL)
def test_single_component_root(cat, tmp_path, cid):
    files = render(cat, tmp_path, INSTANCES[cid])
    assert set(files) == ROOT_FILES | {tf_name(cid)}
    assert_clean_hcl(cid, files[tf_name(cid)])
    # nothing may point into another component's file
    others = [i.instance_name.replace("-", "_") for k, i in INSTANCES.items() if k != cid]
    for other in others:
        assert f"module.{other}" not in files[tf_name(cid)]


def test_components_with_no_answers_still_render(cat, tmp_path):
    files = render(cat, tmp_path, *(ci(f"c{i}", cid) for i, cid in enumerate(ALL)), shared={})
    for name, text in files.items():
        if name.endswith(".tf"):
            assert_clean_hcl(name, text)
    assert "org-hierarchy.tf" in files and "hybrid-connectivity.tf" not in files


def test_answers_drive_the_terraform(cat, tmp_path):
    files = render(cat, tmp_path, *INSTANCES.values())
    assert 'toset(["dev", "prod"])' in files["org-hierarchy.tf"]
    vpc = files["shared-vpc-networking.tf"]
    assert '"europe-west1"' in vpc and '"europe-west4"' in vpc and "net-cloudnat" in vpc
    assert "shared_vpc_host = true" in vpc
    hyb = files["hybrid-connectivity.tf"]
    assert "net-vpn-ha" in hyb and "module.core_net.self_link" in hyb
    assert 'attribute_mapping_template = "azuread"' in files["identity-federation.tf"]
    pol = files["org-policies-security-baseline.tf"]
    assert '"in:eu-locations"' in pol and '"gcp.restrictNonCmekServices"' in pol
    assert "use_explicit_dry_run_spec = true" in files["vpc-service-controls.tf"]
    log = files["logging-monitoring.tf"]
    assert "retention    = 365" in log and "kms_key_name" in log and "location     = var.region" in log
    assert 'type        = "pubsub"' in log
    assert "https://token.actions.githubusercontent.com" in files["cicd-baseline.tf"]
    assert all("trellis: manual" in files[tf_name(cid)] for cid in (PF, VPC, HYB, IDF, SC, CICD))


def test_answer_variants(cat, tmp_path):
    files = render(
        cat,
        tmp_path,
        ci("net", VPC, regions="us-central1", internet_egress="no"),
        ci("ic", HYB, link_type="interconnect", interconnect_type="dedicated"),
        ci("pic", HYB, link_type="interconnect", interconnect_type="partner"),
        ci("sso", IDF),
        ci("baseline", POL),
        ci("perimeter", SC, dry_run_phase="no"),
        ci("logs", LOG, retention_days="forever", log_bucket_location="global", siem_export="no"),
        ci("iac", CICD, ci_platform="other"),
        shared={"identity.idp": "other", "security.cmek": "no", "security.data_residency": "in-country"},
    )
    assert "net-cloudnat" not in files["shared-vpc-networking.tf"]
    hyb = files["hybrid-connectivity.tf"]
    assert "dedicated_interconnect_config" in hyb and "partner_interconnect_config" in hyb
    assert "module.net.name" in hyb
    assert "oidc" in files["identity-federation.tf"] and "azuread" not in files["identity-federation.tf"]
    pol = files["org-policies-security-baseline.tf"]
    assert "gcp.restrictNonCmekServices" not in pol and '["REPLACE_ME"]' in pol
    sc = files["vpc-service-controls.tf"]
    assert "use_explicit_dry_run_spec" not in sc and "status = {" in sc
    log = files["logging-monitoring.tf"]
    assert "retention    = 30" in log and "kms_key_name" not in log and "pubsub" not in log
    assert "workload_identity_pool" not in files["cicd-baseline.tf"]
    for name, text in files.items():
        if name.endswith(".tf"):
            assert_clean_hcl(name, text)


def test_google_idp_and_no_link_render_no_resources(cat, tmp_path):
    files = render(
        cat, tmp_path, ci("sso", IDF), ci("link", HYB, link_type="none"), ci("lz", ORG), shared={"identity.idp": "google"}
    )
    assert set(files) == ROOT_FILES | {"org-hierarchy.tf"}


def test_two_instances_of_one_component(cat, tmp_path):
    files = render(cat, tmp_path, ci("lz-a", ORG, environments="dev"), ci("lz-b", ORG, environments="prod"))
    text = files["org-hierarchy.tf"]
    assert 'module "lz_a_folders"' in text and 'module "lz_b_folders"' in text
    assert_clean_hcl("org-hierarchy.tf", text)


def test_hostile_answers_stay_inside_their_strings(cat, tmp_path):
    hostile = 'dev", "x\n${var.billing_account}%{if true}'
    files = render(
        cat,
        tmp_path,
        ci("lz", ORG, environments=hostile),
        ci("net", VPC, regions=hostile, internet_egress="yes"),
    )
    for name in ("org-hierarchy.tf", "shared-vpc-networking.tf"):
        text = files[name]
        assert '\\"' in text and "\\n" in text, name
        assert "$${var.billing_account}" in text and "%%{if true}" in text, name
        stripped = text.replace("$${", "").replace("%%{", "")
        assert "${var.billing_account}" not in stripped and "%{if" not in stripped, name
        # the answer never starts a line of its own: the raw newline was escaped
        assert not any(line.startswith("${var.billing_account}") for line in text.splitlines()), name


# --- launch stages -----------------------------------------------------------------------------


def test_recorded_stages_are_well_formed(cat):
    for c in cat.pack("foundations").components:
        if c.stage is None:
            continue
        assert c.stage.value in ("ga", "preview", "private-preview"), c.id
        assert c.stage.verified_on.isoformat() == "2026-11-17", c.id
        assert c.stage.source_url.startswith("https://"), c.id


def test_which_components_have_a_stage(cat):
    # PF and LOG have none: no official page states the stage of what their templates create.
    staged = {c.id for c in cat.pack("foundations").components if c.stage is not None}
    assert staged == {ORG, VPC, HYB, IDF, POL, SC, CICD}
