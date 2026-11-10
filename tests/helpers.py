from datetime import date
from pathlib import Path

from trellis.manifest import ComponentInstance, Manifest, Source

D = date(2026, 11, 10)
D2 = date(2026, 11, 11)
FIXTURES = Path(__file__).parent / "fixtures"
SRC = Source(document_id="D-001", location="p.1")


def ci(name: str, catalogue_id: str = "dummy.widget", reqs: list[str] | None = None, **answers: str) -> ComponentInstance:
    return ComponentInstance(
        catalogue_id=catalogue_id, instance_name=name, answers=dict(answers), requirement_ids=reqs or []
    )


def manifest_with(*components: ComponentInstance, shared: dict[str, str] | None = None) -> Manifest:
    return Manifest(
        client="acme",
        engagement="demo",
        created=D,
        updated=D,
        components=list(components),
        shared_answers=shared or {},
    )
