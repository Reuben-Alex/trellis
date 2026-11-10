import pytest
from helpers import ci, comp, manifest_with, write_pack

from trellis.catalogue import load_catalogue
from trellis.generators.agents_cli import AgentsCliGenerator

pytestmark = pytest.mark.integration


def test_real_agents_cli_generates_agent(tmp_path):
    write_pack(tmp_path / "packs", "t", [comp("t.adk-agent-runtime", generator="agents_cli")])
    cat = load_catalogue(extra_paths=[tmp_path / "packs"])
    m = manifest_with(ci("probe", "t.adk-agent-runtime"))
    out = tmp_path / "o"
    AgentsCliGenerator().generate(m.components[0], cat.get("t.adk-agent-runtime"), m, cat, out)
    agent = out / "agents" / "probe"
    assert (agent / "app" / "agent.py").exists()
    assert (agent / "pyproject.toml").exists()
    assert (agent / "deployment" / "terraform").is_dir()
    assert not (agent / ".github").exists()
