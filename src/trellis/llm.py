"""The narrow interface Trellis uses to talk to a language model, plus a fake for tests."""

from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from trellis.catalogue import Component
from trellis.manifest import Manifest, Requirement


class LLMError(Exception):
    pass


class RequirementDraft(BaseModel):
    text: str
    location: str


class RequirementChange(BaseModel):
    kind: Literal["added", "changed", "contradicted"]
    text: str
    location: str
    replaces: str | None = None


class MappingProposal(BaseModel):
    requirement_ids: list[str]
    catalogue_id: str
    instance_name: str
    rationale: str
    assumptions: list[str] = []


@runtime_checkable
class LLM(Protocol):
    def extract_requirements(self, document: Path) -> list[RequirementDraft]: ...

    def compare_requirements(
        self, existing: list[Requirement], drafts: list[RequirementDraft]
    ) -> list[RequirementChange]: ...

    def map_requirements(
        self, requirements: list[Requirement], components: list[Component]
    ) -> list[MappingProposal]: ...

    def answer_question(self, question: str, manifest: Manifest, documents: list[Path]) -> str: ...

    def draft_prose(self, section: str, manifest: Manifest) -> str: ...


class FakeLLM:
    def __init__(
        self,
        extractions: dict[str, list[RequirementDraft]] | None = None,
        changes: list[RequirementChange] | None = None,
        mappings: list[MappingProposal] | None = None,
        answer: str = "fake answer",
        prose: str = "fake prose",
    ):
        self.extractions = extractions or {}
        self.changes = changes or []
        self.mappings = mappings or []
        self.answer = answer
        self.prose = prose
        self.calls: list[str] = []

    def extract_requirements(self, document: Path) -> list[RequirementDraft]:
        self.calls.append("extract_requirements")
        return list(self.extractions.get(document.name, []))

    def compare_requirements(self, existing, drafts) -> list[RequirementChange]:
        self.calls.append("compare_requirements")
        return list(self.changes)

    def map_requirements(self, requirements, components) -> list[MappingProposal]:
        self.calls.append("map_requirements")
        return list(self.mappings)

    def answer_question(self, question, manifest, documents) -> str:
        self.calls.append("answer_question")
        return self.answer

    def draft_prose(self, section, manifest) -> str:
        self.calls.append("draft_prose")
        return f"{self.prose} [{section}]"
