"""Error types shared by the CLI adapter and the workflows."""

from __future__ import annotations


class LoreError(Exception):
    """A failure that can be shown directly to the user.

    ``summary`` is the short, actionable line for the panel; ``detail`` keeps
    the more technical output from Lore for a tooltip or the details
    expander.  ``code`` is Lore's numeric error code when one was reported.
    """

    def __init__(self, summary: str, detail: str = "", code: int | None = None):
        super().__init__(summary if not detail else f"{summary}\n{detail}")
        self.summary = summary
        self.detail = detail.strip()
        self.code = code

    def user_message(self) -> str:
        if not self.detail:
            return self.summary
        return f"{self.summary}\n{self.detail}"


class OperationCancelled(Exception):
    """Raised when the user cancels a running Lore operation."""

    def __init__(self, summary: str):
        super().__init__(summary)
        self.summary = summary
