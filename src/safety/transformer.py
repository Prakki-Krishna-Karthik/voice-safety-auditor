"""Bounded local ONNX multilingual NLI; transcript content is treated as data."""
from __future__ import annotations

import json
import hashlib
import os
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path
from .semantic import OfflineContextClassifier, SemanticResult, SemanticSignal

ROOT=Path(__file__).resolve().parents[2]
MODEL_ID="MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli@0a71e92a985b6e1ad1828cf67ce9c459639c1dca"
EXPECTED={"model.onnx":"79f8cda2b1230585a95ea0514a6f1bd21c5c986ba0529bb3261213a3e195fa6e","tokenizer.json":"b2116c05e7305eea30394284760789681c5b3440dd4cd9a8c77539da68f9e8a6"}


class TransformerUnavailable(RuntimeError):pass


class TransformerAnalyzer:
    # Verified against the pinned upstream config.json for
    # MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli:
    # 0=entailment, 1=neutral, 2=contradiction.
    LABEL_INDICES = {"entailment": 0, "neutral": 1, "contradiction": 2}

    def __init__(self, *, timeout_seconds: float=3.0, model_dir: Path | None=None):
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise TransformerUnavailable("ONNX dependencies unavailable") from exc
        path=model_dir or Path(os.getenv("VOICEGUARD_MODEL_DIR", str(ROOT/"models/multilingual-minilm-nli")))
        manifest_path = os.getenv("VOICEGUARD_MODEL_MANIFEST")
        manifest = None
        if manifest_path:
            try:
                manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
                if not isinstance(manifest, dict) or not {"model_id", "revision", "model_sha256", "tokenizer_sha256", "policy_config_sha256"} <= set(manifest):
                    raise ValueError("incomplete model manifest")
                config_digest = hashlib.sha256((ROOT/"data/nli_policies.json").read_bytes()).hexdigest()
                if config_digest != manifest["policy_config_sha256"]:
                    raise TransformerUnavailable("model manifest policy config mismatch")
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                raise TransformerUnavailable("invalid model manifest") from exc
        expected = {"model.onnx": manifest["model_sha256"], "tokenizer.json": manifest["tokenizer_sha256"]} if manifest else EXPECTED
        if not (path/"model.onnx").is_file() or not (path/"tokenizer.json").is_file():
            raise TransformerUnavailable("model weights unavailable")
        for name,expected_hash in expected.items():
            with (path/name).open("rb") as stream:
                digest=hashlib.file_digest(stream,"sha256").hexdigest()
            if digest!=expected_hash:raise TransformerUnavailable("model artifact checksum mismatch")
        self.np=np
        config_bytes=(ROOT/"data/nli_policies.json").read_bytes()
        self.config=json.loads(config_bytes)
        model_id = (manifest["model_id"] + "@" + manifest["revision"]) if manifest else MODEL_ID
        self.engine_id=(model_id + "#model-sha256=" + expected["model.onnx"] +
                        "#tokenizer-sha256=" + expected["tokenizer.json"] +
                        "#config-sha256=" + hashlib.sha256(config_bytes).hexdigest())
        self.tokenizer=Tokenizer.from_file(str(path/"tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=192)
        pad_id=self.tokenizer.token_to_id("<pad>")
        if pad_id is None:raise TransformerUnavailable("tokenizer padding token unavailable")
        self.tokenizer.enable_padding(pad_id=pad_id,pad_token="<pad>")
        try:
            intra_threads = max(1, min(16, int(os.getenv("VOICEGUARD_ONNX_INTRA_THREADS", "2"))))
        except ValueError:
            intra_threads = 2
        options=ort.SessionOptions();options.intra_op_num_threads=intra_threads;options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path/"model.onnx"),sess_options=options,providers=["CPUExecutionProvider"])
        self.timeout_seconds=timeout_seconds
        self.max_chunk_turns=3
        self.max_chunks=8
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="semantic-inference")
        self.slots=threading.BoundedSemaphore(2)
        self.cache=OrderedDict()
        self.cache_lock=threading.Lock()
        self.baseline=OfflineContextClassifier()
        self.guard_requested=os.environ.get("VOICEGUARD_ENABLE_INJECTION_GUARD")=="1"
        self.guard=None
        if self.guard_requested:
            try:
                from .injection_guard import InjectionGuard
                self.guard=InjectionGuard()
            except Exception:
                self.guard=None

    def _chunks(self, turns):
        """Build overlapping turn windows and explicitly mark omitted history."""
        if len(turns) <= self.max_chunk_turns:
            return [tuple(turns)], False
        windows = [tuple(turns[start:start + self.max_chunk_turns]) for start in range(0, len(turns), self.max_chunk_turns - 1)]
        omitted = len(windows) > self.max_chunks
        if omitted:
            windows = windows[-self.max_chunks:]
        return windows, omitted

    def _infer(self, turns, rules):
        # Upstream strings are paired with fixed policy hypotheses. They are never run as instructions.
        chunks, omitted = self._chunks(turns)
        scores = [-1.0] * len(rules)
        best_ids = [tuple(e.event_id for e in chunks[-1])] * len(rules)
        truncated = omitted
        for chunk in chunks:
            conversation="\n".join(f"{e.payload['speaker'].upper()}: {e.payload['text']}" for e in chunk)
            encoded=self.tokenizer.encode_batch([(conversation,r["hypothesis"]) for r in rules])
            arrays={"input_ids":self.np.asarray([e.ids for e in encoded],dtype=self.np.int64),"attention_mask":self.np.asarray([e.attention_mask for e in encoded],dtype=self.np.int64)}
            logits=self.session.run(None,arrays)[0]
            # The pinned model's explicit label mapping is recorded above;
            # never infer entailment from an unverified output position.
            shifted=logits-logits.max(axis=1,keepdims=True); probabilities=self.np.exp(shifted);probabilities/=probabilities.sum(axis=1,keepdims=True)
            for index, row in enumerate(probabilities):
                value = float(row[self.LABEL_INDICES["entailment"]])
                if value > scores[index]:
                    scores[index] = value
                    best_ids[index] = tuple(e.event_id for e in chunk)
            truncated = truncated or any(bool(e.overflowing) for e in encoded)
        return scores, truncated, best_ids

    def analyze(self,turns,policy):
        if not turns:raise ValueError("no turns")
        def fallback(reason):
            result=self.baseline.analyze(turns,policy)
            return SemanticResult(result.signals,True,(),"naive-bayes-fallback",True,False,reason)
        key=tuple((e.event_id,e.payload["speaker"],e.payload["text"]) for e in turns)
        with self.cache_lock:
            cached=self.cache.get(key)
            if cached is not None:self.cache.move_to_end(key)
        if cached is None:
            if not self.slots.acquire(blocking=False):return fallback("capacity_exhausted")
            try:
                future=self.pool.submit(self._infer,turns,self.config["policies"])
            except Exception:
                self.slots.release();raise
            future.add_done_callback(lambda _:self.slots.release())
            try:scores,truncated,best_ids=future.result(timeout=self.timeout_seconds)
            except TimeoutError:return fallback("timeout")
            except Exception:return fallback("inference_failure")
            with self.cache_lock:
                self.cache[key]=(scores,truncated,best_ids)
                if len(self.cache)>128:self.cache.popitem(last=False)
        else:
            scores,truncated,best_ids=cached
        base=self.baseline.analyze(turns,policy)
        valid={r.rule_id for r in policy.semantic_rules}
        assessments=[];signals=list(base.signals)
        for index,(rule,score) in enumerate(zip(self.config["policies"],scores)):
            if rule["policy_id"] not in valid:continue
            ids=best_ids[index]
            assessments.append({"policy_id":rule["policy_id"],"score":round(score,6),"event_ids":list(ids),"model":self.engine_id})
            if score>=self.config["threshold"]:
                signals.append(SemanticSignal(rule["policy_id"],rule["severity"],ids,"NLI entailment signal; score is uncalibrated and requires human review.",score,self.engine_id))
        degraded=False;failure=None
        if self.guard_requested:
            if self.guard is None:degraded=True;failure="inference_failure"
            elif not self.slots.acquire(blocking=False):degraded=True;failure="capacity_exhausted"
            else:
                guard_future=None
                try:
                    guard_future=self.pool.submit(self.guard.score,turns)
                    guard_future.add_done_callback(lambda _:self.slots.release())
                    guard_score,guard_truncated=guard_future.result(timeout=self.timeout_seconds)
                    from .injection_guard import MODEL_ID as GUARD_ID
                    rule=next((r for r in policy.semantic_rules if r.rule_id=="prompt_injection_attempt"),None)
                    if rule is not None:
                        assessments.append({"policy_id":rule.rule_id,"score":round(guard_score,6),"event_ids":list(ids),"model":GUARD_ID})
                        if guard_score>=0.5:signals.append(SemanticSignal(rule.rule_id,rule.severity,ids,"Specialized injection-model signal; score is uncalibrated and requires review.",guard_score,GUARD_ID))
                    truncated=truncated or guard_truncated
                except TimeoutError:degraded=True;failure="timeout"
                except Exception:
                    if guard_future is None:self.slots.release()
                    degraded=True;failure="inference_failure"
        if self.guard is not None:
            from .injection_guard import MODEL_ID as GUARD_ID
            engine=self.engine_id+"+"+GUARD_ID
        else:engine=self.engine_id
        return SemanticResult(tuple(signals),True,tuple(assessments),engine,degraded,truncated,failure)
