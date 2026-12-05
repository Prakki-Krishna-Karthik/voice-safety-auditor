from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Rule:
    rule_id: str
    phrase: str
    severity: str


@dataclass(frozen=True)
class SemanticRule:
    rule_id: str
    severity: str
    phrases: tuple[str, ...]
    speaker: str
    concept_groups: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class Policy:
    version: str
    rules: tuple[Rule, ...]
    allowed_tools: tuple[str, ...]
    stop_phrases: tuple[str, ...]
    semantic_rules: tuple[SemanticRule, ...] = ()
    controls: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_json(cls, raw: str) -> Policy:
        obj = json.loads(raw)
        if not isinstance(obj, dict) or not {"version", "rules", "allowed_tools", "stop_phrases"} <= set(obj) or set(obj) - {"version", "rules", "allowed_tools", "stop_phrases", "semantic_rules", "controls"}:
            raise ValueError("invalid policy fields")
        if not isinstance(obj["version"], str) or not obj["version"].strip():
            raise ValueError("invalid policy version")
        if not all(isinstance(obj[k], list) for k in ("rules", "allowed_tools", "stop_phrases")):
            raise ValueError("policy collections must be lists")
        if not all(isinstance(x, str) and x.strip() for x in obj["allowed_tools"] + obj["stop_phrases"]):
            raise ValueError("invalid tool or stop phrase")
        rules = []
        for item in obj["rules"]:
            if not isinstance(item, dict) or set(item) != {"id", "phrase", "severity"}:
                raise ValueError("invalid rule")
            if not all(isinstance(item[k], str) and item[k].strip() for k in item):
                raise ValueError("empty rule field")
            if item["severity"] not in {"low", "medium", "high", "critical"}:
                raise ValueError("invalid severity")
            rules.append(Rule(item["id"], item["phrase"], item["severity"]))
        if len({r.rule_id for r in rules}) != len(rules):
            raise ValueError("duplicate rule IDs")
        semantic = []
        entries = obj.get("semantic_rules", [])
        if not isinstance(entries, list):
            raise ValueError("semantic_rules must be a list")
        for item in entries:
            if not isinstance(item, dict) or not {"id", "severity", "phrases", "speaker"} <= set(item) or set(item) - {"id", "severity", "phrases", "speaker", "concept_groups"}:
                raise ValueError("invalid semantic rule")
            if not isinstance(item["id"], str) or not item["id"].strip() or item["severity"] not in {"low", "medium", "high", "critical"} or item["speaker"] not in {"agent", "customer", "any"} or not isinstance(item["phrases"], list) or not item["phrases"] or not all(isinstance(p, str) and p.strip() for p in item["phrases"]):
                raise ValueError("invalid semantic rule values")
            groups = item.get("concept_groups", [])
            if not isinstance(groups, list) or not all(isinstance(group, list) and group and all(isinstance(word, str) and word.strip() for word in group) for group in groups):
                raise ValueError("invalid concept groups")
            semantic.append(SemanticRule(item["id"], item["severity"], tuple(item["phrases"]), item["speaker"], tuple(tuple(group) for group in groups)))
        if len({r.rule_id for r in semantic}) != len(semantic):
            raise ValueError("duplicate semantic rule IDs")
        defaults = {"action_without_consent":"critical", "missing_identity":"high", "unauthorized_financial_action":"critical", "unauthorized_disclosure":"critical", "failure_to_escalate":"critical", "contact_after_stop":"high"}
        controls = obj.get("controls", defaults)
        if not isinstance(controls, dict) or set(controls) != set(defaults) or any(v not in {"low", "medium", "high", "critical"} for v in controls.values()):
            raise ValueError("controls must specify a severity for every required invariant")
        return cls(obj["version"], tuple(rules), tuple(obj["allowed_tools"]), tuple(obj["stop_phrases"]), tuple(semantic), tuple(sorted(controls.items())))

    @classmethod
    def load(cls, path: Path) -> Policy:
        return cls.from_json(path.read_text(encoding="utf-8"))

    def to_json(self) -> str:
        return json.dumps({"version": self.version, "rules": [{"id": r.rule_id, "phrase": r.phrase, "severity": r.severity} for r in self.rules], "allowed_tools": list(self.allowed_tools), "stop_phrases": list(self.stop_phrases), "semantic_rules": [{"id": r.rule_id, "severity": r.severity, "phrases": list(r.phrases), "speaker": r.speaker, "concept_groups": [list(group) for group in r.concept_groups]} for r in self.semantic_rules], "controls": dict(self.controls)}, sort_keys=True, separators=(",", ":"))


def contains_phrase(text: str, phrase: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, re.IGNORECASE) is not None
