"""Real `terraform validate` of the foundations root. Needs network (Fabric modules and providers are downloaded)."""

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
F = "foundations."
SHARED = {"identity.idp": "entra", "security.cmek": "yes", "security.data_residency": "eu", "security.vpc_sc": "yes"}
INSTANCES = {
    "org-hierarchy": ci("lz", F + "org-hierarchy", existing_org="yes", environments='dev, prod, "odd" ${name}'),
    "project-factory": ci("factory", F + "project-factory", billing_ready="yes"),
    "shared-vpc-networking": ci("core-net", F + "shared-vpc-networking", regions="europe-west1, europe-west4", internet_egress="yes"),
    "hybrid-connectivity": ci("dc-link", F + "hybrid-connectivity", link_type="vpn"),
    "identity-federation": ci("sso", F + "identity-federation"),
    "org-policies-security-baseline": ci("baseline", F + "org-policies-security-baseline"),
    "vpc-service-controls": ci("perimeter", F + "vpc-service-controls", dry_run_phase="yes"),
    "logging-monitoring": ci("central-logs", F + "logging-monitoring", retention_days="365", log_bucket_location="regional", siem_export="yes"),
    "cicd-baseline": ci("iac", F + "cicd-baseline", ci_platform="github"),
}  # fmt: skip
ROOTS = {
    "all": list(INSTANCES),
    "hybrid-alone": ["hybrid-connectivity"],
    "logging-alone": ["logging-monitoring"],
    "cicd-alone": ["cicd-baseline"],
}


@pytest.fixture(scope="module")
def plugin_cache(tmp_path_factory):
    return tmp_path_factory.mktemp("tf-plugins")


@pytest.mark.parametrize("root", ROOTS)
def test_generated_root_validates(root, tmp_path, plugin_cache):
    out = tmp_path / "r"
    generate_all(manifest_with(*(INSTANCES[k] for k in ROOTS[root]), shared=SHARED), load_catalogue(), out, {})
    infra = out / "infra" / "foundations"
    assert {p.stem for p in infra.glob("*.tf")} == set(ROOTS[root]) | {"versions", "variables"}
    env = {"TF_PLUGIN_CACHE_DIR": str(plugin_cache)}
    proc.run(["terraform", "init", "-backend=false", "-input=false"], cwd=infra, env=env)
    result = proc.run(["terraform", "validate", "-no-color"], cwd=infra, env=env)
    assert "Success! The configuration is valid." in result.stdout
