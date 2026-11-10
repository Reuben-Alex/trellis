"""Engagement manifest: the single source of truth for one engagement."""

import hashlib
import json
import os
import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError

SCHEMA_VERSION = 1
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


class ManifestError(Exception):
    pass


class Document(BaseModel):
    id: str
    filename: str
    sha256: str
    added: date


class Source(BaseModel):
    document_id: str
    location: str


class Requirement(BaseModel):
    id: str
    text: str
    source: Source
    status: Literal["active", "superseded", "withdrawn"] = "active"
    superseded_by: str | None = None


class ComponentInstance(BaseModel):
    catalogue_id: str
    instance_name: str
    answers: dict[str, str] = {}
    requirement_ids: list[str] = []


class Assumption(BaseModel):
    id: str
    statement: str
    status: Literal["open", "confirmed", "rejected"] = "open"
    blocking: bool = True
    confirmed_by: str | None = None
    confirmed_on: date | None = None
    related_ids: list[str] = []


class Risk(BaseModel):
    rule_id: str
    severity: Literal["blocker", "high", "medium", "info"]
    message: str
    evidence: str
    source_url: str | None = None
    acknowledged: bool = False


class Decision(BaseModel):
    id: str
    topic: str
    choice: str
    rationale: str
    decided_on: date


class Snapshot(BaseModel):
    components: list[ComponentInstance] = []
    shared_answers: dict[str, str] = {}
    # Digest of requirements, assumptions and decisions: the inputs to the generated docs.
    content_hash: str = ""


class ScaffoldState(BaseModel):
    repo_path: str
    generated_on: date
    pack_versions: dict[str, str]
    generator_versions: dict[str, str]
    snapshot: Snapshot
    overview: str = ""


class Manifest(BaseModel):
    schema_version: int = SCHEMA_VERSION
    client: str
    engagement: str
    created: date
    updated: date
    documents: list[Document] = []
    requirements: list[Requirement] = []
    components: list[ComponentInstance] = []
    assumptions: list[Assumption] = []
    risks: list[Risk] = []
    decisions: list[Decision] = []
    shared_answers: dict[str, str] = {}
    scaffold: ScaffoldState | None = None

    def component(self, instance_name: str) -> ComponentInstance | None:
        return next((c for c in self.components if c.instance_name == instance_name), None)

    def active_requirements(self) -> list[Requirement]:
        return [r for r in self.requirements if r.status == "active"]

    def snapshot(self) -> Snapshot:
        return Snapshot(
            components=[c.model_copy(deep=True) for c in self.components],
            shared_answers=dict(self.shared_answers),
            content_hash=self._content_hash(),
        )

    def _content_hash(self) -> str:
        payload = self.model_dump(mode="json", include={"requirements", "assumptions", "decisions"})
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class ComponentDiff(BaseModel):
    added: list[str]
    removed: list[str]
    changed: list[str]
    shared_changed: bool
    docs_changed: bool = False

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed or self.shared_changed or self.docs_changed)


def load(path: Path) -> Manifest:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ManifestError(f"{path} is not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ManifestError(f"{path} does not contain a manifest")
    version = data.get("schema_version", SCHEMA_VERSION)
    if isinstance(version, int) and version > SCHEMA_VERSION:
        raise ManifestError(
            f"{path} has schema_version {version}; this Trellis understands up to {SCHEMA_VERSION}. Upgrade Trellis."
        )
    try:
        return Manifest.model_validate(data)
    except ValidationError as e:
        raise ManifestError(f"{path} is not a valid manifest: {e}") from e


def save(manifest: Manifest, path: Path, today: date) -> None:
    manifest.updated = today
    text = yaml.safe_dump(manifest.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def next_id(prefix: str, existing: Iterable[str]) -> str:
    numbers = [int(m.group(1)) for i in existing if (m := re.fullmatch(rf"{re.escape(prefix)}-(\d+)", i))]
    return f"{prefix}-{max(numbers, default=0) + 1:03d}"


def add_requirement(m: Manifest, text: str, source: Source) -> Requirement:
    req = Requirement(id=next_id("R", (r.id for r in m.requirements)), text=text, source=source)
    m.requirements.append(req)
    return req


def supersede_requirement(m: Manifest, old_id: str, text: str, source: Source) -> Requirement:
    old = next(r for r in m.requirements if r.id == old_id)
    new = add_requirement(m, text, source)
    old.status = "superseded"
    old.superseded_by = new.id
    return new


def diff_snapshots(old: Snapshot, new: Snapshot) -> ComponentDiff:
    before = {c.instance_name: c for c in old.components}
    after = {c.instance_name: c for c in new.components}
    return ComponentDiff(
        added=[n for n in after if n not in before],
        removed=[n for n in before if n not in after],
        changed=[
            n
            for n in after
            if n in before
            and (after[n].catalogue_id, after[n].answers) != (before[n].catalogue_id, before[n].answers)
        ],
        shared_changed=old.shared_answers != new.shared_answers,
        docs_changed=old.content_hash != new.content_hash,
    )
