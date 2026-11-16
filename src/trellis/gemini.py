"""Gemini implementation of the LLM interface, via the company's own Google Cloud project."""

import json
import os
from pathlib import Path

from pydantic import BaseModel, ValidationError

from trellis.catalogue import Component
from trellis.llm import LLMError, MappingProposal, RequirementChange, RequirementDraft, StageReading
from trellis.manifest import Manifest, Requirement


class LLMConfigError(Exception):
    pass


class _Drafts(BaseModel):
    items: list[RequirementDraft]


class _Changes(BaseModel):
    items: list[RequirementChange]


class _Proposals(BaseModel):
    items: list[MappingProposal]


EXTRACT_PROMPT = """You are reading a Statement of Work or a supporting document for a Google Cloud consulting engagement.
List every requirement it places on the supplier.
- One atomic, testable requirement per item. Quote or closely paraphrase the document; do not add anything it does not say.
- Include non-functional requirements: regions, data residency, encryption, identity, user counts, expected load, deadlines.
- `location` is the page number or section heading where the requirement appears.
Return an empty list if the document contains no requirements."""

COMPARE_PROMPT = """A new document has arrived for an engagement that already has requirements.
Compare the requirements drafted from the new document against the existing ones and report only real differences:
- `added`: a requirement not covered by any existing one.
- `changed`: it refines or alters an existing requirement; set `replaces` to that requirement's id.
- `contradicted`: it conflicts with an existing requirement; set `replaces` to that requirement's id.
Omit drafted requirements that merely repeat an existing one. Use only ids from the existing list."""

MAP_PROMPT = """Map the requirements below to components from the catalogue below.
- Use only catalogue ids from the list. Do not invent ids. If nothing fits a requirement, leave it out.
- One proposal may cover several requirements when a single component instance satisfies them together.
- When more than one integration route is plausible for the same requirements, give each as a separate proposal
  with exactly the same `requirement_ids`.
- `instance_name`: short, lowercase letters, digits and hyphens, starting with a letter, unique across proposals.
- `rationale`: one sentence.
- `assumptions`: anything the documents do not state but this mapping relies on. Empty if none."""

STAGE_PROMPT = """Below is the text of a Google documentation page. Decide the launch stage of the named product or
feature as this page states it.
- `value`: `ga` if the page says it is generally available; `preview` if it says Preview, public preview or
  pre-GA; `private-preview` if it says private preview, allowlist-only or early access; otherwise `unknown`.
- `evidence`: the single sentence from the page that states this, copied character for character.
  Do not paraphrase, shorten or join sentences. Leave it empty when `value` is `unknown`.
- Answer `unknown` unless the page states the stage of this specific product or feature. The absence of a
  preview notice is not evidence of general availability."""

ANSWER_PROMPT = """Answer the operator's question about this engagement using only the documents and the engagement state below.
If they do not contain the answer, say so. Be brief and cite the document location where you can."""

PROSE_PROMPTS = {
    "assessment-summary": "Write a summary of at most 150 words for an assessment of this engagement: what the client wants, the proposed components, and the most serious risks. Plain prose, no headings.",
    "architecture-overview": "Write an architecture overview of at most 200 words for this engagement: how the components fit together and how data and requests flow between them. Plain prose, no headings.",
}


def _docx_text(path: Path) -> str:
    import docx
    from docx.table import Table

    lines: list[str] = []
    for block in docx.Document(str(path)).iter_inner_content():
        if isinstance(block, Table):
            lines += [" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows]
        elif block.text.strip():
            lines.append(block.text)
    return "\n".join(lines)


def _document_parts(path: Path) -> list:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from google.genai import types

        return [f"Document: {path.name}", types.Part.from_bytes(data=path.read_bytes(), mime_type="application/pdf")]
    if suffix == ".docx":
        return [f"Document: {path.name}\n{_docx_text(path)}"]
    if suffix in (".txt", ".md"):
        return [f"Document: {path.name}\n{path.read_text(encoding='utf-8', errors='replace')}"]
    raise LLMError(f"Unsupported document type '{suffix}' ({path.name}); use PDF, DOCX, TXT or MD.")


def _state(m: Manifest) -> str:
    return json.dumps(m.model_dump(mode="json", exclude={"documents", "scaffold"}), indent=1)


class GeminiLLM:
    def __init__(self, client=None, model: str | None = None):
        self.model = model or os.environ.get("TRELLIS_MODEL")
        if not self.model:
            raise LLMConfigError("set TRELLIS_MODEL to the Gemini model id to use")
        if client is None:
            project = os.environ.get("GOOGLE_CLOUD_PROJECT")
            if not project:
                raise LLMConfigError("set GOOGLE_CLOUD_PROJECT to the Google Cloud project that hosts Gemini")
            from google import genai

            client = genai.Client(
                vertexai=True, project=project, location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
            )
        self.client = client

    def _text(self, contents: list, config: dict | None = None) -> str:
        try:
            response = self.client.models.generate_content(model=self.model, contents=contents, config=config)
        except Exception as e:
            raise LLMError(f"Gemini request failed: {e}") from e
        return response.text or ""

    def _structured(self, contents: list, wrapper: type[BaseModel]) -> list:
        config = {"response_mime_type": "application/json", "response_schema": wrapper}
        error: Exception | None = None
        for _ in range(2):
            try:
                return wrapper.model_validate_json(self._text(contents, config)).items
            except ValidationError as e:
                error = e
        raise LLMError(f"Gemini returned an unusable response twice: {error}")

    def extract_requirements(self, document: Path) -> list[RequirementDraft]:
        return self._structured([EXTRACT_PROMPT, *_document_parts(document)], _Drafts)

    def compare_requirements(
        self, existing: list[Requirement], drafts: list[RequirementDraft]
    ) -> list[RequirementChange]:
        existing_text = "\n".join(f"{r.id}: {r.text}" for r in existing)
        drafted = "\n".join(f"- {d.text} ({d.location})" for d in drafts)
        return self._structured(
            [COMPARE_PROMPT, f"Existing requirements:\n{existing_text}", f"Drafted from the new document:\n{drafted}"],
            _Changes,
        )

    def map_requirements(self, requirements: list[Requirement], components: list[Component]) -> list[MappingProposal]:
        reqs = "\n".join(f"{r.id}: {r.text}" for r in requirements)
        catalogue = "\n".join(
            f"- {c.id} | {c.title} | route: {c.route} | {c.description} | signals: {', '.join(c.signals)}"
            for c in components
        )
        return self._structured([MAP_PROMPT, f"Requirements:\n{reqs}", f"Catalogue:\n{catalogue}"], _Proposals)

    def answer_question(self, question: str, manifest: Manifest, documents: list[Path]) -> str:
        contents: list = [ANSWER_PROMPT, f"Question: {question}", f"Engagement state:\n{_state(manifest)}"]
        for path in documents:
            if path.is_file():
                contents += _document_parts(path)
        return self._text(contents).strip()

    def draft_prose(self, section: str, manifest: Manifest) -> str:
        prompt = PROSE_PROMPTS.get(section, f"Write a short '{section}' section for this engagement. Plain prose.")
        return self._text([prompt, f"Engagement state:\n{_state(manifest)}"]).strip()

    def read_stage(self, title: str, description: str, page_text: str) -> StageReading:
        config = {"response_mime_type": "application/json", "response_schema": StageReading}
        contents = [STAGE_PROMPT, f"Product or feature: {title}. {description}", f"Page text:\n{page_text}"]
        error: Exception | None = None
        for _ in range(2):
            try:
                return StageReading.model_validate_json(self._text(contents, config))
            except ValidationError as e:
                error = e
        raise LLMError(f"Gemini returned an unusable response twice: {error}")
