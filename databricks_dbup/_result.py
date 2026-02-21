"""Result object returned by :meth:`DatabricksRunner.run`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RunResult:
    """Summary of a migration run.

    Attributes
    ----------
    successful:
        ``True`` when every script executed without error.
    scripts_run:
        Names of scripts that were executed during this run (tracked
        scripts applied for the first time, plus all untracked scripts).
    scripts_skipped:
        Names of tracked scripts that were skipped because they already
        appeared in the journal.
    error:
        The exception that caused the run to abort, or ``None`` if the
        run completed successfully.
    """

    successful: bool = True
    scripts_run: list[str] = field(default_factory=list)
    scripts_skipped: list[str] = field(default_factory=list)
    error: Exception | None = None
