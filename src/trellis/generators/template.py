"""Renders pack template directories with Jinja2."""

import shutil
from pathlib import Path

from jinja2 import Environment, StrictUndefined, TemplateError

import trellis
from trellis.catalogue import Catalogue, Component
from trellis.generators.base import GenerationError
from trellis.manifest import ComponentInstance, Manifest

_env = Environment(undefined=StrictUndefined, keep_trailing_newline=True, trim_blocks=True, lstrip_blocks=True)


def default_context(manifest: Manifest, catalogue: Catalogue) -> dict:
    def instances_of(prefix: str) -> list[ComponentInstance]:
        return [
            c for c in manifest.components if c.catalogue_id == prefix or c.catalogue_id.startswith(prefix + ".")
        ]

    return {
        "manifest": manifest,
        "shared": manifest.shared_answers,
        "catalogue": catalogue,
        "instances_of": instances_of,
    }


def render_tree(template_dir: Path, out_dir: Path, context: dict) -> None:
    """Render template_dir into out_dir. Path segments are templates; *.j2 files are rendered, others copied."""
    root = out_dir.resolve()
    for src in sorted(p for p in template_dir.rglob("*") if p.is_file()):
        try:
            parts = [_env.from_string(part).render(context) for part in src.relative_to(template_dir).parts]
            if parts[-1].endswith(".j2"):
                parts[-1] = parts[-1][: -len(".j2")]
            dest = root.joinpath(*parts).resolve()
            if not dest.is_relative_to(root) or dest == root:
                raise GenerationError(f"template path {src.relative_to(template_dir)} renders outside the output directory")
            if src.name.endswith(".j2"):
                text = _env.from_string(src.read_text(encoding="utf-8")).render(context)
                if not text.strip():
                    continue  # a template that renders to nothing produces no file
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text, encoding="utf-8", newline="\n")
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
        except TemplateError as e:
            raise GenerationError(f"{src.relative_to(template_dir)}: {e}") from e


class TemplateGenerator:
    name = "template"

    def version(self) -> str:
        return trellis.__version__

    def generate(
        self, instance: ComponentInstance, entry: Component, manifest: Manifest, catalogue: Catalogue, out_dir: Path
    ) -> None:
        template_dir = catalogue.pack(entry.pack).path / "templates" / entry.template
        context = {
            **default_context(manifest, catalogue),
            "component": instance,
            "answers": instance.answers,
            "entry": entry,
        }
        render_tree(template_dir, out_dir, context)
