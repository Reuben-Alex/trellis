"""The interactive session: slash commands and prompts. No business logic lives here."""

import hashlib
import shlex
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

from trellis import interview, manifest as mf
from trellis.catalogue import Catalogue
from trellis.generators.base import Generator
from trellis.io import IO
from trellis.llm import LLM, RequirementChange, RequirementDraft
from trellis.manifest import Manifest
from trellis.update import plan_update, scaffold_blockers

COMMANDS = {
    "/status": "show where this engagement stands",
    "/ingest <files...>": "add documents and extract requirements",
    "/quit": "leave the session",
}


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
        }

    def _help(self) -> str:
        return "Commands:\n" + "\n".join(f"- `{name}` — {text}" for name, text in COMMANDS.items())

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
        self.io.show(self._help())

    def run(self) -> None:
        while True:
            line = self.io.read_command()
            if line is None or not self.dispatch(line):
                return

    # -- /status ----------------------------------------------------------

    def cmd_status(self) -> None:
        m = self.manifest
        unmapped = interview.unmapped_requirements(m)
        pending = interview.pending_questions(m, self.catalogue)
        open_assumptions = [a for a in m.assumptions if a.status == "open"]
        blockers = scaffold_blockers(m)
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
        if any(d.sha256 == digest for d in m.documents):
            self.io.show(f"Already ingested: {path.name}")
            return
        try:
            drafts = self.llm.extract_requirements(path)
        except Exception as e:
            self.io.show(f"Could not read {path.name}: {e}")
            return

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
