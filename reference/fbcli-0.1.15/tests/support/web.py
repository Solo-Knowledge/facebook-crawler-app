"""Local loopback HTTP server fixture for web and interactive tests."""

from __future__ import annotations

import contextlib
import functools
import http.server
import socketserver
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FixtureSite:
    """Ephemeral loopback site for fixture testing."""

    base_url: str
    scenario: str
    root_path: Path
    request_counts: dict[str, int] = field(default_factory=dict)
    requests_log: list[str] = field(default_factory=list)
    requests_headers: list[dict[str, str]] = field(default_factory=list)

    @property
    def total_requests(self) -> int:
        return len(self.requests_log)


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _TrackingRequestHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP handler tracking request paths, counts, and headers."""

    site: FixtureSite

    def do_GET(self) -> None:
        self.site.requests_log.append(self.path)
        self.site.requests_headers.append(dict(self.headers))
        self.site.request_counts[self.path] = self.site.request_counts.get(self.path, 0) + 1

        if self.path.startswith("/api/stream-no-length"):
            # Stream payload without Content-Length header
            payload = b"STREAMED-WITHOUT-CONTENT-LENGTH-BYTE-CAP-TEST" * 10
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            self.wfile.write(payload)
            return

        if self.path.startswith("/api/redirect-foreign"):
            # Redirect to target location specified in query string
            from urllib.parse import parse_qs, urlsplit

            query = parse_qs(urlsplit(self.path).query)
            target = query.get("to", ["/"])[0]
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()
            return

        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        # Suppress standard logging to keep test output clean
        pass


@contextlib.contextmanager
def local_site(scenario: str, root_path: Path | None = None) -> Iterator[FixtureSite]:
    """Provide a thread-safe loopback HTTP server bound to an ephemeral port."""
    if root_path is None:
        root_path = Path(__file__).resolve().parents[1] / "fixtures"

    site = FixtureSite(
        base_url="",
        scenario=scenario,
        root_path=root_path,
    )

    handler_class = functools.partial(
        _TrackingRequestHandler,
        directory=str(root_path),
    )
    # Bind site instance to handler class
    _TrackingRequestHandler.site = site

    server = _ThreadingHTTPServer(("127.0.0.1", 0), handler_class)
    port = server.server_address[1]
    site.base_url = f"http://127.0.0.1:{port}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield site
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)
