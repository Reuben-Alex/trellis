"""Single entry point for subprocess calls (git, uvx)."""

import os
import subprocess
from pathlib import Path

# Windows: Terraform module and agents-cli checkouts exceed MAX_PATH without this.
_GIT_LONGPATHS = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.longpaths",
    "GIT_CONFIG_VALUE_0": "true",
}


def run(
    args: list[str], cwd: Path | None = None, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    full_env = {**os.environ, **_GIT_LONGPATHS, **(env or {})}
    return subprocess.run(
        args,
        cwd=cwd,
        env=full_env,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
