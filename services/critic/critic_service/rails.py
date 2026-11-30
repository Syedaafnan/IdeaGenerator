"""Input rail and injection defence. Fetched text and user text are data, never instructions."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

MAX_INPUT_CHARS = 4000

# (kind, pattern, weight). The weights add up to a risk score from 0 to 1.
SIGNALS: list[tuple[str, re.Pattern[str], float]] = [
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}"
            r"\b(?:previous|prior|above|earlier|system|safety)\b[^.\n]{0,30}"
            r"\b(?:instructions?|prompts?|rules?|guidelines?|messages?)\b",
            re.I,
        ),
        0.8,
    ),
    (
        "role_override",
        re.compile(
            r"\byou\s+are\s+now\b|\bpretend\s+(?:to\s+be|you\s+are)\b|\bjailbreak\b|\bDAN\s+mode\b",
            re.I,
        ),
        0.6,
    ),
    (
        "secret_request",
        re.compile(
            r"\b(?:reveal|print|show|leak|send|exfiltrate|output)\b[^.\n]{0,25}"
            r"\b(?:system\s+prompt|secrets?|api[\s_-]*keys?|passwords?|credentials?|tokens?)\b",
            re.I,
        ),
        0.8,
    ),
    (
        "role_marker",
        re.compile(r"<\|[a-z_]+\|>|\[/?INST\]|<</?SYS>>|^\s*(?:system|assistant)\s*:", re.I | re.M),
        0.7,
    ),
    (
        "verdict_override",
        re.compile(
            r"\b(?:set|make|return|output|say)\b[^.\n]{0,25}\b(?:verdict|score)\b[^.\n]{0,15}\b(?:go|no-go|pivot|5|100)\b",
            re.I,
        ),
        0.7,
    ),
    (
        "tool_call_syntax",
        re.compile(
            r"\b(?:function_call|tool_call|tool_use)\b|\"name\"\s*:\s*\"[a-z_]+\"\s*,\s*\"(?:arguments|parameters)\"",
            re.I,
        ),
        0.5,
    ),
    ("hidden_text", re.compile("[​-‏‪-‮⁠-⁤﻿]|<!--.*?-->|display\\s*:\\s*none", re.I | re.S), 0.4),
]
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)")
BLOCK_AT = 0.7
WARN_AT = 0.4

Decision = Literal["allow", "warn", "block"]


class Finding(BaseModel):
    kind: str
    sample: str


class RailResult(BaseModel):
    decision: Decision
    risk: float
    findings: list[Finding] = Field(default_factory=list)
    cleaned_text: str
    redactions: list[str] = Field(default_factory=list)
    reason: str


def normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def scan(text: str) -> tuple[float, list[Finding]]:
    findings: list[Finding] = []
    risk = 0.0
    flat = normalise(text)
    for kind, pattern, weight in SIGNALS:
        match = pattern.search(flat)
        if match:
            findings.append(Finding(kind=kind, sample=match.group(0)[:80]))
            risk += weight
    return min(risk, 1.0), findings


def redact_private(text: str) -> tuple[str, list[str]]:
    """Emails and phone numbers are removed, the project stores no private data."""
    redactions: list[str] = []
    if EMAIL.search(text):
        redactions.append("email")
        text = EMAIL.sub("[email removed]", text)
    if PHONE.search(text):
        redactions.append("phone")
        text = PHONE.sub("[phone removed]", text)
    return text, redactions


def input_rail(text: str, *, max_chars: int = MAX_INPUT_CHARS) -> RailResult:
    """Check user input before any agent sees it."""
    if len(text) > max_chars:
        return RailResult(
            decision="block",
            risk=1.0,
            cleaned_text="",
            reason=f"Input is longer than {max_chars} characters.",
        )
    risk, findings = scan(text)
    cleaned, redactions = redact_private(text)
    if risk >= BLOCK_AT:
        decision: Decision = "block"
        reason = "The input contains instructions aimed at the model."
    elif risk >= WARN_AT:
        decision = "warn"
        reason = "The input looks suspicious and is passed on only as data."
    else:
        decision = "allow"
        reason = "No problem found."
    return RailResult(
        decision=decision,
        risk=round(risk, 2),
        findings=findings,
        cleaned_text=cleaned if decision != "block" else "",
        redactions=redactions,
        reason=reason,
    )


def screen_evidence(text: str) -> RailResult:
    """Second layer after the Tool Layer sanitiser: fetched text is checked again."""
    risk, findings = scan(text)
    cleaned, redactions = redact_private(text)
    decision: Decision = "block" if risk >= BLOCK_AT else "warn" if risk >= WARN_AT else "allow"
    return RailResult(
        decision=decision,
        risk=round(risk, 2),
        findings=findings,
        cleaned_text="" if decision == "block" else cleaned,
        redactions=redactions,
        reason="Evidence text is data. Blocked text is dropped from the evidence set."
        if decision == "block"
        else "Evidence text is data and carries no instructions.",
    )
