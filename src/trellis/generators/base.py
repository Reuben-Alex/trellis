"""Generator interface and assembly of a full scaffold tree."""

import shutil
import tempfile
from pathlib import Path
from typing import Protocol

import yaml

from trellis import docs
from trellis.catalogue import Catalogue, Component
from trellis.manifest import ComponentInstance, Manifest


class GenerationError(Exception):
    pass


class Generator(Protocol):
    name: str

    def version(self) -> str: ...

    def generate(
        self, instance: ComponentInstance, entry: Component, manifest: Manifest, catalogue: Catalogue, out_dir: Path
    ) -> None: ...


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _stub(instance: ComponentInstance, entry: Component) -> str:
    answers = "".join(f"- {k}: {v}\n" for k, v in instance.answers.items()) or "- none recorded\n"
    return (
        f"# {instance.instance_name}: {entry.title}\n\n{entry.description}\n\n"
        f"No template exists for this component yet. Build it by hand.\n\n## Answers\n\n{answers}"
    )


def _generate_into(
    manifest: Manifest, catalogue: Catalogue, tmp: Path, generators: dict[str, Generator], overview: str
) -> dict[str, str]:
    from trellis.generators.template import default_context, render_tree

    used: dict[str, str] = {}
    packs_used: list[str] = []
    for instance in manifest.components:
        try:
            if not catalogue.has(instance.catalogue_id):
                raise GenerationError(f"'{instance.catalogue_id}' is not in the catalogue")
            entry = catalogue.get(instance.catalogue_id)
            if entry.pack not in packs_used:
                packs_used.append(entry.pack)
            if entry.generator in ("agents_cli", "template"):
                if entry.generator not in generators:
                    raise GenerationError(f"no '{entry.generator}' generator is available")
                gen = generators[entry.generator]
                gen.generate(instance, entry, manifest, catalogue, tmp)
                used[gen.name] = gen.version()
            elif entry.generator == "none":
                _write(tmp / "docs" / "stubs" / f"{instance.instance_name}.md", _stub(instance, entry))
        except Exception as e:
            raise GenerationError(f"Generating '{instance.instance_name}' failed: {e}") from e

    for name in packs_used:
        pack = catalogue.pack(name)
        repo_template = pack.path / "templates" / "_repo"
        if repo_template.is_dir():
            try:
                render_tree(repo_template, tmp, {**default_context(manifest, catalogue), "pack": pack})
            except Exception as e:
                raise GenerationError(f"Rendering the '{name}' repo template failed: {e}") from e

    _write(tmp / "docs" / "architecture.md", docs.render_architecture(manifest, catalogue, overview))
    _write(tmp / "docs" / "assumptions.md", docs.render_assumptions(manifest))
    _write(tmp / "docs" / "traceability.md", docs.render_traceability(manifest, catalogue))
    _write(
        tmp / ".trellis" / "scaffold.yaml",
        yaml.safe_dump(
            {
                "pack_versions": catalogue.pack_versions(),
                "generator_versions": used,
                "snapshot": manifest.snapshot().model_dump(mode="json"),
            },
            sort_keys=False,
        ),
    )
    return used


def generate_all(
    manifest: Manifest,
    catalogue: Catalogue,
    out_dir: Path,
    generators: dict[str, Generator],
    overview: str = "",
) -> dict[str, str]:
    """Generate the whole scaffold into out_dir. On any failure out_dir is left exactly as it was."""
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=out_dir.parent, prefix=".trellis-gen-"))
    try:
        used = _generate_into(manifest, catalogue, tmp, generators, overview)
        shutil.copytree(tmp, out_dir, dirs_exist_ok=True)
        return used
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
