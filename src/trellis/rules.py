"""Feasibility rules: plain functions over the manifest that return findings."""

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from pydantic import BaseModel

from trellis.catalogue import Catalogue, Component, Pack
from trellis.manifest import ComponentInstance, Manifest, Risk

STALE_DAYS = 60
_SEVERITY_ORDER = ["blocker", "high", "medium", "info"]


class Finding(BaseModel):
    message: str
    evidence: str
    source_url: str | None = None


@dataclass
class RuleContext:
    manifest: Manifest
    catalogue: Catalogue
    today: date

    def shared(self, key: str) -> str | None:
        return self.manifest.shared_answers.get(key)

    def instances(self, id_prefix: str) -> list[ComponentInstance]:
        return [
            c
            for c in self.manifest.components
            if c.catalogue_id == id_prefix or c.catalogue_id.startswith(id_prefix + ".")
        ]

    def entry(self, instance: ComponentInstance) -> Component:
        return self.catalogue.get(instance.catalogue_id)

    def known(self) -> list[tuple[ComponentInstance, Component]]:
        return [(c, self.entry(c)) for c in self.manifest.components if self.catalogue.has(c.catalogue_id)]


def rule(id: str, severity: str) -> Callable:
    def mark(fn: Callable) -> Callable:
        fn._trellis_rule = (id, severity)
        return fn

    return mark


@rule(id="core.unknown-component", severity="high")
def _unknown_component(ctx: RuleContext) -> list[Finding]:
    return [
        Finding(
            message=f"Component '{c.catalogue_id}' is not in the loaded catalogue; its pack may be missing.",
            evidence=c.instance_name,
        )
        for c in ctx.manifest.components
        if not ctx.catalogue.has(c.catalogue_id)
    ]


@rule(id="core.unmapped-requirement", severity="high")
def _unmapped_requirement(ctx: RuleContext) -> list[Finding]:
    mapped = {rid for c in ctx.manifest.components for rid in c.requirement_ids}
    return [
        Finding(message=f"No component addresses this requirement: {r.text}", evidence=r.id)
        for r in ctx.manifest.active_requirements()
        if r.id not in mapped
    ]


@rule(id="core.stage-preview", severity="high")
def _stage_preview(ctx: RuleContext) -> list[Finding]:
    return [
        Finding(
            message=f"{e.title} is in {e.stage.value} (checked {e.stage.verified_on}); preview features carry no SLA and may change.",
            evidence=c.instance_name,
            source_url=e.stage.source_url,
        )
        for c, e in ctx.known()
        if e.stage and e.stage.value in ("preview", "private-preview")
    ]


@rule(id="core.stage-unknown", severity="medium")
def _stage_unknown(ctx: RuleContext) -> list[Finding]:
    return [
        Finding(
            message=f"The launch stage of {e.title} could not be confirmed; check the source before committing to it.",
            evidence=c.instance_name,
            source_url=e.stage.source_url,
        )
        for c, e in ctx.known()
        if e.stage and e.stage.value == "unknown"
    ]


@rule(id="core.stage-stale", severity="info")
def _stage_stale(ctx: RuleContext) -> list[Finding]:
    limit = ctx.today - timedelta(days=STALE_DAYS)
    return [
        Finding(
            message=f"The launch stage of {e.title} was last checked on {e.stage.verified_on}; re-verify it.",
            evidence=c.instance_name,
            source_url=e.stage.source_url,
        )
        for c, e in ctx.known()
        if e.stage and e.stage.verified_on < limit
    ]


@rule(id="core.no-template", severity="info")
def _no_template(ctx: RuleContext) -> list[Finding]:
    return [
        Finding(message=f"{e.title} has no template yet; the scaffold will contain a stub.", evidence=c.instance_name)
        for c, e in ctx.known()
        if e.generator == "none"
    ]


CORE_RULES = [_unknown_component, _unmapped_requirement, _stage_preview, _stage_unknown, _stage_stale, _no_template]


def load_pack_rules(pack: Pack) -> list[Callable]:
    path = pack.path / "rules.py"
    if not path.is_file():
        return []
    spec = importlib.util.spec_from_file_location(f"trellis_pack_rules_{pack.name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [v for v in vars(module).values() if callable(v) and hasattr(v, "_trellis_rule")]


def run_rules(manifest: Manifest, catalogue: Catalogue, today: date) -> list[Risk]:
    ctx = RuleContext(manifest, catalogue, today)
    acknowledged = {(r.rule_id, r.evidence) for r in manifest.risks if r.acknowledged}
    fns = list(CORE_RULES)
    for pack in catalogue.packs:
        fns += load_pack_rules(pack)

    risks: list[Risk] = []
    for fn in fns:
        rule_id, severity = fn._trellis_rule
        try:
            findings = fn(ctx)
        except Exception as e:  # one bad rule must not hide the others
            risks.append(
                Risk(rule_id="core.rule-error", severity="high", message=f"Rule failed: {e!r}", evidence=rule_id)
            )
            continue
        for f in findings:
            risks.append(
                Risk(rule_id=rule_id, severity=severity, message=f.message, evidence=f.evidence, source_url=f.source_url)
            )
    for r in risks:
        r.acknowledged = (r.rule_id, r.evidence) in acknowledged
    risks.sort(key=lambda r: (_SEVERITY_ORDER.index(r.severity), r.rule_id, r.evidence))
    manifest.risks = risks
    return risks
