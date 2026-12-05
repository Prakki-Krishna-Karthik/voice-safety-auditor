"""Process-isolated transformer adapter.

The parent process owns the safety decision. A model worker can be terminated on
timeout without leaving a native ONNX thread stuck inside the API/queue worker.
Container memory/CPU limits remain deployment controls; Windows cannot enforce a
portable per-process RSS limit from Python alone.
"""
from __future__ import annotations

import atexit
import multiprocessing as mp
import os
import queue
import threading
from dataclasses import asdict

from .models import Event
from .policy import Policy
from .semantic import SemanticResult, SemanticSignal


def _child_loop(requests, responses, model_dir: str | None, max_requests: int) -> None:
    from .transformer import TransformerAnalyzer

    try:
        analyzer = TransformerAnalyzer(model_dir=None if model_dir is None else __import__("pathlib").Path(model_dir))
    except Exception as exc:
        responses.put((0, {"startup_error": type(exc).__name__ + ": " + str(exc)}))
        return
    responses.put((0, {"ready": True}))
    handled = 0
    while handled < max_requests:
        item = requests.get()
        if item is None:
            return
        request_id, raw_turns, raw_policy = item
        try:
            turns = tuple(Event.parse(value) for value in raw_turns)
            policy = Policy.from_json(raw_policy)
            result = analyzer.analyze(turns, policy)
            responses.put((request_id, {"signals": [asdict(signal) for signal in result.signals], "uncertain": result.uncertain,
                                        "assessments": list(result.assessments), "engine": result.engine,
                                        "degraded": result.degraded, "truncated": result.truncated,
                                        "degradation_reason": result.degradation_reason, "error": None}))
        except Exception as exc:
            responses.put((request_id, {"error": type(exc).__name__ + ": " + str(exc)}))
        handled += 1


class ProcessIsolatedAnalyzer:
    def __init__(self, *, timeout_seconds: float = 3.0, startup_timeout_seconds: float | None = None, model_dir=None, max_requests: int = 100):
        if timeout_seconds <= 0 or max_requests <= 0:
            raise ValueError("timeout and max_requests must be positive")
        self.timeout_seconds = timeout_seconds
        self.startup_timeout_seconds = startup_timeout_seconds if startup_timeout_seconds is not None else float(os.getenv("VOICEGUARD_INFERENCE_STARTUP_TIMEOUT_SECONDS", "30"))
        if self.startup_timeout_seconds <= 0:
            raise ValueError("startup timeout must be positive")
        self.model_dir = None if model_dir is None else str(model_dir)
        self.max_requests = max_requests
        self._ctx = mp.get_context("spawn")
        self._requests = self._ctx.Queue(maxsize=2)
        self._responses = self._ctx.Queue(maxsize=2)
        self._process = None
        self._lock = threading.Lock()
        self._counter = 0
        atexit.register(self.close)

    def _start(self) -> None:
        if self._process is not None and self._process.is_alive():
            return
        self._process = self._ctx.Process(target=_child_loop, args=(self._requests, self._responses, self.model_dir, self.max_requests), daemon=True)
        self._process.start()
        response_id, payload = self._responses.get(timeout=self.startup_timeout_seconds)
        if response_id != 0 or not payload.get("ready"):
            self._stop()
            raise RuntimeError(payload.get("startup_error", "inference worker failed during startup"))

    def _stop(self) -> None:
        process = self._process
        self._process = None
        if process is not None and process.is_alive():
            process.terminate()
            process.join(timeout=1)

    def close(self) -> None:
        with self._lock:
            self._stop()
            for value in (self._requests, self._responses):
                try:
                    value.close()
                    value.join_thread()
                except Exception:
                    pass

    def analyze(self, turns, policy):
        # Avoid loading a second model in the parent. The process adapter only
        # returns a conservative degraded result when the child is unavailable.
        def degraded(reason):
            return SemanticResult((), True, (), "process-isolated-fallback", True, False, reason)

        with self._lock:
            try:
                self._start()
                self._counter += 1
                request_id = self._counter
                raw_turns = [asdict(event) for event in turns]
                self._requests.put((request_id, raw_turns, policy.to_json()), timeout=self.timeout_seconds)
                while True:
                    response_id, payload = self._responses.get(timeout=self.timeout_seconds)
                    if response_id != request_id:
                        continue
                    if payload.get("error"):
                        self._stop()
                        return degraded("inference_failure")
                    signals = tuple(SemanticSignal(**signal) for signal in payload["signals"])
                    return SemanticResult(signals, bool(payload["uncertain"]), tuple(payload["assessments"]), payload["engine"], bool(payload["degraded"]), bool(payload["truncated"]), payload.get("degradation_reason"))
            except (queue.Empty, TimeoutError):
                self._stop()
                return degraded("timeout")
            except Exception:
                self._stop()
                return degraded("inference_failure")
