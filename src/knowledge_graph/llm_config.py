"""LLM extraction configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class LLMConfig:
    """Configuration for the LLM-based extraction backend."""

    base_url: str = "http://localhost:11435"
    model: str = "gemma3:4b"
    temperature: float = 0.1
    max_tokens: int = 2048
    timeout_seconds: int = 120
    max_retries: int = 3
    retry_delay: float = 2.0
    nanopub_path: str | None = None
    checkpoint_interval: int = 50
    max_papers: int | None = None
    # Validated extraction confidence floor (0.6): the default must match the
    # configured gate so a missing config key cannot silently lower it.
    min_confidence: float = 0.6
    worker_urls: tuple[str, ...] = ()

    @classmethod
    def from_settings(cls, settings: dict[str, Any]) -> LLMConfig:
        """Resolve the same generation settings for extraction and artifact checks."""
        defaults = cls()
        return cls(
            model=settings.get("llm_model") or defaults.model,
            temperature=(
                defaults.temperature if settings.get("llm_temperature") is None
                else settings["llm_temperature"]
            ),
            max_tokens=settings.get("llm_max_tokens") or defaults.max_tokens,
            timeout_seconds=settings.get("llm_timeout") or defaults.timeout_seconds,
            max_retries=settings.get("llm_max_retries") or defaults.max_retries,
            min_confidence=settings.get("llm_min_confidence") or defaults.min_confidence,
        )
