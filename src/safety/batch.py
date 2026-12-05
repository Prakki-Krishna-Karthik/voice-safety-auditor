from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from typing import Any, Iterable, Iterator, Mapping
from .store import AuditStore


def ingest_batch(store: AuditStore, events: Iterable[Mapping[str, Any]], *, workers: int = 4, max_pending: int = 32) -> Iterator[dict[str, str]]:
    """Lazily submit bounded chunks, retaining input order of per-event results."""
    if not 1 <= workers <= 32 or not 1 <= max_pending <= 1024:
        raise ValueError("workers or max_pending outside allowed range")
    source = iter(events)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            chunk = list(islice(source, max_pending))
            if not chunk:
                return
            yield from pool.map(store.ingest, chunk)
