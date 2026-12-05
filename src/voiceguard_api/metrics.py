from __future__ import annotations

import threading
from collections import defaultdict


class Metrics:
    """Small dependency-free counter registry with Prometheus text output."""

    def __init__(self):
        self._lock = threading.Lock()
        self._counters: dict[str, int] = defaultdict(int)

    def inc(self, name: str, value: int = 1) -> None:
        with self._lock:
            self._counters[name] += value

    def render(self) -> str:
        with self._lock:
            rows = [f"# TYPE {name} counter\n{name} {value}" for name, value in sorted(self._counters.items())]
        return "\n".join(rows) + ("\n" if rows else "")
