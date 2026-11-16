"""The interactive session: slash commands and prompts. No business logic lives here."""

import hashlib
import shlex
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

from trellis import docs, interview, manifest as mf
from trellis.catalogue import Catalogue
from trellis.generators.base import Generator
from trellis.io import IO
from trellis.llm import LLM, RequirementChange, RequirementDraft
from trellis.manifest import Manifest
from trellis.rules import run_rules
from trellis.update import ScaffoldError, apply_update, plan_update, scaffold, scaffold_blockers

COMMANDS = {
    "/status": "show where this engagement stands",
    "/ingest <files...>": "add documents and extract requirements",
    "/assess": "map requirements to components, answer questions, check feasibility",
    "/revisit <target>": "change an earlier answer or assumption",
    "/remove <instance>": "remove a component that was mapped by mistake",
    "/withdraw <requirement-id>": "mark a requirement as no longer wanted",
    "/scaffold <repo-path>": "generate the client repo",
    "/update": "apply changes since the last scaffold to the client repo",
    "/quit": "leave the session",
}
ANYTHING_ELSE = "Anything else you type is treated as a question about this engagement's documents."


class Session:
    def __init__(
        self,
        home: Path,
        catalogue: Catalogue,
        llm: LLM,
        generators: dict[str, Generator],
        io: IO,
        today: Callable[[], date] = date.today,
        operator: str = "",
    ):
        self.home = home
        self.catalogue = catalogue
        self.llm = llm
        self.generators = generators
        self.io = io
        self.today = today
        self.operator = operator
        self.manifest: Manifest | None = None
        self.dir: Path | None = None

    # -- engagement -------------------------------------------------------

    def open(self, client: str, engagement: str) -> None:
        if not (mf.NAME_RE.fullmatch(client) and mf.NAME_RE.fullmatch(engagement)):
            self.io.show("Client and engagement names must be lowercase letters, digits and hyphens, starting with a letter.")
            return
        directory = self.home / client / engagement
        path = directory / "engagement.yaml"
        if path.exists():
            try:
                loaded = mf.load(path)
            except mf.ManifestError as e:
                self.io.show(f"Cannot open this engagement: {e}")
                return
            self.manifest, self.dir = loaded, directory
            return
        (directory / "documents").mkdir(parents=True, exist_ok=True)
        self.manifest = Manifest(client=client, engagement=engagement, created=self.today(), updated=self.today())
        self.dir = directory
        self._save()

    def _save(self) -> None:
        mf.save(self.manifest, self.dir / "engagement.yaml", self.today())

    # -- dispatch ---------------------------------------------------------

    def _handlers(self) -> dict[str, Callable[[list[str]], None]]:
        return {
            "/status": lambda args: self.cmd_status(),
            "/ingest": lambda args: self.cmd_ingest([Path(a) for a in args])
            if args
            else self.io.show("Usage: /ingest <files...>"),
            "/assess": lambda args: self.cmd_assess(),
            "/revisit": lambda args: self.cmd_revisit(args[0] if args else ""),
            "/scaffold": lambda args: self.cmd_scaffold(Path(args[0]))
            if args
            else self.io.show("Usage: /scaffold <repo-path>"),
            "/update": lambda args: self.cmd_update(),
            "/remove": lambda args: self.cmd_remove(args[0] if args else ""),
            "/withdraw": lambda args: self.cmd_withdraw(args[0] if args else ""),
        }

    def _help(self) -> str:
        lines = [f"- `{name}` — {text}" for name, text in COMMANDS.items()]
        return "Commands:\n" + "\n".join(lines) + f"\n\n{ANYTHING_ELSE}"

    def dispatch(self, line: str) -> bool:
        line = line.strip()
        if not line:
            return True
        if not line.startswith("/"):
            self._free_text(line)
            return True
        try:
            # posix=False keeps backslashes in Windows paths; quotes are stripped by hand.
            parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in shlex.split(line, posix=False)]
        except ValueError as e:
            self.io.show(f"Could not read that command: {e}")
            return True
        name, args = parts[0], parts[1:]
        if name == "/quit":
            return False
        handler = self._handlers().get(name)
        if handler is None:
            self.io.show(self._help())
        elif self.manifest is None:
            self.io.show("Open an engagement first.")
        else:
            handler(args)
        return True

    def _free_text(self, line: str) -> None:
        if self.manifest is None:
            self.io.show("Open an engagement first.")
        else:
            self.ask(line)

    def ask(self, question: str) -> None:
        documents = [self.dir / "documents" / d.filename for d in self.manifest.documents]
        try:
            self.io.show(self.llm.answer_question(question, self.manifest, documents))
        except Exception as e:
            self.io.show(f"Could not answer that: {e}")

    # -- /assess ----------------------------------------------------------

    def cmd_assess(self) -> None:
        self._map_requirements()
        self._interview_and_report()

    def _map_requirements(self) -> None:
        m, cat = self.manifest, self.catalogue
        unmapped = interview.unmapped_requirements(m)
        if not unmapped:
            return
        try:
            proposals = self.llm.map_requirements(unmapped, cat.components())
        except Exception as e:
            self.io.show(f"Could not map requirements: {e}")
            return
        groups: dict[tuple[str, ...], list] = {}
        for p in proposals:
            reason = interview.validate_proposal(m, cat, p)
            if reason:
                self.io.show(f"Ignored proposal for {p.catalogue_id}: {reason}")
            else:
                groups.setdefault(tuple(sorted(p.requirement_ids)), []).append(p)

        texts = {r.id: r.text for r in m.requirements}
        for req_ids, group in groups.items():
            # Re-check: an earlier group may have taken an instance name.
            still_valid = []
            for p in group:
                reason = interview.validate_proposal(m, cat, p)
                if reason:
                    self.io.show(f"Ignored proposal for {p.catalogue_id}: {reason}")
                else:
                    still_valid.append(p)
            if not still_valid:
                continue
            group = interview.sort_proposals(still_valid, cat)
            lines =[f"For {', '.join(f'{r} ({texts[r]})' for r in req_ids)}:"]
            for p in group:
                e = cat.get(p.catalogue_id)
                stage = f", {e.stage.value}" if e.stage else ""
                lines.append(f"- `{p.catalogue_id}` as **{p.instance_name}** — {e.title} (route: {e.route}{stage}). {p.rationale}")
            self.io.show("\n".join(lines))
            if len(group) == 1:
                chosen = group[0] if self.io.ask_choice("Accept this component?", ["accept", "skip"]) == "accept" else None
            else:
                pick = self.io.ask_choice("Which option?", [p.catalogue_id for p in group] + ["skip"])
                chosen = next((p for p in group if p.catalogue_id == pick), None)
            if chosen is None:
                continue
            interview.apply_mapping(m, chosen, self.today(), alternatives=[p for p in group if p is not chosen])
            self._save()

    def _interview_and_report(self) -> None:
        m, cat = self.manifest, self.catalogue
        skipped: set[tuple[str, str]] = set()
        while True:
            pending = [
                pq
                for pq in interview.pending_questions(m, cat)
                if (pq.instance.instance_name, pq.question.id) not in skipped
            ]
            if not pending:
                break
            pq = pending[0]
            prompt = f"[{'all components' if pq.is_shared else pq.instance.instance_name}] {pq.question.text}"
            if pq.question.type == "instance":
                candidates = interview.instance_candidates(m, pq)
                if not candidates:
                    self.io.show(
                        f'Skipped "{pq.question.text}" for {pq.instance.instance_name}: there is no component it can '
                        "refer to yet. Map one, then run /assess again."
                    )
                    skipped.add((pq.instance.instance_name, pq.question.id))
                    continue
                value = self.io.ask_choice(prompt, candidates)
            elif pq.question.type == "choice":
                value = self.io.ask_choice(prompt, pq.question.options)
            else:
                value = self.io.ask_text(prompt, default=pq.question.default)
            try:
                interview.apply_answer(m, pq, value)
            except interview.InterviewError as e:
                self.io.show(str(e))
                continue
            self._save()

        for a in [a for a in m.assumptions if a.status == "open"]:
            verdict = self.io.ask_choice(f"Assumption {a.id}: {a.statement}", ["confirm", "reject", "defer"])
            if verdict != "defer":
                interview.resolve_assumption(m, a.id, "confirmed" if verdict == "confirm" else "rejected", self.operator, self.today())
                self._save()

        risks = run_rules(m, cat, self.today())
        for r in risks:
            if r.severity == "blocker" and not r.acknowledged:
                self.io.show(f"**Blocker** `{r.rule_id}` ({r.evidence}): {r.message}")
                r.acknowledged = self.io.ask_choice("Acknowledge this blocker?", ["yes", "no"]) == "yes"
        self._save()

        try:
            summary = self.llm.draft_prose("assessment-summary", m)
        except Exception as e:
            summary = ""
            self.io.show(f"Could not draft the summary: {e}")
        path = self.dir / "assessment.md"
        path.write_text(docs.render_assessment(m, cat, summary=summary), encoding="utf-8", newline="\n")
        if risks:
            table = "\n".join(f"| {r.severity} | {r.rule_id} | {r.evidence} | {r.message} |" for r in risks)
            self.io.show(f"| Severity | Rule | Evidence | Finding |\n|---|---|---|---|\n{table}")
        else:
            self.io.show("No risks found.")
        self.io.show(f"Assessment written to {path}")

    # -- /revisit ---------------------------------------------------------

    def _revisit_targets(self) -> list[str]:
        m = self.manifest
        return (
            [f"{c.instance_name}.{q}" for c in m.components for q in c.answers]
            + list(m.shared_answers)
            + [a.id for a in m.assumptions]
        )

    def cmd_revisit(self, target: str) -> None:
        m = self.manifest
        assumption = next((a for a in m.assumptions if a.id == target), None)
        instance_name, _, question_id = target.partition(".")
        instance = m.component(instance_name)
        if assumption is not None:
            assumption.status, assumption.confirmed_by, assumption.confirmed_on = "open", None, None
        elif target in m.shared_answers:
            del m.shared_answers[target]
        elif instance is not None and question_id in instance.answers:
            del instance.answers[question_id]
        else:
            targets = self._revisit_targets()
            self.io.show("Usage: /revisit <target>. Valid targets: " + (", ".join(targets) or "none yet"))
            return
        self._save()
        self._interview_and_report()

    def run(self) -> None:
        while True:
            line = self.io.read_command()
            if line is None:
                return
            try:
                if not self.dispatch(line):
                    return
            except (KeyboardInterrupt, EOFError):
                # Every confirmed answer is already saved, so stopping mid-command loses nothing.
                self.io.show("Cancelled. Answers given so far are saved.")
            except Exception as e:  # a failed command must not end the session
                self.io.show(f"Something went wrong: {type(e).__name__}: {e}")

    # -- /remove and /withdraw ---------------------------------------------

    def _after_structural_change(self) -> None:
        run_rules(self.manifest, self.catalogue, self.today())
        self._save()

    def cmd_remove(self, instance_name: str) -> None:
        try:
            interview.remove_component(self.manifest, instance_name)
        except interview.InterviewError as e:
            names = ", ".join(c.instance_name for c in self.manifest.components) or "none"
            self.io.show(f"Cannot remove: {e}. Components: {names}")
            return
        self._after_structural_change()
        self.io.show(f"Removed {instance_name}. Run /assess to map anything it covered.")

    def cmd_withdraw(self, requirement_id: str) -> None:
        try:
            interview.withdraw_requirement(self.manifest, requirement_id)
        except interview.InterviewError as e:
            self.io.show(f"Cannot withdraw: {e}.")
            return
        self._after_structural_change()
        self.io.show(f"Withdrew {requirement_id}.")

    # -- /scaffold and /update ---------------------------------------------

    def _post_scaffold_notes(self) -> str:
        m, cat = self.manifest, self.catalogue
        known = [(c, cat.get(c.catalogue_id)) for c in m.components if cat.has(c.catalogue_id)]
        stubs = [c.instance_name for c, e in known if e.generator == "none"]
        manual = [f"- {c.instance_name}: {step}" for c, e in known for step in e.manual_steps]
        notes = []
        if stubs:
            notes.append("Stubs only (no template yet): " + ", ".join(stubs))
        if manual:
            notes.append("Manual steps:\n" + "\n".join(manual))
        return "\n\n".join(notes)

    def cmd_scaffold(self, repo: Path) -> None:
        m = self.manifest
        run_rules(m, self.catalogue, self.today())
        blockers = scaffold_blockers(m, self.catalogue)
        if blockers:
            self.io.show("Cannot scaffold yet:\n" + "\n".join(f"- {b}" for b in blockers))
            return
        try:
            overview = self.llm.draft_prose("architecture-overview", m)
        except Exception as e:
            overview = ""
            self.io.show(f"Could not draft the architecture overview: {e}")
        if overview:
            # Model text goes into client-facing docs only if the operator has seen and accepted it.
            self.io.show(f"Drafted architecture overview:\n\n{overview}")
            if self.io.ask_choice("Use this overview in docs/architecture.md?", ["accept", "skip"]) == "skip":
                overview = ""
        try:
            scaffold(m, self.catalogue, repo, self.generators, self.today(), overview=overview)
        except ScaffoldError as e:
            self.io.show(str(e))
            return
        self._save()
        self.io.show(f"Scaffold written to {repo} (branches: main, trellis/baseline).\n\n{self._post_scaffold_notes()}")

    def cmd_update(self) -> None:
        m = self.manifest
        try:
            diff = plan_update(m)
        except ScaffoldError as e:
            self.io.show(str(e))
            return
        if diff.empty:
            self.io.show("Nothing has changed since the last scaffold.")
            return
        lines = ["Changes since the last scaffold:"]
        lines += [f"- added: {n}" for n in diff.added]
        lines += [f"- removed: {n}" for n in diff.removed]
        lines += [f"- changed: {n}" for n in diff.changed]
        if diff.shared_changed:
            lines.append("- shared answers changed")
        if diff.docs_changed:
            lines.append("- requirements, assumptions or decisions changed (documents will be re-rendered)")
        self.io.show("\n".join(lines))
        if self.io.ask_choice("Apply this update?", ["yes", "no"]) == "no":
            return
        run_rules(m, self.catalogue, self.today())
        try:
            result = apply_update(m, self.catalogue, self.generators, self.today())
        except ScaffoldError as e:
            self.io.show(str(e))
            return
        self._save()
        out = [f"Update is on branch `{result.branch}` in {m.scaffold.repo_path}."]
        if result.conflicts:
            out.append("Conflicts:\n" + "\n".join(f"- {c}" for c in result.conflicts))
            out.append("Resolve these, commit, and open a pull request.")
        else:
            out.append("Merged cleanly. Review the branch and open a pull request.")
        if result.removed:
            out.append("Removed components (their files are proposed for deletion): " + ", ".join(result.removed))
        self.io.show("\n\n".join(out))

    # -- /status ----------------------------------------------------------

    def cmd_status(self) -> None:
        m = self.manifest
        unmapped = interview.unmapped_requirements(m)
        pending = interview.pending_questions(m, self.catalogue)
        open_assumptions = [a for a in m.assumptions if a.status == "open"]
        blockers = scaffold_blockers(m, self.catalogue)
        by_severity = {s: sum(1 for r in m.risks if r.severity == s) for s in ("blocker", "high", "medium", "info")}

        if not m.active_requirements():
            nxt = "`/ingest <files...>` to add the SOW"
        elif unmapped or pending or not m.components:
            nxt = "`/assess` to map requirements and answer open questions"
        elif m.scaffold is None:
            nxt = "`/assess` to resolve what blocks the scaffold" if blockers else "`/scaffold <repo-path>`"
        elif not plan_update(m).empty:
            nxt = "`/update` to apply changes to the scaffold"
        else:
            nxt = "nothing pending"

        lines = [
            f"## {m.client} / {m.engagement}",
            f"- Documents: {len(m.documents)}",
            f"- Requirements: {len(m.active_requirements())} ({len(unmapped)} unmapped)",
            f"- Components: {len(m.components)} ({len(pending)} questions pending)",
            f"- Open assumptions: {len(open_assumptions)}",
            "- Risks: " + ", ".join(f"{n} {s}" for s, n in by_severity.items()),
            f"- Scaffold: {m.scaffold.repo_path + ' (' + str(m.scaffold.generated_on) + ')' if m.scaffold else 'not generated'}",
        ]
        lines += [f"  - {c.instance_name}: {c.catalogue_id}" for c in m.components]
        lines += [f"  - {a.id}: {a.statement}" for a in open_assumptions]
        lines.append(f"\nNext: {nxt}")
        self.io.show("\n".join(lines))

    # -- /ingest ----------------------------------------------------------

    def cmd_ingest(self, files: list[Path]) -> None:
        for path in files:
            self._ingest_one(path)

    def _ingest_one(self, path: Path) -> None:
        m = self.manifest
        if not path.is_file():
            self.io.show(f"File not found: {path}")
            return
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        existing = next((d for d in m.documents if d.sha256 == digest), None)
        if existing and any(r.source.document_id == existing.id for r in m.requirements):
            self.io.show(f"Already ingested: {path.name}")
            return
        try:
            drafts = self.llm.extract_requirements(path)
        except Exception as e:
            self.io.show(f"Could not read {path.name}: {e}")
            return

        if existing:
            # Recorded earlier, but none of its requirements were accepted: go through it again.
            doc_id = existing.id
        else:
            doc_id = mf.next_id("D", (d.id for d in m.documents))
            dest = self.dir / "documents" / path.name
            if dest.exists():
                dest = dest.with_name(f"{doc_id}-{path.name}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            m.documents.append(mf.Document(id=doc_id, filename=dest.name, sha256=digest, added=self.today()))
            self._save()

        if not drafts:
            self.io.show(
                f"No requirements found in {path.name}. If this is a scanned document, supply a text version."
            )
        elif not m.requirements:
            self._accept_first_requirements(doc_id, drafts)
        else:
            self._apply_changes(doc_id, drafts)

    def _accept_first_requirements(self, doc_id: str, drafts: list[RequirementDraft]) -> None:
        m = self.manifest
        self.io.show("Requirements found:\n" + "\n".join(f"{i}. {d.text} ({d.location})" for i, d in enumerate(drafts, 1)))
        mode = self.io.ask_choice("Accept these requirements?", ["all", "review", "none"])
        if mode == "none":
            return
        for d in drafts:
            text = d.text
            if mode == "review":
                verdict = self.io.ask_choice(f"{d.text} ({d.location})", ["accept", "edit", "reject"])
                if verdict == "reject":
                    continue
                if verdict == "edit":
                    text = self.io.ask_text("Requirement text", default=d.text).strip() or d.text
            mf.add_requirement(m, text, mf.Source(document_id=doc_id, location=d.location))
            self._save()

    def _apply_changes(self, doc_id: str, drafts: list[RequirementDraft]) -> None:
        m = self.manifest
        try:
            changes = self.llm.compare_requirements(m.active_requirements(), drafts)
        except Exception as e:
            self.io.show(f"Could not compare this document with existing requirements: {e}")
            return
        if not changes:
            self.io.show("No changes to the existing requirements were found.")
            return
        active = {r.id: r for r in m.active_requirements()}
        for kind in ("contradicted", "changed", "added"):
            group = [c for c in changes if c.kind == kind]
            if group:
                self.io.show(f"{kind.capitalize()}:\n" + "\n".join(self._describe(c, active) for c in group))
        for change in changes:
            if self.io.ask_choice(self._describe(change, active), ["apply", "skip"]) == "skip":
                continue
            source = mf.Source(document_id=doc_id, location=change.location)
            current = {r.id for r in m.active_requirements()}
            if change.kind == "added" or change.replaces not in current:
                mf.add_requirement(m, change.text, source)
            else:
                self._supersede(change, source)
            self._save()

    @staticmethod
    def _describe(change: RequirementChange, active: dict) -> str:
        if change.replaces in active:
            return f"- [{change.kind}] {change.replaces}: \"{active[change.replaces].text}\" → \"{change.text}\""
        return f"- [added] {change.text}"

    def _supersede(self, change: RequirementChange, source: mf.Source) -> None:
        m = self.manifest
        new = mf.supersede_requirement(m, change.replaces, change.text, source)
        for a in m.assumptions:
            if change.replaces in a.related_ids:
                a.related_ids.append(new.id)
        reopened = interview.reopen_assumptions(m, change.replaces)
        if reopened:
            self.io.show("Reopened assumptions: " + ", ".join(a.id for a in reopened))
        for c in m.components:
            if change.replaces not in c.requirement_ids:
                continue
            c.requirement_ids = [new.id if r == change.replaces else r for r in c.requirement_ids]
            if self.io.ask_choice(f"Re-ask questions for {c.instance_name}?", ["yes", "no"]) == "yes":
                interview.clear_answers(m, c.instance_name)


# -- entry point ------------------------------------------------------------


def _operator_name() -> str:
    import getpass
    import subprocess

    from trellis import proc

    try:
        name = proc.run(["git", "config", "user.name"]).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        name = ""
    return name or getpass.getuser()


def _choose_engagement(home: Path, io: IO) -> tuple[str, str]:
    existing = sorted(f"{p.parent.parent.name}/{p.parent.name}" for p in home.glob("*/*/engagement.yaml"))
    if existing:
        pick = io.ask_choice("Which engagement?", existing + ["new"])
        if pick != "new":
            client, _, engagement = pick.partition("/")
            return client, engagement
    return io.ask_text("Client name (lowercase, hyphens)"), io.ask_text("Engagement name (lowercase, hyphens)")


def main(argv: list[str] | None = None, io: IO | None = None, llm: LLM | None = None) -> int:
    import os
    import sys

    from trellis.catalogue import CatalogueError, load_catalogue
    from trellis.generators.agents_cli import AgentsCliGenerator
    from trellis.generators.template import TemplateGenerator
    from trellis.io import TerminalIO

    args = sys.argv[1:] if argv is None else argv
    io = io or TerminalIO()
    home = Path(os.environ.get("TRELLIS_HOME") or Path.home() / "trellis-engagements")

    refreshing = bool(args) and args[0] == "refresh-stages"
    pack_filter = None
    if refreshing:
        rest = args[1:]
        if len(rest) == 2 and rest[0] == "--pack":
            pack_filter = rest[1]
        elif rest:
            io.show("Usage: trellis refresh-stages [--pack <name>]")
            return 2
    elif args and args[0].count("/") != 1:
        io.show("Usage: trellis [<client>/<engagement>]\n       trellis refresh-stages [--pack <name>]")
        return 2
    try:
        catalogue = load_catalogue()
    except CatalogueError as e:
        io.show(f"The catalogue could not be loaded: {e}")
        return 2
    if llm is None:
        from trellis.gemini import GeminiLLM, LLMConfigError

        try:
            llm = GeminiLLM()
        except LLMConfigError as e:
            io.show(f"Trellis is not configured: {e}")
            return 2

    if refreshing:
        from datetime import date as _date

        from trellis import stages

        try:
            return stages.refresh(catalogue, llm, io, _date.today(), fetch=stages.fetch_text, pack=pack_filter)
        except (KeyboardInterrupt, EOFError):
            io.show("Stopped. Changes accepted so far are saved.")
            return 0

    session = Session(
        home=home,
        catalogue=catalogue,
        llm=llm,
        generators={"template": TemplateGenerator(), "agents_cli": AgentsCliGenerator()},
        io=io,
        operator=_operator_name(),
    )
    try:
        client, engagement = args[0].split("/") if args else _choose_engagement(home, io)
    except (KeyboardInterrupt, EOFError):
        return 0
    session.open(client, engagement)
    if session.manifest is None:
        return 2
    session.cmd_status()
    session.run()
    return 0
