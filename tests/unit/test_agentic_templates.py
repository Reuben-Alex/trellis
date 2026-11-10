import pytest
import yaml
from helpers import ci, manifest_with

from trellis.catalogue import load_catalogue
from trellis.generators.agents_cli import AgentsCliGenerator
from trellis.generators.base import GenerationError, generate_all
from trellis.generators.template import TemplateGenerator

A = "agentic."
GENS = {"template": TemplateGenerator(), "agents_cli": AgentsCliGenerator()}
PACK_VENDORED = "infra/ge-agent-platform"


def full_manifest(purpose="Answer IT questions for employees"):
    return manifest_with(
        ci("helpdesk", A + "adk-agent-runtime", purpose=purpose, region="europe-west1", google_search_grounding="no", expected_qpm="10"),
        ci("bq", A + "tool.gcp-mcp.bigquery", agent="helpdesk", mcp_url="https://bigquery.googleapis.com/mcp"),
        ci("jira-tool", A + "tool.vendor-mcp.atlassian", agent="helpdesk", mcp_url="https://mcp.atlassian.com/v2/mcp"),
        ci("files", A + "tool.gcp-mcp.cloud-storage", agent="helpdesk", mcp_url=""),
        ci("ge", A + "ge-app"),
        ci("sp", A + "ge-connector.sharepoint", mode="ingestion", actions="no"),
        ci("wiki", A + "ge-connector.confluence-cloud", mode="federated", actions="yes"),
        ci("reg", A + "ge-agent-registration", agent="helpdesk", user_oauth="no"),
        ci("db", A + "tool.mcp-toolbox", agent="helpdesk", mcp_url="", database="cloud-sql-postgres"),
        shared={"ge.location": "eu", "identity.idp": "entra", "ge.edition": "plus"},
    )


@pytest.fixture
def out(tmp_path, stub_agents_cli):
    target = tmp_path / "repo"
    generate_all(full_manifest(), load_catalogue(), target, GENS)
    return target


def read(path):
    return path.read_text(encoding="utf-8")


def test_overlay_agent_compiles_and_wires_tools(out):
    tools = read(out / "agents/helpdesk/app/trellis_tools.py")
    compile(tools, "trellis_tools.py", "exec")
    assert "from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams" in tools
    assert '"https://bigquery.googleapis.com/mcp"' in tools and '"https://mcp.atlassian.com/v2/mcp"' in tools
    assert tools.count("McpToolset(") == 4
    assert tools.count("configure OAuth") == 1
    assert tools.count('"REPLACE_ME"') == 2
    agent = read(out / "agents/helpdesk/app/agent.py")
    compile(agent, "agent.py", "exec")
    assert 'MODEL = "gemini-test"' in agent and 'name="helpdesk"' in agent
    assert "tools=TRELLIS_TOOLS" in agent and "before_model_callback=check_prompt" in agent
    assert "Answer IT questions for employees" in agent
    compile(read(out / "agents/helpdesk/app/trellis_guard.py"), "trellis_guard.py", "exec")


def test_agent_with_tools_gets_mcp_dependency(out):
    assert '"google-adk[mcp,gcp,otel-gcp]>=2.12.0,<3.0.0"' in read(out / "agents/helpdesk/pyproject.toml")


def test_agent_without_tools_has_empty_tool_list_and_untouched_pyproject(tmp_path, stub_agents_cli):
    m = manifest_with(ci("solo", A + "adk-agent-cloud-run", purpose="Standalone", google_search_grounding="yes"))
    generate_all(m, load_catalogue(), tmp_path / "repo", GENS)
    tools = read(tmp_path / "repo/agents/solo/app/trellis_tools.py")
    compile(tools, "trellis_tools.py", "exec")
    assert "McpToolset(" not in tools and "TRELLIS_TOOLS" in tools
    assert "[mcp," not in read(tmp_path / "repo/agents/solo/pyproject.toml")
    agent = read(tmp_path / "repo/agents/solo/app/agent.py")
    compile(agent, "agent.py", "exec")
    assert "AgentTool" in agent


def test_purpose_with_quotes_does_not_break_agent_py(tmp_path, stub_agents_cli):
    m = manifest_with(ci("helpdesk", A + "adk-agent-runtime", purpose='Answer "IT" questions\nfast \\ now'))
    generate_all(m, load_catalogue(), tmp_path / "repo", GENS)
    source = read(tmp_path / "repo/agents/helpdesk/app/agent.py")
    compile(source, "agent.py", "exec")
    assert '\\"IT\\"' in source


def test_tfvars_lists_app_and_connectors(out):
    tfvars = read(out / PACK_VENDORED / "1-apps/trellis.auto.tfvars")
    assert 'location = "eu"' in tfvars
    assert '"ge" = {' in tfvars
    assert 'data_source             = "sharepoint"' in tfvars and '["DATA_INGESTION"]' in tfvars
    assert 'data_source             = "confluence"' in tfvars and '["FEDERATED"]' in tfvars
    assert tfvars.count('app_ids                 = ["ge"]') == 2
    assert "REPLACE_ME" in tfvars and "trellis: manual" in tfvars
    assert tfvars.count("{") == tfvars.count("}") and tfvars.count("[") == tfvars.count("]")


def test_tfvars_with_unsupported_location_is_marked(tmp_path, stub_agents_cli):
    m = manifest_with(ci("ge", A + "ge-app"), shared={"ge.location": "other"})
    generate_all(m, load_catalogue(), tmp_path / "repo", GENS)
    assert 'location = "REPLACE_ME"' in read(tmp_path / "repo" / PACK_VENDORED / "1-apps/trellis.auto.tfvars")


def test_register_script_has_one_call_per_registration(out):
    script = read(out / "scripts/register_agents.sh")
    assert script.startswith("#!/usr/bin/env bash")
    assert "set -euo pipefail" in script
    assert script.count("publish gemini") == 1
    assert "google-agents-cli@1.13.0" in script and "AGENT_RUNTIME_ID_HELPDESK" in script
    assert "\r" not in script


def test_workflows_reference_agent_directories(out):
    checks = yaml.safe_load(read(out / ".github/workflows/checks.yaml"))
    assert checks["jobs"]["agents"]["strategy"]["matrix"]["agent"] == ["helpdesk"]
    assert "agents/${{ matrix.agent }}" in read(out / ".github/workflows/checks.yaml")
    deploy = yaml.safe_load(read(out / ".github/workflows/deploy.yaml"))
    trigger = deploy.get("on", deploy.get(True))
    assert trigger["workflow_dispatch"]["inputs"]["agent"]["options"] == ["helpdesk"]


def test_no_agents_renders_valid_workflows(tmp_path, stub_agents_cli):
    m = manifest_with(ci("ge", A + "ge-app"), ci("sp", A + "ge-connector.sharepoint", mode="federated", actions="no"), shared={"ge.location": "us"})
    generate_all(m, load_catalogue(), tmp_path / "repo", GENS)
    checks = yaml.safe_load(read(tmp_path / "repo/.github/workflows/checks.yaml"))
    assert "agents" not in checks["jobs"] and checks["jobs"]
    assert not (tmp_path / "repo/.github/workflows/deploy.yaml").exists() or yaml.safe_load(
        read(tmp_path / "repo/.github/workflows/deploy.yaml")
    )
    assert "publish gemini" not in read(tmp_path / "repo/scripts/register_agents.sh")


def test_vendored_tree_copied_verbatim_with_notice(out):
    pack = load_catalogue().pack("agentic").path / "templates/_repo" / PACK_VENDORED
    for rel in ("1-apps/main.tf", "1-apps/variables.tf", "0-prereqs/main.tf"):
        assert (out / PACK_VENDORED / rel).read_bytes() == (pack / rel).read_bytes()
    notice = read(out / PACK_VENDORED / "VENDORED.md")
    assert "4c94dbfd92498ed380eb554e46fd0ad3db8cedf7" in notice and "Apache" in notice
    assert "Apache License" in read(out / PACK_VENDORED / "LICENSE")
    assert not list((pack).rglob(".terraform"))


def test_infra_readme_has_import_command(out):
    readme = read(out / "infra/README.md")
    assert "terraform import 'google_discovery_engine_assistant.default[\"ge\"]'" in readme
    assert "locations/eu/collections/default_collection/engines/ge/assistants/default_assistant" in readme


def test_root_readme_and_toolbox(out):
    readme = read(out / "README.md")
    assert "core.longpaths" in readme and "agents/helpdesk" in readme
    toolbox = yaml.safe_load(read(out / "connectors/db/tools.yaml"))
    assert toolbox["sources"]["db"]["kind"] == "cloud-sql-postgres"
    assert "Cloud Run" in read(out / "connectors/db/README.md")


def test_missing_adk_dependency_line_fails_clearly(tmp_path, monkeypatch, stub_agents_cli):
    import conftest

    monkeypatch.setattr(conftest, "FAKE_PYPROJECT", '[project]\nname = "agent"\ndependencies = []\n')
    m = manifest_with(ci("helpdesk", A + "adk-agent-runtime", purpose="x"), ci("bq", A + "tool.gcp-mcp.bigquery", agent="helpdesk"))
    with pytest.raises(GenerationError, match="google-adk"):
        generate_all(m, load_catalogue(), tmp_path / "repo", GENS)
