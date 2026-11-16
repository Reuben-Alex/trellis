"""Re-verify recorded launch stages against the pages they were read from (`trellis refresh-stages`)."""

import html
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal

from trellis.catalogue import Catalogue, Component
from trellis.io import IO
from trellis.llm import LLM

MAX_PAGE_CHARS = 600_000  # about 150k tokens; whole release-notes pages fit
MIN_EVIDENCE_CHARS = 20
STAGES = ("ga", "preview", "private-preview")


@dataclass
class StageCheck:
    component: Component
    status: Literal["changed", "confirmed", "failed"]
    new_value: str | None = None
    evidence: str = ""
    reason: str = ""


# Inline elements must not introduce a space: "(<abbr>GA</abbr>)" has to stay "(GA)".
_INLINE = frozenset(
    "a abbr b bdi bdo cite code data dfn em i kbd mark q s samp small span strong sub sup time u var wbr".split()
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag not in _INLINE:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
        elif tag not in _INLINE:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    return " ".join(html.unescape("".join(parser.parts)).split())


def fetch_text(url: str) -> str:
    if not url.startswith("https://"):
        raise OSError(f"refusing to fetch a non-https URL: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "trellis-refresh-stages"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (https only, checked above)
        raw = response.read(5_000_000)
        charset = response.headers.get_content_charset() or "utf-8"
    return html_to_text(raw.decode(charset, errors="replace"))


_STAGE_WORDS = re.compile(
    r"generally available|general availability|\bGA\b|preview|pre-GA|early access|allowlist|\bbeta\b|\balpha\b",
    re.IGNORECASE,
)
_WINDOW = 400


def relevant_text(page: str) -> str:
    """The text handed to the model. Release-notes pages run to a megabyte, so a large page is reduced to
    the passages around launch-stage wording, each cut from the page unchanged."""
    if len(page) <= MAX_PAGE_CHARS:
        return page
    spans: list[list[int]] = []
    for m in _STAGE_WORDS.finditer(page):
        start, end = max(0, m.start() - _WINDOW), min(len(page), m.end() + _WINDOW)
        if spans and start <= spans[-1][1]:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    if not spans:
        return page[:MAX_PAGE_CHARS]
    out, used = [], 0
    for start, end in spans:
        piece = page[start:end]
        if used + len(piece) + 5 > MAX_PAGE_CHARS:
            break
        out.append(piece)
        used += len(piece) + 5
    return "\n...\n".join(out)


def _normalise(text: str) -> str:
    """Case and all whitespace are ignored when looking for a quote on a page."""
    return "".join(text.lower().split())


def check_stages(components: list[Component], llm: LLM, fetch: Callable[[str], str]) -> list[StageCheck]:
    """Read each component's source page again. Never raises: every problem becomes a `failed` check."""
    checks: list[StageCheck] = []
    for c in components:
        if c.stage is None:
            continue
        try:
            page = fetch(c.stage.source_url)
        except Exception as e:
            checks.append(StageCheck(c, "failed", reason=f"could not fetch {c.stage.source_url}: {e}"))
            continue
        try:
            reading = llm.read_stage(c.title, c.description, relevant_text(page))
        except Exception as e:
            checks.append(StageCheck(c, "failed", reason=f"the model could not read the page: {e}"))
            continue
        evidence = " ".join(reading.evidence.split())
        if reading.value not in STAGES:
            checks.append(StageCheck(c, "failed", reason="the page does not state a launch stage the model could find"))
        elif len(evidence) < MIN_EVIDENCE_CHARS or _normalise(evidence) not in _normalise(page):
            # The guard against an invented reading: the quoted sentence must really be on the page.
            checks.append(
                StageCheck(c, "failed", new_value=reading.value, evidence=evidence, reason="the model's quote is not on the page")
            )
        elif reading.value == c.stage.value:
            checks.append(StageCheck(c, "confirmed", new_value=reading.value, evidence=evidence))
        else:
            checks.append(StageCheck(c, "changed", new_value=reading.value, evidence=evidence))
    return checks


def write_stage(path: Path, value: str | None, verified_on: date) -> None:
    """Edit the top-level `stage:` block in place; every other byte of the file is preserved."""
    with path.open(encoding="utf-8", newline="") as f:
        lines = f.read().splitlines(keepends=True)
    try:
        start = next(i for i, line in enumerate(lines) if line.rstrip("\r\n") == "stage:")
    except StopIteration:
        raise ValueError(f"{path} has no stage block") from None
    seen_date = False
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.startswith(" "):
            break
        ending = line[len(line.rstrip("\r\n")) :]
        if value is not None and re.match(r"^  value:\s", line):
            lines[i] = f"  value: {value}{ending}"
        elif (m := re.match(r"^  verified_on:\s*(['\"]?)", line)) is not None:
            quote = m.group(1)
            lines[i] = f"  verified_on: {quote}{verified_on.isoformat()}{quote}{ending}"
            seen_date = True
    if not seen_date:
        raise ValueError(f"{path} has a stage block without verified_on")
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))


def refresh(
    catalogue: Catalogue,
    llm: LLM,
    io: IO,
    today: date,
    fetch: Callable[[str], str] | None = None,
    pack: str | None = None,
) -> int:
    packs = [p for p in catalogue.packs if pack is None or p.name == pack]
    if not packs:
        io.show(f"There is no pack named '{pack}'. Packs: {', '.join(p.name for p in catalogue.packs)}")
        return 2
    components = [c for p in packs for c in p.components]
    without = sum(1 for c in components if c.stage is None)
    io.show(f"Checking {len(components) - without} recorded launch stages against their source pages...")
    checks = check_stages(components, llm, fetch or fetch_text)

    changed = [c for c in checks if c.status == "changed"]
    confirmed = [c for c in checks if c.status == "confirmed"]
    failed = [c for c in checks if c.status == "failed"]

    for check in changed:
        c = check.component
        io.show(
            f"**{c.id}**: {c.stage.value} → {check.new_value}\n\n"
            f"> {check.evidence}\n\nSource: {c.stage.source_url}"
        )
        if io.ask_choice(f"Record {c.id} as {check.new_value}?", ["accept", "skip"]) == "accept":
            write_stage(c.source_file, check.new_value, today)

    if confirmed:
        io.show("Confirmed unchanged:\n" + "\n".join(f"- {c.component.id}: {c.new_value}" for c in confirmed))
        if io.ask_choice(f"Mark these {len(confirmed)} as verified on {today.isoformat()}?", ["yes", "no"]) == "yes":
            for check in confirmed:
                write_stage(check.component.source_file, None, today)

    if failed:
        io.show(
            "Could not check (left unchanged; verify these by hand):\n"
            + "\n".join(f"- {c.component.id}: {c.reason} ({c.component.stage.source_url})" for c in failed)
        )
    if without:
        io.show(f"{without} component{' has' if without == 1 else 's have'} no recorded stage and {'was' if without == 1 else 'were'} not checked.")
    return 0
