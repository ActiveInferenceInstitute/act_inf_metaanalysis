"""LLM-based assertion extraction for hypothesis scoring."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import deque
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Any

from knowledge_graph.llm_client import call_ollama, parse_llm_response
from knowledge_graph.llm_config import LLMConfig
from knowledge_graph.llm_prompts import _SYSTEM_PROMPT, build_prompt, hypothesis_dicts, prompt_version
from knowledge_graph.nanopublication import (
    Assertion,
    Nanopublication,
    append_nanopubs,
    create_nanopub,
    deserialize_nanopubs,
    get_processed_paper_ids,
    merge_nanopubs,
)
from knowledge_graph.provenance import ExtractionProvenance, new_run_id
from config import PIPELINE_VERSION
from literature.models import Paper

logger = logging.getLogger(__name__)

_VALID_DIRECTIONS = {"supports", "contradicts", "neutral", "irrelevant"}
_VALID_EVIDENCE_STATUS = {"explicit_claim", "mentions", "no_evidence"}
_VALID_EVIDENCE_TYPE = {"theoretical", "empirical", "none"}
COMPLETION_LEDGER_VERSION = 2

_WORD_CONFIDENCE = {
    "certain": 0.95,
    "very high": 0.9,
    "high": 0.8,
    "moderate": 0.6,
    "medium": 0.6,
    "fair": 0.5,
    "low": 0.4,
    "very low": 0.2,
    "none": 0.0,
    "unknown": 0.5,
}


def _retry_config(config: LLMConfig) -> LLMConfig:
    return replace(config, max_tokens=max(config.max_tokens, 2048), temperature=0.2)


def extraction_input_hashes(
    papers: list[Paper],
    config: LLMConfig,
    pipeline_version: str = PIPELINE_VERSION,
    *,
    hypotheses: list[dict[str, str]] | None = None,
) -> dict[str, str]:
    """Bind each eligible work to its evidence, rendered request and scoring inputs.

    Changing batch size, worker allocation or checkpoint frequency does not change
    the scientific inputs. Include both prompts, even if their version is unchanged.
    """
    definitions = hypothesis_dicts() if hypotheses is None else hypotheses
    retry = _retry_config(config) if config.max_retries > 1 else None
    hashes: dict[str, str] = {}
    for paper in papers:
        if not paper.abstract:
            continue
        key = paper.canonical_id
        if key in hashes:
            raise ValueError("Duplicate eligible paper IDs. Reconcile the corpus before extraction.")
        if type(paper.citation_count) is not int or paper.citation_count < 0:
            raise ValueError(f"Invalid citation_count for {key}")
        payload = {
            "paper_id": key,
            "title": paper.title,
            "abstract": paper.abstract,
            "abstract_source_id": paper.abstract_source_id,
            "year": paper.year,
            "citation_count": paper.citation_count,
            "references": paper.references,
            "system": _SYSTEM_PROMPT,
            "prompt": build_prompt(paper, definitions),
            "prompt_version": prompt_version(),
            "pipeline_version": pipeline_version,
            "model_id": config.model,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "max_retries": config.max_retries,
            "retry_options": [retry.temperature, retry.max_tokens] if retry else None,
            "min_confidence": config.min_confidence,
        }
        encoded = json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
        hashes[key] = hashlib.sha256(encoded).hexdigest()
    return hashes


def has_current_ledger_version(state: dict[str, Any]) -> bool:
    version = state.get("completion_ledger_version")
    return type(version) is int and version == COMPLETION_LEDGER_VERSION


def validate_extraction_inputs(
    records: list[Nanopublication],
    state: dict[str, Any] | None,
    eligible: dict[str, Paper],
    hashes: dict[str, str],
) -> None:
    """Check persisted assertions independently of the receipt, including after a crash."""
    for record in records:
        assertion = record.assertion
        key = assertion.paper_id
        paper = eligible.get(key)
        if paper is None:
            raise RuntimeError("Checkpoint contains an ineligible paper ID")
        if assertion.citation_count != paper.citation_count:
            raise RuntimeError(f"Checkpoint citation count disagrees with the corpus for {key}")
        provenance = record.provenance
        if (
            not isinstance(provenance, dict) or not provenance.get("run_id")
            or provenance.get("paper_id") != key
            or provenance.get("abstract_source_id") != paper.abstract_source_id
            or provenance.get("extraction_input_sha256") != hashes[key]
        ):
            raise RuntimeError(f"Missing or incompatible extraction inputs for assertion on {key}")

    if state is None:
        if records:
            raise RuntimeError("Missing extraction completion ledger. Preserve the prior snapshot.")
        return
    if not has_current_ledger_version(state):
        raise RuntimeError("Unsupported extraction completion ledger version")
    processed = state.get("processed_paper_ids")
    bound = state.get("extraction_input_sha256")
    if (
        not isinstance(processed, list) or not all(isinstance(key, str) for key in processed)
        or not isinstance(bound, dict) or set(bound) != set(processed)
        or any(key not in hashes or bound[key] != hashes[key] for key in processed)
    ):
        raise RuntimeError(
            "Missing or incompatible extraction inputs in completion ledger. "
            "Preserve the prior snapshot and use a separate output directory."
        )


def _write_extraction_state(path: Path | None, payload: dict[str, Any]) -> None:
    """Atomically publish a receipt after its nanopublications are durable."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    temporary.replace(path)


def _parse_confidence(value: object) -> float:
    """Coerce an LLM confidence value to a float in [0, 1].

    gemma3:4b and similar small models sometimes return a word ("high") or a
    percentage ("80%") instead of a number. Rather than let one malformed field
    abort a whole paper's extraction, map words to values, strip ``%``/``~``,
    and fall back to a neutral 0.5 for anything unparseable.
    """
    if isinstance(value, bool):
        return 0.5
    if isinstance(value, (int, float)):
        # Bare numbers are already in [0, 1]; out-of-range values are clamped.
        return max(0.0, min(1.0, float(value)))
    text = str(value).strip().lower()
    if not text:
        return 0.5
    if text in _WORD_CONFIDENCE:
        return _WORD_CONFIDENCE[text]
    is_percent = "%" in text
    cleaned = text.replace("%", "").replace("~", "").strip()
    try:
        num = float(cleaned)
    except ValueError:
        return _WORD_CONFIDENCE.get(text.split()[0], 0.5)
    if is_percent:  # e.g. "80%" -> 0.8
        num = num / 100.0
    return max(0.0, min(1.0, num))


def _normalize_evidence_status(value: str) -> str:
    if value in _VALID_EVIDENCE_STATUS:
        return value
    return "mentions"


def _normalize_evidence_type(value: str) -> str:
    if value in _VALID_EVIDENCE_TYPE:
        return value
    return "none"


def assess_paper_hypotheses(
    paper: Paper,
    config: LLMConfig,
    *,
    run_id: str | None = None,
    pipeline_version: str = PIPELINE_VERSION,
    _metrics: dict | None = None,
    _cancel_event: Event | None = None,
) -> list[tuple[Assertion, ExtractionProvenance]]:
    """Assess a single paper against all hypotheses via LLM."""
    import requests

    hypotheses = hypothesis_dicts()
    prompt = build_prompt(paper, hypotheses)
    valid_hyp_ids = {h["id"] for h in hypotheses}
    last_error: Exception | None = None
    paper_t0 = time.monotonic()
    extraction_run_id = run_id or new_run_id()

    for attempt in range(1, config.max_retries + 1):
        if _cancel_event is not None and _cancel_event.is_set():
            raise CancelledError("Extraction interrupted")
        try:
            request_config = _retry_config(config) if attempt > 1 else config
            raw, _meta = call_ollama(prompt, request_config)
            assessments = parse_llm_response(raw)
            results: list[tuple[Assertion, ExtractionProvenance]] = []
            n_filtered = 0
            for item in assessments:
                hyp_id = item.get("hypothesis_id", "")
                direction = item.get("direction", "irrelevant")
                reasoning = item.get("reasoning", "")
                if hyp_id not in valid_hyp_ids or direction not in _VALID_DIRECTIONS:
                    continue
                if direction == "irrelevant":
                    continue
                confidence = _parse_confidence(item.get("confidence", 0.0))
                if confidence < config.min_confidence:
                    n_filtered += 1
                    continue

                source_claim = item.get("source_claim_text", reasoning)
                evidence_quote = item.get("evidence_quote", "")
                evidence_status = _normalize_evidence_status(
                    item.get("evidence_status", "mentions")
                )
                evidence_type = _normalize_evidence_type(
                    item.get("evidence_type", "none")
                )

                assertion = Assertion(
                    assertion_id=f"llm_{paper.canonical_id}_{hyp_id}",
                    paper_id=paper.canonical_id,
                    claim=reasoning or f"LLM triage: {direction}",
                    assertion_type=direction,
                    hypothesis_id=hyp_id,
                    confidence=confidence,
                    citation_count=paper.citation_count,
                    source_claim_text=source_claim,
                    evidence_quote=evidence_quote,
                    evidence_status=evidence_status,
                    evidence_type=evidence_type,
                )
                provenance = ExtractionProvenance.create(
                    paper_id=paper.canonical_id,
                    source_passage=evidence_quote or (paper.abstract or "")[:512],
                    model_id=config.model,
                    llm_url=config.base_url,
                    pipeline_version=pipeline_version,
                    run_id=extraction_run_id,
                )
                results.append((assertion, provenance))

            if _metrics is not None:
                _metrics["filtered_total"] = _metrics.get("filtered_total", 0) + n_filtered
            logger.info(
                "  ✓ %s | %d assertions (%.1fs)",
                paper.title[:60],
                len(results),
                time.monotonic() - paper_t0,
            )
            return results
        except (ValueError, requests.RequestException, KeyError) as exc:
            last_error = exc
            logger.warning(
                "LLM extraction attempt %d/%d failed for %s: %s",
                attempt,
                config.max_retries,
                paper.canonical_id[:40],
                exc,
            )
            if attempt < config.max_retries:
                delay = config.retry_delay * (2 ** (attempt - 1))
                if _cancel_event is None:
                    time.sleep(delay)
                elif _cancel_event.wait(delay):
                    raise CancelledError("Extraction interrupted") from exc

    raise RuntimeError(
        f"LLM extraction failed after {config.max_retries} retries "
        f"for paper {paper.canonical_id}: {last_error}"
    )


@dataclass
class ExtractionCheckpoint:
    records: list[Nanopublication]
    zero_assertion_ids: set[str]
    run_id: str
    input_hashes: dict[str, str]


def read_extraction_checkpoint(
    papers: list[Paper],
    config: LLMConfig,
    pipeline_version: str = PIPELINE_VERSION,
    *,
    run_id: str | None = None,
    clearing: bool = False,
    require_complete: bool = False,
) -> ExtractionCheckpoint:
    """Validate custody before any request, checkpoint write, explicit clear or score."""
    path = Path(config.nanopub_path) if config.nanopub_path else None
    state_path = path.parent / "extraction_state.json" if path else None
    records = deserialize_nanopubs(path) if path and path.exists() else []
    asserted = get_processed_paper_ids(records)
    eligible = {paper.canonical_id: paper for paper in papers if paper.abstract}
    zero: set[str] = set()
    recorded: set[str] = set()
    state: dict[str, Any] | None = None
    if state_path is not None and state_path.exists():
        try:
            payload = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Cannot read extraction completion ledger: {state_path}") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("Extraction completion ledger must be an object")
        state = payload
        if not has_current_ledger_version(state):
            raise RuntimeError(
                "Unsupported extraction completion ledger version. Preserve this snapshot "
                "and extract in a separate output directory."
            )
        for field in ("processed_paper_ids", "zero_assertion_paper_ids"):
            values = state.get(field)
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip() for value in values
            ) or len(values) != len(set(values)):
                raise RuntimeError(f"Invalid completion ledger field: {field}")
        recorded = set(state["processed_paper_ids"])
        zero = set(state["zero_assertion_paper_ids"])
        if not zero <= recorded or zero & asserted:
            raise RuntimeError("Zero-assertion outcomes disagree with completed paper IDs")
        if path is None or not path.is_file():
            raise RuntimeError("Completion ledger has no persisted nanopublication file")
        if recorded - zero - asserted:
            raise RuntimeError("Completion ledger refers to missing persisted assertions")
    elif path and (path.parent / "extraction_coverage.json").exists():
        raise RuntimeError("Extraction coverage has no completion ledger")

    stale_ids = (recorded | asserted) - eligible.keys()
    if stale_ids:
        raise RuntimeError(
            f"Cannot resume: {len(stale_ids)} checkpoint paper IDs are absent from "
            "the eligible corpus (retired paper IDs). Preserve the prior snapshot. "
            "Start a fresh extraction in a separate output directory, without --clear-assertions."
        )

    # An explicit reset may select a replacement model. Check the old evidence
    # against the original model before granting the reset access to any files.
    if clearing and state and state.get("model_id"):
        config = replace(config, model=state["model_id"])
    hashes = extraction_input_hashes(papers, config, pipeline_version)
    if state is not None:
        for field, expected in (
            ("model_id", config.model),
            ("prompt_version", prompt_version()),
            ("pipeline_version", pipeline_version),
        ):
            if state.get(field) != expected:
                raise RuntimeError(f"Cannot resume with incompatible {field}")
        recorded_run = state.get("run_id")
        if not isinstance(recorded_run, str) or not recorded_run:
            raise RuntimeError("Completion ledger has no extraction run ID")
        if run_id is not None and run_id != recorded_run:
            raise RuntimeError("Requested extraction run ID does not match the checkpoint")
        run_id = recorded_run
        # The JSONL is atomically published before the ledger. Allow additional
        # bound records from that window, but never discard recorded outcomes.
        if asserted - recorded and state.get("status") not in {"running", "checkpoint", "interrupted"}:
            raise RuntimeError("Persisted assertions disagree with completed paper IDs")
        if (
            type(state.get("assertions")) is not int
            or state["assertions"] != sum(r.assertion.paper_id in recorded for r in records)
        ):
            raise RuntimeError("Completion ledger assertion count disagrees with persisted assertions")
        for record in records:
            prov = record.provenance
            if not isinstance(prov, dict) or any(
                prov.get(field) != state[field]
                for field in ("run_id", "model_id", "prompt_version", "pipeline_version")
            ):
                raise RuntimeError("Cannot resume with incompatible nanopublication provenance")
        logger.info("Resuming extraction run ID: %s", run_id)

    validate_extraction_inputs(records, state, eligible, hashes)
    if require_complete and (
        state is None or state.get("status") != "complete" or recorded != set(eligible)
        or asserted | zero != recorded
    ):
        raise RuntimeError("Extraction completion ledger does not cover the eligible corpus")
    return ExtractionCheckpoint(records, zero, run_id or new_run_id(), hashes)


def extract_assertions_llm(
    papers: list[Paper],
    config: LLMConfig | None = None,
    *,
    run_id: str | None = None,
    pipeline_version: str = PIPELINE_VERSION,
) -> list[Assertion]:
    """Resume durable paper outcomes, including successful zero-assertion results."""
    if config is None:
        config = LLMConfig()
    papers_with_abstract = [paper for paper in papers if paper.abstract]
    logger.info(
        "Starting LLM extraction: %d papers (%d with abstracts), model=%s, url=%s, prompt=%s",
        len(papers), len(papers_with_abstract), config.model, config.base_url, prompt_version(),
    )
    nanopub_path = Path(config.nanopub_path) if config.nanopub_path else None
    state_path = nanopub_path.parent / "extraction_state.json" if nanopub_path else None
    coverage_path = nanopub_path.parent / "extraction_coverage.json" if nanopub_path else None
    if nanopub_path:
        logger.info("Nanopub persistence file: %s", nanopub_path)

    checkpoint = read_extraction_checkpoint(papers, config, pipeline_version, run_id=run_id)
    prior_assertions = [record.assertion for record in checkpoint.records]
    zero_assertion_ids = checkpoint.zero_assertion_ids
    processed_ids = get_processed_paper_ids(checkpoint.records) | zero_assertion_ids
    extraction_run_id = checkpoint.run_id
    eligible_ids = set(checkpoint.input_hashes)
    eligible_papers = [
        paper for paper in papers_with_abstract if paper.canonical_id not in processed_ids
    ]
    if processed_ids:
        logger.info(
            "Resuming: %d papers already processed (%d assertions), "
            "%d remaining | nanopub_path: %s",
            len(processed_ids), len(prior_assertions), len(eligible_papers), nanopub_path,
        )
    if config.max_papers is not None:
        eligible_papers = eligible_papers[: config.max_papers]
        logger.info(
            "max_papers=%d reached — stopping extraction early; processing at most %d papers",
            config.max_papers, len(eligible_papers),
        )

    buffer: list[Nanopublication] = []
    new_assertions: list[Assertion] = []
    failed_ids: set[str] = set()
    filter_metrics: dict[str, int] = {"filtered_total": 0}
    new_count = 0
    success_count = 0
    t0 = time.monotonic()
    attribution = f"pipeline_{pipeline_version}:{prompt_version()}"
    cancel_event = Event()

    def _coverage() -> dict[str, Any]:
        return {
            "total_papers": len(papers),
            "eligible_papers": len(eligible_ids),
            "processed_papers": len(eligible_ids & processed_ids),
            "failed_papers": len(eligible_ids & failed_ids),
            "unprocessed_papers": len(eligible_ids - processed_ids - failed_ids),
            # An interrupt can land between appending a result to the buffer
            # and marking its paper complete. Count only recorded outcomes.
            "assertions": len(prior_assertions) + sum(
                assertion.paper_id in processed_ids for assertion in new_assertions
            ),
            "model_id": config.model,
            "prompt_version": prompt_version(),
            "pipeline_version": pipeline_version,
            "run_id": extraction_run_id,
        }

    def _checkpoint(status: str) -> None:
        if nanopub_path is None:
            return
        # Publish assertion bytes first. A crash between these writes can only
        # require repeating a zero-result assessment, never invent completion.
        if buffer or not nanopub_path.exists():
            append_nanopubs(buffer, nanopub_path)
            logger.info("Nanopublications saved: %s (%d new)", nanopub_path, len(buffer))
            buffer.clear()
        coverage = {**_coverage(), "status": status}
        _write_extraction_state(state_path, {
            **coverage,
            "completion_ledger_version": COMPLETION_LEDGER_VERSION,
            "extraction_input_sha256": {
                key: checkpoint.input_hashes[key] for key in sorted(processed_ids)
            },
            "processed_paper_ids": sorted(processed_ids),
            "zero_assertion_paper_ids": sorted(zero_assertion_ids & processed_ids),
            "checkpoint_interval": config.checkpoint_interval,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        _write_extraction_state(coverage_path, coverage)

    worker_urls = tuple(config.worker_urls) or (config.base_url,)
    worker_configs = [replace(config, base_url=url, worker_urls=()) for url in worker_urls]
    logger.info("Extraction workers: %d (%s)", len(worker_configs), ", ".join(worker_urls))

    def _process(item: tuple[int, Paper]):
        index, paper = item
        metrics: dict[str, int] = {}
        try:
            pairs = assess_paper_hypotheses(
                paper, worker_configs[index % len(worker_configs)],
                run_id=extraction_run_id, pipeline_version=pipeline_version,
                _metrics=metrics, _cancel_event=cancel_event,
            )
            return paper, pairs, None, metrics
        except RuntimeError as exc:
            return paper, [], exc, metrics

    def _accept(result) -> None:
        nonlocal new_count, success_count
        paper, pairs, error, metrics = result
        filter_metrics["filtered_total"] += metrics.get("filtered_total", 0)
        if error is not None:
            logger.error("Failed %s: %s", paper.canonical_id[:40], error)
            if paper.canonical_id not in processed_ids:
                failed_ids.add(paper.canonical_id)
        else:
            candidates = [
                create_nanopub(
                    assertion, attribution=attribution,
                    provenance={
                        **provenance.to_dict(),
                        "extraction_input_sha256": checkpoint.input_hashes[paper.canonical_id],
                        **({"abstract_source_id": paper.abstract_source_id}
                           if paper.abstract_source_id else {}),
                    },
                )
                for assertion, provenance in pairs
            ]
            # The ledger and callers must see the same last accepted assessment
            # per paper, hypothesis and direction as the JSONL writer.
            records = merge_nanopubs([], candidates)
            buffer.extend(records)
            new_assertions.extend(record.assertion for record in records)
            if records:
                zero_assertion_ids.discard(paper.canonical_id)
            else:
                zero_assertion_ids.add(paper.canonical_id)
            # Publish completion only after its zero-result classification.
            # An interrupt before this point may repeat the assessment, but
            # must not persist a completed paper without a valid outcome.
            processed_ids.add(paper.canonical_id)
            failed_ids.discard(paper.canonical_id)
            success_count += 1
        new_count += 1

    _checkpoint("running")
    executor = (
        ThreadPoolExecutor(max_workers=len(worker_configs)) if len(worker_configs) > 1 else None
    )
    pending: deque[Future[Any]] = deque()
    try:
        if executor is None:
            for item in enumerate(eligible_papers):
                _accept(_process(item))
                if new_count % config.checkpoint_interval == 0:
                    _checkpoint("checkpoint")
        else:
            items = iter(enumerate(eligible_papers))
            # Never eagerly queue the corpus. At most one outstanding call per
            # configured worker remains to cancel or drain on interruption.
            for _ in worker_configs:
                next_item = next(items, None)
                if next_item is not None:
                    pending.append(executor.submit(_process, next_item))
            while pending:
                result = pending[0].result()
                pending.popleft()
                _accept(result)
                if new_count % config.checkpoint_interval == 0:
                    _checkpoint("checkpoint")
                next_item = next(items, None)
                if next_item is not None:
                    pending.append(executor.submit(_process, next_item))
    except KeyboardInterrupt:
        cancel_event.set()
        for future in pending:
            future.cancel()
        for future in pending:
            if future.done() and not future.cancelled():
                try:
                    _accept(future.result())
                except CancelledError:
                    pass
        _checkpoint("interrupted")
        logger.warning(
            "LLM extraction interrupted; resume without --clear-assertions "
            "to continue run ID %s from the paper completion ledger",
            extraction_run_id,
        )
        raise
    finally:
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)

    complete = not failed_ids and not (eligible_ids - processed_ids)
    _checkpoint("complete" if complete else "incomplete")
    logger.info(
        "LLM extraction complete: %d succeeded, %d failed, %d assertions (%.1fs)",
        success_count, len(failed_ids), len(prior_assertions) + len(new_assertions),
        time.monotonic() - t0,
    )
    return prior_assertions + new_assertions


__all__ = [
    "COMPLETION_LEDGER_VERSION",
    "ExtractionCheckpoint",
    "LLMConfig",
    "assess_paper_hypotheses",
    "build_prompt",
    "extraction_input_hashes",
    "extract_assertions_llm",
    "has_current_ledger_version",
    "read_extraction_checkpoint",
    "validate_extraction_inputs",
]
