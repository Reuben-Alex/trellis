"""Pack discovery and the component catalogue."""

import os
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError

ROUTES = ("gcp-mcp", "vendor-mcp", "ge-native", "integration-connectors", "self-hosted-mcp", "none")
BUILTIN_PACKS_DIR = Path(__file__).parent / "packs"


class CatalogueError(Exception):
    pass


class Question(BaseModel):
    id: str
    text: str
    type: Literal["choice", "text", "instance"]
    options: list[str] = []
    default: str | None = None
    shared: str | None = None
    # type "instance": the answer must be the name of an instance whose catalogue id starts with this.
    instance_of: str | None = None


class Stage(BaseModel):
    value: Literal["ga", "preview", "private-preview", "unknown"]
    verified_on: date
    source_url: str


class Component(BaseModel):
    id: str
    domain: str
    title: str
    description: str
    signals: list[str] = []
    route: Literal[*ROUTES] = "none"
    stage: Stage | None = None
    questions: list[Question] = []
    # agents_cli: created by agents-cli, then `template` rendered as an overlay
    # template:   templates/<template>/ rendered per instance
    # composed:   no files of its own; rendered inside another template
    # none:       assessable only; scaffold emits a stub
    generator: Literal["agents_cli", "template", "composed", "none"] = "none"
    template: str | None = None
    manual_steps: list[str] = []
    pack: str = ""
    source_file: Path | None = None  # the YAML file this entry was loaded from


class Pack(BaseModel):
    name: str
    version: str
    domain: str
    path: Path
    components: list[Component]


class Catalogue:
    def __init__(self, packs: list[Pack]):
        self.packs = packs
        self._by_id = {c.id: c for p in packs for c in p.components}

    def get(self, component_id: str) -> Component:
        return self._by_id[component_id]

    def has(self, component_id: str) -> bool:
        return component_id in self._by_id

    def components(self) -> list[Component]:
        return list(self._by_id.values())

    def pack(self, name: str) -> Pack:
        return next(p for p in self.packs if p.name == name)

    def pack_versions(self) -> dict[str, str]:
        return {p.name: p.version for p in self.packs}


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise CatalogueError(f"{path}: invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise CatalogueError(f"{path}: expected a mapping")
    return data


def _load_component(path: Path, pack_name: str, pack_dir: Path) -> Component:
    try:
        c = Component.model_validate({**_read_yaml(path), "pack": pack_name, "source_file": path})
    except ValidationError as e:
        raise CatalogueError(f"{path}: {e}") from e
    for q in c.questions:
        if q.type == "choice" and not q.options:
            raise CatalogueError(f"{path}: choice question '{q.id}' has no options")
        if q.type == "instance" and (not q.instance_of or q.shared):
            raise CatalogueError(f"{path}: instance question '{q.id}' needs instance_of and cannot be shared")
    if c.generator == "template" and not c.template:
        raise CatalogueError(f"{path}: generator 'template' needs a template name")
    if c.template and not (pack_dir / "templates" / c.template).is_dir():
        raise CatalogueError(f"{path}: template directory '{c.template}' does not exist")
    return c


def _load_pack(pack_dir: Path) -> Pack:
    meta = _read_yaml(pack_dir / "pack.yaml")
    components = [
        _load_component(f, str(meta.get("name", "")), pack_dir)
        for f in sorted((pack_dir / "components").glob("*.yaml"))
    ]
    try:
        return Pack(**meta, path=pack_dir, components=components)
    except (ValidationError, TypeError) as e:
        raise CatalogueError(f"{pack_dir / 'pack.yaml'}: {e}") from e


def load_catalogue(extra_paths: list[Path] | None = None) -> Catalogue:
    roots = [BUILTIN_PACKS_DIR]
    roots += [Path(p) for p in os.environ.get("TRELLIS_PACKS", "").split(os.pathsep) if p]
    roots += list(extra_paths or [])

    packs: list[Pack] = []
    for root in roots:
        if not root.is_dir():
            continue
        for pack_dir in sorted(d for d in root.iterdir() if (d / "pack.yaml").is_file()):
            packs.append(_load_pack(pack_dir))

    seen: dict[str, str] = {}
    shared_options: dict[str, tuple[list[str], str]] = {}
    for pack in packs:
        for c in pack.components:
            if c.id in seen:
                raise CatalogueError(f"component id '{c.id}' is defined in both '{seen[c.id]}' and '{pack.name}'")
            seen[c.id] = pack.name
            for q in c.questions:
                if not q.shared:
                    continue
                first = shared_options.setdefault(q.shared, (q.options, c.id))
                if first[0] != q.options:
                    raise CatalogueError(
                        f"shared key '{q.shared}' has different options in '{first[1]}' and '{c.id}'"
                    )
    return Catalogue(packs)
