import os
import subprocess
from pathlib import Path

import pytest

# Real git runs in tests need an identity regardless of the machine's config.
for _k, _v in {
    "GIT_AUTHOR_NAME": "Trellis Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Trellis Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}.items():
    os.environ[_k] = _v

FAKE_AGENT_PY = 'from google.adk.agents import Agent\n\nMODEL = "gemini-test"\n'
FAKE_PYPROJECT = (
    '[project]\nname = "agent"\ndependencies = [\n    "google-adk[gcp,otel-gcp]>=2.12.0,<3.0.0",\n]\n'
)


@pytest.fixture
def stub_agents_cli(monkeypatch):
    """Replace the real `uvx google-agents-cli create` with a tiny fake project; other commands run for real."""
    from trellis import proc

    real_run = proc.run

    def fake(args, cwd=None, env=None):
        if args[:1] != ["uvx"]:
            return real_run(args, cwd=cwd, env=env)
        name = args[args.index("create") + 1]
        agent = Path(args[args.index("-o") + 1]) / name
        (agent / "app").mkdir(parents=True)
        (agent / "app" / "__init__.py").write_text("from .agent import app\n", encoding="utf-8")
        (agent / "app" / "agent.py").write_text(FAKE_AGENT_PY, encoding="utf-8")
        (agent / "pyproject.toml").write_text(FAKE_PYPROJECT, encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(proc, "run", fake)
