import subprocess

import pytest
from helpers import D, D2, SRC, ci

from trellis import proc
from trellis.manifest import (
    Manifest,
    ManifestError,
    Snapshot,
    Source,
    add_requirement,
    diff_snapshots,
    load,
    next_id,
    save,
    supersede_requirement,
)


def new_manifest() -> Manifest:
    return Manifest(client="acme", engagement="search", created=D, updated=D)


def test_round_trip(tmp_path):
    m = new_manifest()
    add_requirement(m, "Search SharePoint", Source(document_id="D-001", location="p.3"))
    save(m, tmp_path / "engagement.yaml", today=D2)
    again = load(tmp_path / "engagement.yaml")
    assert again.requirements[0].id == "R-001"
    assert again.updated == D2


def test_next_id_uses_max_not_count():
    assert next_id("R", ["R-001", "R-007"]) == "R-008"
    assert next_id("A", []) == "A-001"


def test_supersede_keeps_old_id_and_links():
    m = new_manifest()
    old = add_requirement(m, "v1", SRC)
    new = supersede_requirement(m, old.id, "v2", SRC)
    assert m.requirements[0].status == "superseded"
    assert m.requirements[0].superseded_by == new.id
    assert [r.id for r in m.active_requirements()] == [new.id]


def test_diff_snapshots():
    old = Snapshot(components=[ci("a", x="1"), ci("b")])
    new = Snapshot(components=[ci("a", x="2"), ci("c")])
    d = diff_snapshots(old, new)
    assert (d.added, d.removed, d.changed, d.shared_changed) == (["c"], ["b"], ["a"], False)
    assert diff_snapshots(old, old).empty


def test_diff_detects_shared_answer_change():
    old = Snapshot(shared_answers={"k": "1"})
    new = Snapshot(shared_answers={"k": "2"})
    d = diff_snapshots(old, new)
    assert d.shared_changed and not d.empty


def test_snapshot_is_a_deep_copy():
    m = new_manifest()
    m.components.append(ci("a", x="1"))
    snap = m.snapshot()
    m.components[0].answers["x"] = "2"
    assert snap.components[0].answers["x"] == "1"


def test_malformed_yaml_raises_and_preserves_file(tmp_path):
    p = tmp_path / "engagement.yaml"
    p.write_text("client: [unclosed", encoding="utf-8")
    with pytest.raises(ManifestError, match="engagement.yaml"):
        load(p)
    assert p.read_text(encoding="utf-8") == "client: [unclosed"


def test_invalid_schema_raises_manifest_error(tmp_path):
    p = tmp_path / "engagement.yaml"
    p.write_text("client: acme\n", encoding="utf-8")
    with pytest.raises(ManifestError, match="engagement.yaml"):
        load(p)


def test_newer_schema_version_rejected(tmp_path):
    p = tmp_path / "engagement.yaml"
    save(new_manifest(), p, today=D)
    p.write_text(p.read_text(encoding="utf-8").replace("schema_version: 1", "schema_version: 2"), encoding="utf-8")
    with pytest.raises(ManifestError, match="schema_version 2"):
        load(p)


def test_proc_run_sets_longpaths(monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    proc.run(["git", "status"], env={"EXTRA": "1"})
    assert seen["env"]["GIT_CONFIG_KEY_0"] == "core.longpaths"
    assert seen["env"]["GIT_CONFIG_VALUE_0"] == "true"
    assert seen["env"]["EXTRA"] == "1"
    assert seen["check"] is True
