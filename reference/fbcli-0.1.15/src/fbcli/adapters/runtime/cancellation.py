"""Cancellation token and signal coordination."""

from __future__ import annotations

from fbcli.domain.errors import CommandError


class CancellationToken:
    """Cooperative cancellation token checking active run state."""

    def __init__(self) -> None:
        self._cancelled = False

    @property
    def is_cancelled(self) -> bool:
        """Return True if cancellation has been requested."""
        return self._cancelled

    def request_cancel(self) -> None:
        """Signal that active operations should abort."""
        self._cancelled = True

    def check_active(self) -> None:
        """Raise CommandError if cancellation has been requested."""
        if self._cancelled:
            raise CommandError(
                code="CANCELLED",
                message="Operation cancelled by user",
                exit_code=130,
            )
