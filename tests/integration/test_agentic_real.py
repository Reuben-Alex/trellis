"""End-to-end checks of the agentic pack against the real tools. Needs network; terraform is optional."""

import shutil

import pytest
from helpers import ci, manifest_with

from trellis import proc
from trellis.catalogue import load_catalogue
from trellis.generators.agents_cli import AgentsCliGenerator
from trellis.generators.base import generate_all
from trellis.generators.template import TemplateGenerator

pytestmark = pytest.mark.integration
A = "agentic."


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    out = tmp_path_factory.mktemp("agentic") / "r"
    m = manifest_with(
        ci("helpdesk", A + "adk-agent-runtime", purpose='Answer "IT" questions', region="europe-west1", google_search_grounding="no"),
        ci("bq", A + "tool.gcp-mcp.bigquery", agent="helpdesk", mcp_url="https://bigquery.googleapis.com/mcp"),
        ci("jira-tool", A + "tool.vendor-mcp.atlassian", agent="helpdesk", mcp_url="https://mcp.atlassian.com/v2/mcp"),
        ci("ge", A + "ge-app"),
        ci("sp", A + "ge-connector.sharepoint", mode="ingestion", actions="no"),
        ci("wiki", A + "ge-connector.confluence-cloud", mode="federated", actions="yes"),
        ci("drive", A + "ge-connector.drive"),
        ci("reg", A + "ge-agent-registration", agent="helpdesk", user_oauth="no"),
        shared={"ge.location": "eu", "identity.idp": "entra"},
    )
    generate_all(m, load_catalogue(), out, {"template": TemplateGenerator(), "agents_cli": AgentsCliGenerator()})
    return out


def test_generated_agent_imports_with_its_own_dependencies(repo):
    agent = repo / "agents" / "helpdesk"
    proc.run(["uv", "sync", "-q"], cwd=agent)
    result = proc.run(
        ["uv", "run", "python", "-c", "from app.agent import root_agent; print(root_agent.name, len(root_agent.tools))"],
        cwd=agent,
        env={"GOOGLE_CLOUD_PROJECT": "placeholder", "GOOGLE_CLOUD_LOCATION": "global", "GOOGLE_GENAI_USE_VERTEXAI": "True"},
    )
    assert result.stdout.strip().splitlines()[-1] == "helpdesk 2"


@pytest.mark.skipif(shutil.which("terraform") is None, reason="terraform is not on PATH")
def test_generated_infra_validates(repo):
    apps = repo / "infra" / "ge-agent-platform" / "1-apps"
    proc.run(["terraform", "init", "-backend=false", "-input=false"], cwd=apps)
    result = proc.run(["terraform", "validate", "-no-color"], cwd=apps)
    assert "Success! The configuration is valid." in result.stdout
    # `validate` ignores variable values; `console` loads trellis.auto.tfvars and type-checks it.
    (apps / "probe.txt").write_text(
        'join(" ", [join(",", [for k, v in var.gemini_enterprise_data_connectors : "${k}=${v.data_source}:${v.connector_modes[0]}"]),'
        ' join(",", keys(var.gemini_enterprise_apps)), var.location])\n',
        encoding="utf-8",
    )
    import subprocess

    with (apps / "probe.txt").open() as stdin:
        console = subprocess.run(
            ["terraform", "console", "-var", "project_id=p", "-var", "number=1"],
            cwd=apps, stdin=stdin, capture_output=True, text=True,
        )  # fmt: skip
    assert console.returncode == 0, console.stderr
    assert console.stdout.strip() == (
        '"drive=google_drive:DATA_INGESTION,sp=sharepoint:DATA_INGESTION,wiki=confluence:FEDERATED ge eu"'
    )
