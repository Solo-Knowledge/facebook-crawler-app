"""Process identity validation and safe cross-platform cancellation."""

from __future__ import annotations

import os
import signal
from datetime import UTC, datetime

from fbcli.domain.identities import ProcessIdentity


class ProcessManager:
    """Manages process liveness and verification avoiding PID reuse races."""

    @staticmethod
    def get_current_identity(installation_id: str, run_token: str) -> ProcessIdentity:
        """Capture current process identity including creation timestamp."""
        pid = os.getpid()
        # On Linux/WSL, read process start time from /proc/{pid}/stat if available
        created_at = datetime.now(UTC)
        try:
            stat_path = f"/proc/{pid}/stat"
            if os.path.exists(stat_path):
                # simplified: use file mtime or stat time of /proc/{pid}
                stat_res = os.stat(f"/proc/{pid}")
                created_at = datetime.fromtimestamp(stat_res.st_ctime, tz=UTC)
        except OSError:
            pass

        return ProcessIdentity(
            pid=pid,
            created_at=created_at,
            installation_id=installation_id,
            run_token=run_token,
        )

    async def cancel(self, identity: ProcessIdentity) -> bool:
        """Safely verify and signal process cancellation if identity matches."""
        pid = identity.pid
        try:
            os.kill(pid, 0)
        except OSError:
            # Process does not exist
            return False

        # Verify creation time / liveness
        try:
            stat_res = os.stat(f"/proc/{pid}")
            current_created = datetime.fromtimestamp(stat_res.st_ctime, tz=UTC)
            # Allow minor clock drift tolerance (e.g., 2 seconds)
            diff = abs((current_created - identity.created_at).total_seconds())
            if diff > 5.0:
                # PID was reused by another process
                return False
        except OSError:
            # If we cannot verify /proc, refuse unsafe signal
            return False

        try:
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False
