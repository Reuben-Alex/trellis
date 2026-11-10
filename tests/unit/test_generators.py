import pytest
import yaml
from helpers import SRC, ci, dummy_catalogue, manifest_with

from trellis.generators.base import GenerationError, generate_all
from trellis.generators.template import TemplateGenerator, default_context, render_tree
from trellis.manifest import add_requirement

WIDGET = dummy_catalogue().pack("dummy").path / "templates" / "widget"


def ctx(m, name="w1"):
    cat = dummy_catalogue()
    inst = m.component(name)
    return {**default_context(m, cat), "component": inst, "answers": inst.answers, "entry": cat.get(inst.catalogue_id)}


def test_render_tree_renders_paths_and_j2(tmp_path):
    m = manifest_with(ci("w1", colour="blue"))
    render_tree(WIDGET, tmp_path, ctx(m))
    assert "Colour: blue" in (tmp_path / "widgets/w1/README.md").read_text(encoding="utf-8")


def test_render_tree_copies_non_j2_verbatim(tmp_path):
    src = tmp_path / "tpl"
    src.mkdir()
    (src / "raw.txt").write_bytes(b"{{ not rendered }}\r\n")
    render_tree(src, tmp_path / "out", {})
    assert (tmp_path / "out/raw.txt").read_bytes() == b"{{ not rendered }}\r\n"


def test_render_tree_rejects_traversal(tmp_path):
    src = tmp_path / "tpl"
    (src / "{{ name }}").mkdir(parents=True)
    (src / "{{ name }}" / "f.txt").write_text("x", encoding="utf-8")
    with pytest.raises(GenerationError, match="outside"):
        render_tree(src, tmp_path / "out", {"name": ".."})
    assert not (tmp_path / "f.txt").exists()


def test_undefined_variable_fails(tmp_path):
    src = tmp_path / "tpl"
    src.mkdir()
    (src / "f.txt.j2").write_text("{{ missing.value }}", encoding="utf-8")
    with pytest.raises(GenerationError):
        render_tree(src, tmp_path / "out", {})


def test_generate_all_writes_components_repo_template_docs_and_stub(tmp_path):
    m = manifest_with(ci("w1", colour="blue"), ci("g1", "dummy.gadget"), shared={"test.owner": "pat"})
    add_requirement(m, "need a widget", SRC)
    out = tmp_path / "repo"
    versions = generate_all(m, dummy_catalogue(), out, {"template": TemplateGenerator()}, overview="The overview.")
    assert (out / "widgets/w1/README.md").exists()
    summary = (out / "SUMMARY.md").read_text(encoding="utf-8")
    assert "- w1" in summary and "Owner: pat" in summary and "(dummy)" in summary
    assert (out / "docs/stubs/g1.md").read_text(encoding="utf-8").count("No template exists") == 1
    assert "The overview." in (out / "docs/architecture.md").read_text(encoding="utf-8")
    assert (out / "docs/traceability.md").exists() and (out / "docs/assumptions.md").exists()
    meta = yaml.safe_load((out / ".trellis/scaffold.yaml").read_text(encoding="utf-8"))
    assert meta["pack_versions"]["dummy"] == "0.0.1"
    assert meta["snapshot"]["components"][0]["instance_name"] == "w1"
    assert versions == {"template": TemplateGenerator().version()}
    assert [p.name for p in tmp_path.iterdir()] == ["repo"]


def test_failure_leaves_out_dir_untouched(tmp_path):
    class Boom:
        name = "template"

        def version(self):
            return "0"

        def generate(self, instance, entry, manifest, catalogue, out_dir):
            if instance.instance_name == "w2":
                raise RuntimeError("boom")
            (out_dir / f"{instance.instance_name}.txt").write_text("x", encoding="utf-8")

    out = tmp_path / "repo"
    out.mkdir()
    (out / "marker.txt").write_text("keep", encoding="utf-8")
    m = manifest_with(ci("w1", colour="blue"), ci("w2", colour="red"))
    with pytest.raises(GenerationError, match="w2"):
        generate_all(m, dummy_catalogue(), out, {"template": Boom()})
    assert [p.name for p in out.iterdir()] == ["marker.txt"]
    assert [p.name for p in tmp_path.iterdir()] == ["repo"]


def test_unknown_component_fails_generation(tmp_path):
    with pytest.raises(GenerationError, match="x1"):
        generate_all(manifest_with(ci("x1", "gone.thing")), dummy_catalogue(), tmp_path / "repo", {})


def test_template_rendering_to_nothing_writes_no_file(tmp_path):
    src = tmp_path / "tpl"
    src.mkdir()
    (src / "maybe.txt.j2").write_text("{% if flag %}content{% endif %}\n", encoding="utf-8")
    render_tree(src, tmp_path / "off", {"flag": False})
    assert not (tmp_path / "off" / "maybe.txt").exists()
    render_tree(src, tmp_path / "on", {"flag": True})
    assert (tmp_path / "on" / "maybe.txt").read_text(encoding="utf-8").strip() == "content"
