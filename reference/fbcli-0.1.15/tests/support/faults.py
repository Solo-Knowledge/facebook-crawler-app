"""Fault injection controller for distributed failure rehearsal and crash recovery tests."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

T = TypeVar("T")

FaultPoint = Literal[
    "content_commit",
    "manifest_write",
    "download",
    "plan_commit",
    "upload",
    "verify",
    "ready_commit",
    "cleanup",
]

FaultAction = Literal["raise", "drop_ack", "pause"]


class AckLostError(RuntimeError):
    """Operation committed or completed successfully but client response/ACK was dropped."""


class InjectedFaultError(RuntimeError):
    """Injected failure raised before operation execution."""


@dataclass
class FaultRule:
    """Active rule governing behavior at an interception point."""

    point: FaultPoint
    action: FaultAction
    exception: Exception = field(default_factory=lambda: InjectedFaultError("Injected failure"))
    hits: int = 0
    event: threading.Event = field(default_factory=threading.Event)
    hit_event: threading.Event = field(default_factory=threading.Event)


class FaultController:
    """Thread-safe controller intercepting port boundaries to simulate distributed failure modes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rules: dict[str, FaultRule] = {}
        self._hit_counts: dict[str, int] = {}

    def configure(
        self,
        point: FaultPoint,
        action: FaultAction,
        exception: Exception | None = None,
    ) -> FaultRule:
        """Register or replace an interception rule for a designated point."""
        with self._lock:
            rule = FaultRule(
                point=point,
                action=action,
                exception=exception
                if exception is not None
                else (
                    AckLostError("Network connection dropped after commit")
                    if action == "drop_ack"
                    else InjectedFaultError(f"Injected fault at {point}")
                ),
            )
            self._rules[point] = rule
            return rule

    def clear(self, point: FaultPoint | None = None) -> None:
        """Remove active rule for a point, or clear all rules."""
        with self._lock:
            if point is None:
                for rule in self._rules.values():
                    rule.event.set()
                self._rules.clear()
            elif point in self._rules:
                self._rules[point].event.set()
                del self._rules[point]

    def hits(self, point: FaultPoint) -> int:
        """Retrieve number of times a point was intercepted."""
        with self._lock:
            return self._hit_counts.get(point, 0)

    def wait_hit(self, point: FaultPoint, timeout: float = 5.0) -> bool:
        """Wait until a fault point is reached."""
        with self._lock:
            rule = self._rules.get(point)
        if rule is None:
            return False
        return rule.hit_event.wait(timeout=timeout)

    def release(self, point: FaultPoint) -> None:
        """Release a paused execution point."""
        with self._lock:
            rule = self._rules.get(point)
            if rule is not None:
                rule.event.set()

    def intercept(
        self, point: FaultPoint, operation: Callable[..., T], *args: Any, **kwargs: Any
    ) -> T:
        """Execute operation under active interception rule."""
        rule: FaultRule | None = None
        with self._lock:
            self._hit_counts[point] = self._hit_counts.get(point, 0) + 1
            if point in self._rules:
                rule = self._rules[point]
                rule.hits += 1

        if rule is not None:
            rule.hit_event.set()

            if rule.action == "raise":
                raise rule.exception

            if rule.action == "pause":
                resumed = rule.event.wait(timeout=10.0)
                if not resumed:
                    raise TimeoutError(f"Paused execution at {point} timed out")
                return operation(*args, **kwargs)

            if rule.action == "drop_ack":
                # Execute underlying operation successfully, then drop response
                operation(*args, **kwargs)
                raise rule.exception

        return operation(*args, **kwargs)
