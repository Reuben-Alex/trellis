"""Operator input and output. The session talks only to this interface."""

from typing import Protocol


class IO(Protocol):
    def show(self, markdown: str) -> None: ...

    def ask_choice(self, prompt: str, options: list[str]) -> str: ...

    def ask_text(self, prompt: str, default: str | None = None) -> str: ...

    def read_command(self) -> str | None: ...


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
