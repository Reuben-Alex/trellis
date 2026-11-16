from datetime import date

import pytest
import yaml
from helpers import comp, write_pack

from trellis.catalogue import load_catalogue
from trellis.io import ScriptedIO
from trellis.llm import LLM, FakeLLM, StageReading
from trellis.session import main
from trellis.stages import check_stages, html_to_text, refresh, write_stage

TODAY = date(2027, 2, 1)
PAGES = {
    "https://example.com/alpha": "<html><body><h1>Alpha</h1><p>Alpha is now generally   available\nin all regions.</p></body></html>",
    "https://example.com/beta": "<p>Beta connector. This feature is in Preview.</p>",
    "https://example.com/gamma": "<p>Gamma has nothing to say about launch stages.</p>",
}


def stage(value, url):
    return {"value": value, "verified_on": "2026-11-10", "source_url": url}


@pytest.fixture
def cat(tmp_path):
    write_pack(
        tmp_path / "packs",
        "p",
        [
            comp("p.alpha", title="Alpha", stage=stage("ga", "https://example.com/alpha")),
            comp("p.beta", title="Beta", stage=stage("ga", "https://example.com/beta")),
            comp("p.gamma", title="Gamma", stage=stage("preview", "https://example.com/gamma")),
            comp("p.delta", title="Delta", stage=stage("ga", "https://example.com/missing")),
            comp("p.nostage", title="No stage"),
        ],
    )
    return load_catalogue(extra_paths=[tmp_path / "packs"])


def fetch(url):
    if url not in PAGES:
        raise OSError("404 not found")
    return html_to_text(PAGES[url])


def llm(**readings):
    return FakeLLM(stage_readings={k.capitalize(): StageReading(value=v, evidence=e) for k, (v, e) in readings.items()})


READINGS = dict(
    alpha=("ga", "Alpha is now generally available in all regions."),
    beta=("preview", "This feature is in Preview."),
    gamma=("unknown", ""),
)


def ours(cat):
    return cat.pack("p").components


def by_id(checks):
    return {c.component.id: c for c in checks}


def test_html_to_text_strips_markup_scripts_and_collapses_whitespace():
    text = html_to_text("<head><style>p{}</style><script>var x='<p>no</p>'</script></head><p>Tom &amp; Jerry<br>are\n\n  GA</p>")
    assert text == "Tom & Jerry are GA"


def test_fake_llm_reads_stage_and_satisfies_protocol():
    fake = llm(**READINGS)
    assert isinstance(fake, LLM)
    assert fake.read_stage("Beta", "d", "page").value == "preview"
    assert fake.read_stage("Nobody", "d", "page").value == "unknown"


def test_check_classifies_changed_confirmed_and_failed(cat):
    checks = by_id(check_stages(ours(cat), llm(**READINGS), fetch))
    assert set(checks) == {"p.alpha", "p.beta", "p.gamma", "p.delta"}  # components without a stage are skipped
    assert (checks["p.alpha"].status, checks["p.alpha"].new_value) == ("confirmed", "ga")
    assert (checks["p.beta"].status, checks["p.beta"].new_value) == ("changed", "preview")
    assert "This feature is in Preview." in checks["p.beta"].evidence
    assert checks["p.gamma"].status == "failed" and "does not state" in checks["p.gamma"].reason
    assert checks["p.delta"].status == "failed" and "404" in checks["p.delta"].reason


def test_evidence_that_is_not_on_the_page_is_rejected(cat):
    invented = llm(alpha=("preview", "Alpha has been moved back to Preview."), beta=("preview", "in preview"))
    checks = by_id(check_stages(ours(cat), invented, fetch))
    assert checks["p.alpha"].status == "failed" and "quote" in checks["p.alpha"].reason
    # too short to count as evidence, even though the words occur on the page
    assert checks["p.beta"].status == "failed"


def test_evidence_match_ignores_whitespace_and_case(cat):
    spaced = llm(alpha=("ga", "alpha is now  generally\navailable in all regions."))
    assert by_id(check_stages(ours(cat), spaced, fetch))["p.alpha"].status == "confirmed"


def test_model_failure_is_reported_per_component(cat):
    class Failing(FakeLLM):
        def read_stage(self, title, description, page_text):
            raise RuntimeError("model unavailable")

    checks = check_stages(ours(cat), Failing(), fetch)
    assert all(c.status == "failed" for c in checks)
    assert "model unavailable" in by_id(checks)["p.alpha"].reason


def test_write_stage_edits_only_the_stage_block(tmp_path):
    path = tmp_path / "c.yaml"
    original = (
        "id: p.x\n# a comment that must survive\ntitle: X\nstage:\n  value: ga\n  verified_on: '2026-11-10'\n"
        "  source_url: https://example.com/x\nquestions:\n- id: q\n  text: value: tricky\n  type: text\n"
    )
    path.write_text(original, encoding="utf-8", newline="\n")
    write_stage(path, "preview", TODAY)
    expected = original.replace("  value: ga", "  value: preview").replace("'2026-11-10'", "'2027-02-01'")
    assert path.read_bytes() == expected.encode("utf-8")
    write_stage(path, None, date(2027, 3, 1))  # None keeps the value and only bumps the date
    assert "  value: preview\n  verified_on: '2027-03-01'\n" in path.read_text(encoding="utf-8")
    assert "text: value: tricky" in path.read_text(encoding="utf-8")


def test_write_stage_handles_unquoted_dates_and_refuses_files_without_a_stage(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("id: p.x\nstage:\n  value: ga\n  verified_on: 2026-11-10\n  source_url: https://e.com\n", encoding="utf-8")
    write_stage(path, None, TODAY)
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["stage"]["verified_on"] == TODAY
    bare = tmp_path / "bare.yaml"
    bare.write_text("id: p.y\n", encoding="utf-8")
    with pytest.raises(ValueError):
        write_stage(bare, "ga", TODAY)


def stages_on_disk(cat):
    return {c.id: yaml.safe_load(c.source_file.read_text(encoding="utf-8")).get("stage") for c in ours(cat)}


def test_refresh_applies_accepted_changes_and_bumps_confirmed(cat):
    io = ScriptedIO(["accept", "yes"])
    code = refresh(cat, llm(**READINGS), io, TODAY, fetch=fetch, pack="p")
    disk = stages_on_disk(cat)
    assert code == 0
    assert (disk["p.beta"]["value"], str(disk["p.beta"]["verified_on"])) == ("preview", "2027-02-01")
    assert (disk["p.alpha"]["value"], str(disk["p.alpha"]["verified_on"])) == ("ga", "2027-02-01")
    assert str(disk["p.gamma"]["verified_on"]) == "2026-11-10" and str(disk["p.delta"]["verified_on"]) == "2026-11-10"
    assert disk["p.nostage"] is None
    out = io.output
    assert "p.beta" in out and "ga → preview" in out and "This feature is in Preview." in out
    assert "p.gamma" in out and "p.delta" in out and "404" in out
    assert "1 component has no recorded stage" in out
    assert io.inputs == []
    assert load_catalogue(extra_paths=[cat.pack("p").path.parent]).get("p.beta").stage.value == "preview"


def test_refresh_skip_and_decline_change_nothing(cat):
    before = {c.id: c.source_file.read_bytes() for c in ours(cat)}
    refresh(cat, llm(**READINGS), ScriptedIO(["skip", "no"]), TODAY, fetch=fetch, pack="p")
    assert {c.id: c.source_file.read_bytes() for c in ours(cat)} == before


def test_refresh_unknown_pack(cat):
    io = ScriptedIO()
    assert refresh(cat, llm(), io, TODAY, fetch=fetch, pack="nope") == 2
    assert "nope" in io.output and "agentic" in io.output


def test_main_routes_refresh_stages(tmp_path, monkeypatch, cat):
    monkeypatch.setenv("TRELLIS_PACKS", str(cat.pack("p").path.parent))
    monkeypatch.setattr("trellis.stages.fetch_text", fetch)
    io = ScriptedIO(["accept", "yes"])
    assert main(["refresh-stages", "--pack", "p"], io=io, llm=llm(**READINGS)) == 0
    assert "ga → preview" in io.output
    assert main(["refresh-stages", "--bogus"], io=ScriptedIO(), llm=llm()) == 2


def test_stage_sentence_deep_in_a_very_large_page_is_still_found(cat):
    from trellis.stages import MAX_PAGE_CHARS

    filler = "This release fixes a bug in the console. " * 40_000  # several megabytes of unrelated notes
    sentence = "Alpha is now generally available in all regions."
    big = filler + sentence + " " + filler
    seen = {}

    class Capturing(FakeLLM):
        def read_stage(self, title, description, page_text):
            seen["text"] = page_text
            return StageReading(value="ga", evidence=sentence)

    alpha = [c for c in ours(cat) if c.id == "p.alpha"]
    check = check_stages(alpha, Capturing(), lambda url: big)[0]
    assert check.status == "confirmed"
    assert sentence in seen["text"] and len(seen["text"]) <= MAX_PAGE_CHARS
    assert len(big) > MAX_PAGE_CHARS * 2


def test_small_pages_are_passed_whole(cat):
    seen = {}

    class Capturing(FakeLLM):
        def read_stage(self, title, description, page_text):
            seen["text"] = page_text
            return StageReading(value="unknown")

    check_stages([c for c in ours(cat) if c.id == "p.gamma"], Capturing(), fetch)
    assert seen["text"] == "Gamma has nothing to say about launch stages."


def test_inline_markup_does_not_split_words_or_punctuation():
    markup = "<div><p>Dataform is generally available (<abbr>GA</abbr>).</p><p>Use <code>gcloud</code>, then <a href='x'>read on</a>.</p></div>"
    assert html_to_text(markup) == "Dataform is generally available (GA). Use gcloud, then read on."


def test_evidence_match_tolerates_spacing_differences_around_punctuation(cat):
    page = "Notes. Alpha is generally available ( GA ) in all regions . More notes follow here."
    reading = FakeLLM(stage_readings={"Alpha": StageReading(value="ga", evidence="Alpha is generally available (GA) in all regions.")})
    alpha = [c for c in ours(cat) if c.id == "p.alpha"]
    assert check_stages(alpha, reading, lambda url: page)[0].status == "confirmed"
