import os
from pathlib import Path

import pytest
import yaml
from helpers import FIXTURES

from trellis.catalogue import CatalogueError, load_catalogue


def write_pack(root: Path, name: str, components: list[dict], templates: list[str] = ()) -> None:
    pack = root / name
    (pack / "components").mkdir(parents=True)
    (pack / "pack.yaml").write_text(yaml.safe_dump({"name": name, "version": "1", "domain": "t"}), encoding="utf-8")
    for i, c in enumerate(components):
        (pack / "components" / f"c{i}.yaml").write_text(yaml.safe_dump(c), encoding="utf-8")
    for t in templates:
        (pack / "templates" / t).mkdir(parents=True)


def comp(cid: str, **extra) -> dict:
    return {"id": cid, "domain": "t", "title": cid, "description": "d", **extra}


def test_loads_dummy_pack():
    cat = load_catalogue(extra_paths=[FIXTURES / "packs"])
    c = cat.get("dummy.widget")
    assert c.pack == "dummy"
    assert c.questions[0].options == ["red", "blue"]
    assert cat.pack_versions()["dummy"] == "0.0.1"
    assert cat.has("dummy.widget") and not cat.has("nope")


def test_env_var_adds_packs(monkeypatch, tmp_path):
    write_pack(tmp_path, "p1", [comp("p1.a")])
    monkeypatch.setenv("TRELLIS_PACKS", os.pathsep.join([str(tmp_path), str(FIXTURES / "packs")]))
    cat = load_catalogue()
    assert cat.has("dummy.widget") and cat.has("p1.a")


def test_duplicate_id_rejected(tmp_path):
    write_pack(tmp_path, "p1", [comp("same.id")])
    write_pack(tmp_path, "p2", [comp("same.id")])
    with pytest.raises(CatalogueError, match="same.id"):
        load_catalogue(extra_paths=[tmp_path])


def test_choice_without_options_rejected(tmp_path):
    write_pack(tmp_path, "p1", [comp("p1.a", questions=[{"id": "q", "text": "?", "type": "choice"}])])
    with pytest.raises(CatalogueError, match="c0.yaml"):
        load_catalogue(extra_paths=[tmp_path])


def test_template_generator_without_template_rejected(tmp_path):
    write_pack(tmp_path, "p1", [comp("p1.a", generator="template")])
    with pytest.raises(CatalogueError, match="c0.yaml"):
        load_catalogue(extra_paths=[tmp_path])


def test_missing_template_dir_rejected(tmp_path):
    write_pack(tmp_path, "p1", [comp("p1.a", generator="template", template="absent")])
    with pytest.raises(CatalogueError, match="absent"):
        load_catalogue(extra_paths=[tmp_path])


def test_conflicting_shared_options_rejected(tmp_path):
    q1 = {"id": "q", "text": "?", "type": "choice", "options": ["a", "b"], "shared": "k"}
    q2 = {"id": "q", "text": "?", "type": "choice", "options": ["a", "c"], "shared": "k"}
    write_pack(tmp_path, "p1", [comp("p1.a", questions=[q1]), comp("p1.b", questions=[q2])])
    with pytest.raises(CatalogueError, match="shared key 'k'"):
        load_catalogue(extra_paths=[tmp_path])


def test_invalid_component_yaml_names_file(tmp_path):
    write_pack(tmp_path, "p1", [{"id": "p1.a"}])
    with pytest.raises(CatalogueError, match="c0.yaml"):
        load_catalogue(extra_paths=[tmp_path])
