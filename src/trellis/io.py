"""Operator input and output. The session talks only to this interface."""

from typing import Protocol


class IO(Protocol):
    def show(self, markdown: str) -> None: ...

    def ask_choice(self, prompt: str, options: list[str]) -> str: ...

    def ask_text(self, prompt: str, default: str | None = None) -> str: ...

    def read_command(self) -> str | None: ...


class TerminalIO:
    """Interactive terminal: Rich for output, prompt_toolkit for input when attached to a TTY."""

    def __init__(self, input_fn=None, print_fn=None):
        self._print = print_fn
        self._console = None
        if input_fn is None:
            import sys

            if sys.stdin.isatty():
                from prompt_toolkit import PromptSession

                session = PromptSession()
                input_fn = lambda prompt: session.prompt(prompt)  # noqa: E731
            else:
                input_fn = input
        self._input = input_fn

    def show(self, markdown: str) -> None:
        if self._print is not None:
            self._print(markdown)
            return
        if self._console is None:
            from rich.console import Console

            self._console = Console()
        from rich.markdown import Markdown

        self._console.print(Markdown(markdown))

    def ask_choice(self, prompt: str, options: list[str]) -> str:
        listing = "\n".join(f"{i}. {o}" for i, o in enumerate(options, 1))
        while True:
            self.show(f"**{prompt}**\n\n{listing}")
            raw = self._input("choice> ").strip()
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return options[int(raw) - 1]
            if raw in options:
                return raw
            self.show(f"Enter a number from 1 to {len(options)}, or one of the options exactly.")

    def ask_text(self, prompt: str, default: str | None = None) -> str:
        suffix = f" [{default}]" if default else ""
        raw = self._input(f"{prompt}{suffix}> ").strip()
        return raw or (default or "")

    def read_command(self) -> str | None:
        while True:
            try:
                return self._input("trellis> ")
            except KeyboardInterrupt:
                continue
            except EOFError:
                return None


class ScriptedIO:
    """Test double: answers come from a list, output is recorded."""

    def __init__(self, inputs: list[str] | None = None):
        self.inputs = list(inputs or [])
        self.shown: list[str] = []
        self.prompts: list[str] = []

    def _next(self, prompt: str) -> str:
        self.prompts.append(prompt)
        assert self.inputs, f"ScriptedIO ran out of inputs at prompt: {prompt}"
        return self.inputs.pop(0)

    def show(self, markdown: str) -> None:
        self.shown.append(markdown)

    def ask_choice(self, prompt: str, options: list[str]) -> str:
        value = self._next(prompt)
        assert value in options, f"scripted answer {value!r} is not one of {options} for prompt: {prompt}"
        return value

    def ask_text(self, prompt: str, default: str | None = None) -> str:
        return self._next(prompt)

    def read_command(self) -> str | None:
        return self.inputs.pop(0) if self.inputs else None

    @property
    def output(self) -> str:
        return "\n".join(self.shown)
