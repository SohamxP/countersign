"""Per-job counters, never prompts, message text, provider errors or credentials."""

from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class Trace:
    tools: list[str] = field(default_factory=list)
    requests: int = 0
    retries: int = 0
    switches: int = 0
    models: list[str] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    events: list[str] = field(default_factory=list)
    stopped: str | None = None

    def summary(self):
        return " ".join(
            [
                f"requests={self.requests}",
                f"retries={self.retries}",
                f"switches={self.switches}",
                *self.events,
            ]
        )[:800]


current: ContextVar[Trace | None] = ContextVar("job_trace", default=None)


def note(code):
    """Only static codes, backend policy blockers and validated enum values."""
    trace = current.get()
    if trace is not None:
        trace.events.append(code)
