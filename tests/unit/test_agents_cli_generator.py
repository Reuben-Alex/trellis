import subprocess
from pathlib import Path

import pytest
from helpers import ci, comp, manifest_with, write_pack

from trellis import proc
from trellis.catalogue import load_catalogue
from trellis.generators.agents_cli import AgentsCliGenerator
from trellis.generators.base import GenerationError


@pytest.fixture
def cat(tmp_path):
    root = tmp_path / "packs"
    write_pack(
        root,
        "t",
        [
            comp("t.adk-agent-runtime", generator="agents_cli", template="overlay"),
            comp("t.adk-agent-cloud-run", generator="agents_cli"),
            comp("t.tool", generator="composed", route="gcp-mcp"),
            comp("t.other", generator="agents_cli"),
        ],
        templates=["overlay"],
    )
    overlay = root / "t/templates/overlay/agents/{{ component.instance_name }}/app"
    overlay.mkdir(parents=True)
    (overlay / "info.txt.j2").write_text(
        "{{ agent_model }}|{{ agent_name }}|{% for t in tools %}{{ t.instance_name }},{% endfor %}", encoding="utf-8"
    )
    return load_catalogue(extra_paths=[root])


@pytest.fixture
def calls(monkeypatch):
    recorded = []

    def fake(args, cwd=None, env=None, agent_py='MODEL = "m-1"\n'):
        recorded.append({"args": args, "env": env})
        name = args[args.index("create") + 1]
        out = Path(args[args.index("-o") + 1])
        if fake.agent_py is not None:
            (out / name / "app").mkdir(parents=True)
            (out / name / "app" / "agent.py").write_text(fake.agent_py, encoding="utf-8")
            (out / name / "pyproject.toml").write_text('dependencies = ["google-adk[gcp]>=2.12.0,<3.0.0"]\n', encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    fake.agent_py = 'import x\n\nMODEL = "m-1"\n'
    monkeypatch.setattr(proc, "run", fake)
    recorded.append(fake)
    return recorded


def gen(cat, m, name, out):
    inst = m.component(name)
    AgentsCliGenerator().generate(inst, cat.get(inst.catalogue_id), m, cat, out)


def test_command_line_and_env(cat, calls, tmp_path):
    m = manifest_with(ci("help-desk", "t.adk-agent-runtime", region="europe-west1"))
    gen(cat, m, "help-desk", tmp_path / "out")
    args = calls[1]["args"]
    assert args[:4] == ["uvx", "google-agents-cli@1.13.0", "create", "help-desk"]
    assert args[args.index("-d") + 1] == "agent_runtime"
    assert args[args.index("--cicd-runner") + 1] == "skip"
    assert args[args.index("--region") + 1] == "europe-west1"
    assert Path(args[args.index("-o") + 1]) == tmp_path / "out" / "agents"
    assert "-y" in args and "-s" in args
    assert calls[1]["env"]["AGENTS_CLI_TELEMETRY"] == "0"


def test_cloud_run_target_and_default_region(cat, calls, tmp_path):
    m = manifest_with(ci("web", "t.adk-agent-cloud-run"))
    gen(cat, m, "web", tmp_path / "out")
    args = calls[1]["args"]
    assert args[args.index("-d") + 1] == "cloud_run"
    assert args[args.index("--region") + 1] == "us-central1"


def test_overlay_gets_model_name_and_tools(cat, calls, tmp_path):
    m = manifest_with(
        ci("help-desk", "t.adk-agent-runtime"),
        ci("bq", "t.tool", agent="help-desk"),
        ci("other-tool", "t.tool", agent="someone-else"),
    )
    gen(cat, m, "help-desk", tmp_path / "out")
    assert (tmp_path / "out/agents/help-desk/app/info.txt").read_text(encoding="utf-8") == "m-1|help_desk|bq,"
    pyproject = (tmp_path / "out/agents/help-desk/pyproject.toml").read_text(encoding="utf-8")
    assert pyproject == 'dependencies = ["google-adk[mcp,gcp]>=2.12.0,<3.0.0"]\n'


def test_nested_github_dir_removed(cat, calls, tmp_path, monkeypatch):
    m = manifest_with(ci("web", "t.adk-agent-cloud-run"))
    (tmp_path / "out/agents/web/.github/workflows").mkdir(parents=True)
    calls[0].agent_py = None
    (tmp_path / "out/agents/web/app").mkdir()
    (tmp_path / "out/agents/web/app/agent.py").write_text('MODEL = "m"\n', encoding="utf-8")
    gen(cat, m, "web", tmp_path / "out")
    assert not (tmp_path / "out/agents/web/.github").exists()


def test_unknown_component_has_no_target(cat, calls, tmp_path):
    m = manifest_with(ci("x", "t.other"))
    with pytest.raises(GenerationError, match="deployment target"):
        gen(cat, m, "x", tmp_path / "out")
    assert len(calls) == 1


def test_missing_agent_py_raises(cat, calls, tmp_path):
    calls[0].agent_py = None
    with pytest.raises(GenerationError, match="agent.py"):
        gen(cat, manifest_with(ci("web", "t.adk-agent-cloud-run")), "web", tmp_path / "out")


def test_missing_model_line_raises(cat, calls, tmp_path):
    calls[0].agent_py = "print('no model')\n"
    with pytest.raises(GenerationError, match="MODEL"):
        gen(cat, manifest_with(ci("web", "t.adk-agent-cloud-run")), "web", tmp_path / "out")


def test_process_failure_becomes_generation_error(cat, tmp_path, monkeypatch):
    def boom(args, cwd=None, env=None):
        raise subprocess.CalledProcessError(1, args, output="", stderr="template not found")

    monkeypatch.setattr(proc, "run", boom)
    with pytest.raises(GenerationError, match="template not found"):
        gen(cat, manifest_with(ci("web", "t.adk-agent-cloud-run")), "web", tmp_path / "out")


def test_missing_uvx_becomes_generation_error(cat, tmp_path, monkeypatch):
    def boom(args, cwd=None, env=None):
        raise FileNotFoundError("uvx")

    monkeypatch.setattr(proc, "run", boom)
    with pytest.raises(GenerationError, match="uvx"):
        gen(cat, manifest_with(ci("web", "t.adk-agent-cloud-run")), "web", tmp_path / "out")
