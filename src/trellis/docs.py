"""Markdown documents rendered from the manifest."""

from jinja2 import Environment, PackageLoader, StrictUndefined

from trellis.catalogue import Catalogue
from trellis.interview import unmapped_requirements
from trellis.manifest import Manifest


def _cell(value) -> str:
    return " ".join(str(value if value is not None else "").replace("|", "\\|").split())


_env = Environment(
    loader=PackageLoader("trellis", "doc_templates"),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)
_env.filters["cell"] = _cell


def _component_rows(m: Manifest, cat: Catalogue) -> list[dict]:
    rows = []
    for c in m.components:
        entry = cat.get(c.catalogue_id) if cat.has(c.catalogue_id) else None
        stage = entry.stage if entry else None
        rows.append(
            {
                "name": c.instance_name,
                "title": entry.title if entry else c.catalogue_id,
                "description": entry.description if entry else "",
                "route": entry.route if entry else "none",
                "stage": f"{stage.value} (checked {stage.verified_on})" if stage else "—",
                "requirements": ", ".join(c.requirement_ids),
                "answers": c.answers,
                "manual_steps": entry.manual_steps if entry else [],
            }
        )
    return rows


def render_assessment(m: Manifest, cat: Catalogue, summary: str = "") -> str:
    return _env.get_template("assessment.md.j2").render(
        m=m,
        summary=summary,
        components=_component_rows(m, cat),
        unmapped=unmapped_requirements(m),
        open_assumptions=[a for a in m.assumptions if a.status == "open"],
    )


def render_architecture(m: Manifest, cat: Catalogue, overview: str = "") -> str:
    components = _component_rows(m, cat)
    manual = [(c["name"], step) for c in components for step in c["manual_steps"]]
    return _env.get_template("architecture.md.j2").render(m=m, overview=overview, components=components, manual=manual)


def render_assumptions(m: Manifest) -> str:
    return _env.get_template("assumptions.md.j2").render(m=m)


def render_traceability(m: Manifest, cat: Catalogue | None = None) -> str:
    """With a catalogue, a requirement covered only by components that have no template says so."""

    def stub_only(c) -> bool:
        return cat is not None and cat.has(c.catalogue_id) and cat.get(c.catalogue_id).generator == "none"

    filenames = {d.id: d.filename for d in m.documents}
    rows = []
    for r in m.requirements:
        covering = [c for c in m.components if r.id in c.requirement_ids]
        instances = [c.instance_name for c in covering]
        if r.status == "active":
            if not covering:
                status = "not addressed"
            elif all(stub_only(c) for c in covering):
                status = "identified, not scaffolded"
            else:
                status = "addressed"
        elif r.superseded_by:
            status = f"{r.status} → {r.superseded_by}"
        else:
            status = r.status
        rows.append(
            {
                "id": r.id,
                "text": r.text,
                "source": f"{filenames.get(r.source.document_id, r.source.document_id)}, {r.source.location}",
                "components": ", ".join(instances),
                "status": status,
            }
        )
    return _env.get_template("traceability.md.j2").render(m=m, rows=rows)
