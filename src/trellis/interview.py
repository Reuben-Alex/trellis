"""Interview logic: which question comes next, and how answers and mappings enter the manifest."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from trellis.catalogue import Catalogue, Question
from trellis.llm import MappingProposal
from trellis.manifest import (
    NAME_RE,
    Assumption,
    ComponentInstance,
    Decision,
    Manifest,
    Requirement,
    next_id,
)

ROUTE_ORDER = ["gcp-mcp", "vendor-mcp", "ge-native", "integration-connectors", "self-hosted-mcp", "none"]


class InterviewError(Exception):
    pass


@dataclass
class PendingQuestion:
    instance: ComponentInstance
    question: Question

    @property
    def is_shared(self) -> bool:
        return self.question.shared is not None


def pending_questions(m: Manifest, cat: Catalogue) -> list[PendingQuestion]:
    pending: list[PendingQuestion] = []
    asked_shared = set(m.shared_answers)
    for instance in m.components:
        if not cat.has(instance.catalogue_id):
            continue
        for q in cat.get(instance.catalogue_id).questions:
            if q.shared:
                if q.shared in asked_shared:
                    continue
                asked_shared.add(q.shared)
            elif q.id in instance.answers:
                continue
            pending.append(PendingQuestion(instance, q))
    return pending


def instance_candidates(m: Manifest, pq: PendingQuestion) -> list[str]:
    """Instance names a question of type "instance" may be answered with."""
    prefix = pq.question.instance_of or ""
    return [
        c.instance_name
        for c in m.components
        if c.catalogue_id.startswith(prefix) and c.instance_name != pq.instance.instance_name
    ]


def apply_answer(m: Manifest, pq: PendingQuestion, value: str) -> None:
    q = pq.question
    value = value.strip()
    if not value and q.default is not None:
        value = q.default
    if q.type == "choice" and value not in q.options:
        raise InterviewError(f"'{value}' is not one of: {', '.join(q.options)}")
    if q.type == "instance" and value not in instance_candidates(m, pq):
        raise InterviewError(f"'{value}' is not an existing component it can refer to")
    if q.shared:
        m.shared_answers[q.shared] = value
    else:
        pq.instance.answers[q.id] = value


def validate_proposal(m: Manifest, cat: Catalogue, p: MappingProposal) -> str | None:
    if not cat.has(p.catalogue_id):
        return f"'{p.catalogue_id}' is not in the catalogue"
    if not NAME_RE.fullmatch(p.instance_name):
        return f"instance name '{p.instance_name}' must be lowercase letters, digits and hyphens, starting with a letter"
    if m.component(p.instance_name) is not None:
        return f"instance name '{p.instance_name}' is already used"
    if not p.requirement_ids:
        return "it names no requirements"
    active = {r.id for r in m.active_requirements()}
    unknown = [r for r in p.requirement_ids if r not in active]
    if unknown:
        return f"unknown or inactive requirements: {', '.join(unknown)}"
    return None


def sort_proposals(proposals: list[MappingProposal], cat: Catalogue) -> list[MappingProposal]:
    return sorted(proposals, key=lambda p: ROUTE_ORDER.index(cat.get(p.catalogue_id).route))


def apply_mapping(
    m: Manifest, p: MappingProposal, today: date, alternatives: list[MappingProposal] | None = None
) -> ComponentInstance:
    instance = ComponentInstance(
        catalogue_id=p.catalogue_id, instance_name=p.instance_name, requirement_ids=list(p.requirement_ids)
    )
    m.components.append(instance)
    for statement in p.assumptions:
        m.assumptions.append(
            Assumption(
                id=next_id("A", (a.id for a in m.assumptions)),
                statement=statement,
                related_ids=[*p.requirement_ids, p.instance_name],
            )
        )
    if alternatives:
        m.decisions.append(
            Decision(
                id=next_id("DEC", (d.id for d in m.decisions)),
                topic=f"Integration route for {', '.join(p.requirement_ids)}",
                choice=p.catalogue_id,
                rationale=f"{p.rationale} Alternatives considered: {', '.join(a.catalogue_id for a in alternatives)}.",
                decided_on=today,
            )
        )
    return instance


def reopen_assumptions(m: Manifest, related_id: str) -> list[Assumption]:
    changed = [a for a in m.assumptions if related_id in a.related_ids and a.status != "open"]
    for a in changed:
        a.status = "open"
        a.confirmed_by = None
        a.confirmed_on = None
    return changed


def resolve_assumption(
    m: Manifest, assumption_id: str, status: Literal["confirmed", "rejected"], by: str, today: date
) -> None:
    a = next(a for a in m.assumptions if a.id == assumption_id)
    a.status = status
    a.confirmed_by = by
    a.confirmed_on = today


def clear_answers(m: Manifest, instance_name: str) -> None:
    m.component(instance_name).answers = {}


def unmapped_requirements(m: Manifest) -> list[Requirement]:
    mapped = {rid for c in m.components for rid in c.requirement_ids}
    return [r for r in m.active_requirements() if r.id not in mapped]


def remove_component(m: Manifest, instance_name: str) -> None:
    """Remove a component, and every reference other parts of the manifest hold to it."""
    if m.component(instance_name) is None:
        raise InterviewError(f"there is no component named '{instance_name}'")
    m.components = [c for c in m.components if c.instance_name != instance_name]
    for a in m.assumptions:
        a.related_ids = [r for r in a.related_ids if r != instance_name]
    for c in m.components:
        # Answers that pointed at the removed instance are dropped so the question is asked again.
        c.answers = {k: v for k, v in c.answers.items() if v != instance_name}


def withdraw_requirement(m: Manifest, requirement_id: str) -> None:
    req = next((r for r in m.requirements if r.id == requirement_id and r.status == "active"), None)
    if req is None:
        raise InterviewError(f"there is no active requirement '{requirement_id}'")
    req.status = "withdrawn"
    for c in m.components:
        c.requirement_ids = [r for r in c.requirement_ids if r != requirement_id]
