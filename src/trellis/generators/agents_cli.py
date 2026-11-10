"""Creates ADK agent projects with Google's agents-cli, then applies the pack's overlay template."""

import re
import shutil
import subprocess
from pathlib import Path

from trellis import proc
from trellis.catalogue import Catalogue, Component
from trellis.generators.base import GenerationError
from trellis.generators.template import default_context, render_tree
from trellis.manifest import ComponentInstance, Manifest

AGENTS_CLI_VERSION = "1.13.0"
AGENTS_CLI = ["uvx", f"google-agents-cli@{AGENTS_CLI_VERSION}"]
# Keyed by the last segment of the catalogue id.
DEPLOYMENT_TARGETS = {"adk-agent-runtime": "agent_runtime", "adk-agent-cloud-run": "cloud_run"}
DEFAULT_REGION = "us-central1"
MCP_ROUTES = ("gcp-mcp", "vendor-mcp", "self-hosted-mcp")


class AgentsCliGenerator:
    name = "agents_cli"

    def version(self) -> str:
        return AGENTS_CLI_VERSION

    def generate(
        self, instance: ComponentInstance, entry: Component, manifest: Manifest, catalogue: Catalogue, out_dir: Path
    ) -> None:
        target = DEPLOYMENT_TARGETS.get(entry.id.rsplit(".", 1)[-1])
        if target is None:
            raise GenerationError(f"no agents-cli deployment target is known for '{entry.id}'")
        agents_dir = out_dir / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        args = AGENTS_CLI + [
            "create", instance.instance_name, "-y", "-s",
            "-d", target,
            "--cicd-runner", "skip",
            "--region", instance.answers.get("region") or DEFAULT_REGION,
            "-o", str(agents_dir),
        ]  # fmt: skip
        try:
            result = proc.run(args, env={"AGENTS_CLI_TELEMETRY": "0"})
        except subprocess.CalledProcessError as e:
            raise GenerationError(f"agents-cli failed: {(e.stderr or e.stdout or '').strip()[-2000:]}") from e
        except FileNotFoundError as e:
            raise GenerationError("uvx was not found; install uv to generate agent projects") from e

        agent_dir = agents_dir / instance.instance_name
        agent_py = agent_dir / "app" / "agent.py"
        if not agent_py.is_file():
            raise GenerationError(f"agents-cli did not create {agent_py}: {(result.stderr or '').strip()[-2000:]}")
        # Workflows only run from the repo root; Trellis emits those itself.
        shutil.rmtree(agent_dir / ".github", ignore_errors=True)

        model = re.search(r'^MODEL = "([^"]+)"', agent_py.read_text(encoding="utf-8"), re.MULTILINE)
        if model is None:
            raise GenerationError(f'could not find the MODEL = "..." line in {agent_py}')

        # Components that name this agent and reach a system through an integration route.
        tools = [
            c
            for c in manifest.components
            if c.answers.get("agent") == instance.instance_name
            and catalogue.has(c.catalogue_id)
            and catalogue.get(c.catalogue_id).route != "none"
        ]
        mcp_tools = [t for t in tools if catalogue.get(t.catalogue_id).route in MCP_ROUTES]
        if mcp_tools:
            # agents-cli does not install ADK's MCP support by default.
            pyproject = agent_dir / "pyproject.toml"
            text = pyproject.read_text(encoding="utf-8") if pyproject.is_file() else ""
            if '"google-adk[' not in text:
                raise GenerationError(f"could not find the google-adk dependency in {pyproject} to add MCP support")
            if '"google-adk[mcp,' not in text:
                pyproject.write_text(text.replace('"google-adk[', '"google-adk[mcp,', 1), encoding="utf-8", newline="\n")

        if entry.template:
            context = {
                **default_context(manifest, catalogue),
                "component": instance,
                "answers": instance.answers,
                "entry": entry,
                "agent_model": model.group(1),
                "agent_name": instance.instance_name.replace("-", "_"),
                "tools": tools,
                "mcp_tools": mcp_tools,
            }
            render_tree(catalogue.pack(entry.pack).path / "templates" / entry.template, out_dir, context)
