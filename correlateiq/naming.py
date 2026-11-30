"""Namer interface and RuleBasedNamer implementation (offline, deterministic)."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from correlateiq.config import NamingConfig
from correlateiq.model import Request


class Namer(ABC):
    """Extension point for naming JMeter elements (RuleBasedNamer in MVP; LlmNamer later)."""

    @abstractmethod
    def name_transaction(
        self, index_1based: int, first_request: Request, override_name: str | None = None
    ) -> str:
        """Return the Transaction Controller name."""

    @abstractmethod
    def name_sampler(self, tx_index_1based: int, seq_1based: int, request: Request) -> str:
        """Return the HTTP Sampler name."""

    @abstractmethod
    def name_extractor(self, var_name: str) -> str:
        """Return the Extractor post-processor name."""

    @abstractmethod
    def name_assertion(self, check_name: str) -> str:
        """Return the Response Assertion name."""

    @abstractmethod
    def name_csv(self, filename: str) -> str:
        """Return the CSV Data Set Config name."""

    @abstractmethod
    def name_timer(self, action: str) -> str:
        """Return the Constant Timer name."""


def derive_action_from_path(path: str) -> str:
    """Derive a PascalCase action label from a URL path (e.g. /search/results -> SearchResults)."""
    if not path or path == "/":
        return "Home"
    raw_segments = [s for s in path.split("/") if s]
    words: list[str] = []
    for seg in raw_segments:
        if seg.startswith("${") and seg.endswith("}"):
            continue
        if seg.isdigit():
            continue
        for token in re.split(r"[-_.\s]+", seg):
            clean = re.sub(r"[^a-zA-Z0-9]", "", token)
            if clean:
                words.append(clean[:1].upper() + clean[1:])
    return "".join(words) or "Step"


class RuleBasedNamer(Namer):
    """Deterministic pattern-driven namer using NamingConfig."""

    def __init__(self, config: NamingConfig | None = None) -> None:
        self.config = config or NamingConfig()

    def name_transaction(
        self, index_1based: int, first_request: Request, override_name: str | None = None
    ) -> str:
        action = (override_name or "").strip() or derive_action_from_path(first_request.path)
        action = re.sub(r"\s+", "", action)
        return self.config.transaction_pattern.format(
            nn=f"{index_1based:02d}",
            Action=action,
            action=action,
        )

    def name_sampler(self, tx_index_1based: int, seq_1based: int, request: Request) -> str:
        clean_path = request.path.lstrip("/") or "/"
        return self.config.sampler_pattern.format(
            tg=self.config.thread_group_name,
            thread_group=self.config.thread_group_name,
            nn=f"{tx_index_1based:02d}",
            seq=f"{seq_1based:02d}",
            METHOD=request.method.upper(),
            method=request.method.upper(),
            path=clean_path,
            raw_path=request.path,
        )

    def name_extractor(self, var_name: str) -> str:
        return self.config.extractor_pattern.format(varName=var_name, var_name=var_name)

    def name_assertion(self, check_name: str) -> str:
        return self.config.assertion_pattern.format(check=check_name)

    def name_csv(self, filename: str) -> str:
        stem = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].split(".", 1)[0] or "data"
        return self.config.csv_pattern.format(file=stem)

    def name_timer(self, action: str) -> str:
        clean_action = re.sub(r"\s+", "", action) or "Step"
        return self.config.timer_pattern.format(Action=clean_action, action=clean_action)
