from helpers import D, D2, FIXTURES, current_branch, dummy_catalogue, git

from trellis.generators.template import TemplateGenerator
from trellis.io import ScriptedIO, TerminalIO
from trellis.llm import FakeLLM, MappingProposal, RequirementChange, RequirementDraft
from trellis.manifest import load
from trellis.session import Session, main

INITIAL = FIXTURES / "sow_initial.txt"
FOLLOWUP = FIXTURES / "sow_followup.txt"


def proposal(**kw) -> MappingProposal:
    base = dict(requirement_ids=["R-001"], catalogue_id="dummy.widget", instance_name="w1", rationale="fits")
    return MappingProposal(**{**base, **kw})


def assessed(tmp_path, colour="blue", extra_inputs=()) -> Session:
    llm = FakeLLM(extractions={"sow_initial.txt": [RequirementDraft(text="Need a widget", location="s.1")]}, mappings=[proposal()])
    clock = {"today": D}
    s = Session(
        home=tmp_path / "home", catalogue=dummy_catalogue(), llm=llm, generators={"template": TemplateGenerator()},
        io=ScriptedIO(["all", "accept", colour, "pat", *extra_inputs]), today=lambda: clock["today"], operator="pat",
    )  # fmt: skip
    s.clock = clock
    s.open("acme", "assistant")
    s.cmd_ingest([INITIAL])
    s.cmd_assess()
    return s


def test_scaffold_blocked_shows_reasons_and_creates_nothing(tmp_path):
    s = assessed(tmp_path, colour="red", extra_inputs=["no"])
    repo = tmp_path / "client-repo"
    s.io.inputs = ["accept"]
    s.cmd_scaffold(repo)
    assert "dummy.red-widget" in s.io.shown[-1]
    assert not repo.exists() and s.manifest.scaffold is None


def test_scaffold_writes_repo_and_saves_state(tmp_path):
    s = assessed(tmp_path)
    repo = tmp_path / "client-repo"
    s.io.inputs = ["accept"]
    s.cmd_scaffold(repo)
    assert "fake prose [architecture-overview]" in (repo / "docs/architecture.md").read_text(encoding="utf-8")
    assert git(repo, "status", "--porcelain") == "" and current_branch(repo) == "main"
    saved = load(tmp_path / "home/acme/assistant/engagement.yaml")
    assert saved.scaffold is not None and saved.scaffold.overview == "fake prose [architecture-overview]"
    assert str(repo) in s.io.output


def test_scaffold_error_is_shown_not_raised(tmp_path):
    s = assessed(tmp_path)
    repo = tmp_path / "client-repo"
    repo.mkdir()
    (repo / "keep.txt").write_text("x", encoding="utf-8")
    s.io.inputs = ["accept"]
    s.cmd_scaffold(repo)
    assert "not empty" in s.io.shown[-1] and s.manifest.scaffold is None


def test_scaffold_then_update_flow(tmp_path):
    s = assessed(tmp_path)
    repo = tmp_path / "client-repo"
    s.io.inputs = ["accept"]
    s.dispatch(f'/scaffold "{repo}"')
    s.clock["today"] = D2
    s.llm = FakeLLM(
        extractions={"sow_followup.txt": [RequirementDraft(text="x", location="n.1")]},
        changes=[RequirementChange(kind="added", text="Need a second widget", location="n.1")],
        mappings=[proposal(requirement_ids=["R-002"], instance_name="w2")],
    )
    s.io.inputs = ["apply", "accept", "blue", "yes"]
    s.cmd_ingest([FOLLOWUP])
    s.cmd_assess()
    s.dispatch("/update")
    assert current_branch(repo) == "trellis/update-2026-11-11"
    assert (repo / "widgets/w2/README.md").exists()
    assert "fake prose [architecture-overview]" in (repo / "docs/architecture.md").read_text(encoding="utf-8")
    assert "trellis/update-2026-11-11" in s.io.output
    assert load(tmp_path / "home/acme/assistant/engagement.yaml").scaffold.generated_on == D2
    assert s.io.inputs == []


def test_update_declined_changes_nothing(tmp_path):
    s = assessed(tmp_path)
    repo = tmp_path / "client-repo"
    s.io.inputs = ["accept"]
    s.cmd_scaffold(repo)
    s.manifest.component("w1").answers["colour"] = "blue-ish"
    s.io.inputs = ["no"]
    s.cmd_update()
    assert current_branch(repo) == "main" and s.io.inputs == []


def test_update_with_nothing_changed(tmp_path):
    s = assessed(tmp_path)
    s.io.inputs = ["accept"]
    s.cmd_scaffold(tmp_path / "client-repo")
    s.cmd_update()
    assert "Nothing has changed" in s.io.shown[-1]


def test_update_without_scaffold_shows_error(tmp_path):
    s = assessed(tmp_path)
    s.cmd_update()
    assert "/scaffold" in s.io.shown[-1]


def test_scaffold_without_path_shows_usage(tmp_path):
    s = assessed(tmp_path)
    s.dispatch("/scaffold")
    assert "Usage: /scaffold" in s.io.shown[-1]


def test_run_survives_interrupt_inside_a_command(tmp_path):
    s = assessed(tmp_path)

    def interrupted():
        raise KeyboardInterrupt

    s.cmd_status = interrupted
    s.io.inputs = ["/status", "/quit"]
    s.run()
    assert "Cancelled" in s.io.shown[-1]


def test_main_lists_engagements_and_opens(tmp_path, monkeypatch):
    assessed(tmp_path)
    monkeypatch.setenv("TRELLIS_HOME", str(tmp_path / "home"))
    io = ScriptedIO(["acme/assistant", "/quit"])
    assert main([], io=io, llm=FakeLLM()) == 0
    assert "## acme / assistant" in io.output


def test_main_creates_new_engagement(tmp_path, monkeypatch):
    monkeypatch.setenv("TRELLIS_HOME", str(tmp_path / "home"))
    io = ScriptedIO(["globex", "search", "/quit"])
    assert main([], io=io, llm=FakeLLM()) == 0
    assert (tmp_path / "home/globex/search/engagement.yaml").exists()


def test_main_with_argument(tmp_path, monkeypatch):
    monkeypatch.setenv("TRELLIS_HOME", str(tmp_path / "home"))
    io = ScriptedIO(["/quit"])
    assert main(["globex/search"], io=io, llm=FakeLLM()) == 0
    assert (tmp_path / "home/globex/search/engagement.yaml").exists()


def test_main_rejects_bad_argument(tmp_path, monkeypatch):
    monkeypatch.setenv("TRELLIS_HOME", str(tmp_path / "home"))
    io = ScriptedIO([])
    assert main(["no-slash"], io=io, llm=FakeLLM()) == 2


def test_terminal_io_choice_accepts_number_text_and_reprompts():
    answers = iter(["9", "nonsense", "2"])
    printed = []
    io = TerminalIO(input_fn=lambda prompt: next(answers), print_fn=printed.append)
    assert io.ask_choice("Pick", ["red", "blue"]) == "blue"
    answers = iter(["red"])
    assert io.ask_choice("Pick", ["red", "blue"]) == "red"


def test_terminal_io_text_default_and_eof():
    io = TerminalIO(input_fn=lambda prompt: "", print_fn=lambda *_: None)
    assert io.ask_text("Region", default="us-central1") == "us-central1"

    def eof(prompt):
        raise EOFError

    assert TerminalIO(input_fn=eof, print_fn=lambda *_: None).read_command() is None
