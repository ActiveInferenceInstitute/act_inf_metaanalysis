"""Literature search pipeline (multi-source retrieval and corpus persistence)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from config_loader import load_search_config
from literature.corpus import Corpus
from literature.models import Paper


def search_source(
    source_name: str,
    search_fn: Callable[..., list[Paper]],
    query: str,
    max_results: int,
    corpus: Corpus,
    logger: logging.Logger,
    events: list[dict[str, object]] | None = None,
) -> str | None:
    """Search one API source and merge papers into *corpus*."""
    t0 = time.monotonic()
    try:
        logger.info("Searching %s for: %s (max %d)", source_name, query[:80], max_results)
        papers = search_fn(query, max_results=max_results)
        before_count = len(corpus)
        new_papers = 0
        for paper in papers:
            previous = len(corpus)
            corpus.add(paper)
            # One bridge can reconcile two existing entries. A source cannot
            # fetch a negative number of new papers, even if the corpus shrinks.
            new_papers += int(len(corpus) > previous)
        duplicates = len(papers) - new_papers
        elapsed = time.monotonic() - t0
        logger.info(
            "  %s: %d fetched, %d new, %d duplicates (%.1fs)",
            source_name,
            len(papers),
            new_papers,
            duplicates,
            elapsed,
        )
        if events is not None:
            events.append({
                "source": source_name,
                "success": True,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "fetched": len(papers),
                "new": new_papers,
                "duplicates": duplicates,
                "net_corpus_change": len(corpus) - before_count,
                "empty_results": not papers,
            })
        return f"{source_name} ({len(papers)} papers, {new_papers} new)"
    except Exception as exc:
        elapsed = time.monotonic() - t0
        logger.error("  %s search failed after %.1fs: %s", source_name, elapsed, exc)
        if events is not None:
            event: dict[str, object] = {
                "source": source_name,
                "success": False,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "error": str(exc),
                "error_type": type(exc).__name__,
            }
            for attribute in ("status_code", "rate_limited", "api_key_configured", "retry_after"):
                value = getattr(exc, attribute, None)
                if value is None and attribute == "status_code":
                    response = getattr(exc, "response", None)
                    value = getattr(response, "status_code", None)
                if value is not None:
                    event[attribute] = value
            events.append(event)
        return None


def apply_relevance_filter(
    corpus: Corpus,
    keywords: list[str],
    logger: logging.Logger,
) -> None:
    """Drop papers whose title+abstract lack any *keywords*."""
    pre_filter = len(corpus)
    to_remove: list[str] = []
    for paper in corpus.papers:
        text = (paper.title + " " + paper.abstract).lower()
        if not any(kw in text for kw in keywords):
            to_remove.append(paper.canonical_id)
    for cid in to_remove:
        corpus.remove(cid)
    if to_remove:
        logger.info(
            "Relevance filter: removed %d off-topic papers (%d → %d)",
            len(to_remove),
            pre_filter,
            len(corpus),
        )


def _fast_delay() -> Callable[[float], None]:
    return lambda _seconds: None


def _arxiv_search_fn(
    base_url: str | None,
    *,
    fast: bool,
) -> Callable[..., list[Paper]]:
    from literature.arxiv_client import ARXIV_API_URL, DEFAULT_RATE_LIMIT_SECONDS, search_arxiv

    url = base_url or ARXIV_API_URL
    delay = _fast_delay() if fast else None
    rate_limit = 0.0 if fast else DEFAULT_RATE_LIMIT_SECONDS

    def _search(query: str, max_results: int = 100) -> list[Paper]:
        return search_arxiv(
            query,
            max_results=max_results,
            base_url=url,
            rate_limit_seconds=rate_limit,
            delay_override=delay,
        )

    return _search


def _semantic_scholar_search_fn(
    base_url: str | None,
    *,
    fast: bool,
    max_retries: int = 3,
    max_backoff_seconds: float = 60.0,
    api_key: str | None = None,
) -> Callable[..., list[Paper]]:
    from literature.semantic_scholar import S2_API_URL, search_semantic_scholar

    url = base_url or S2_API_URL
    delay = _fast_delay() if fast else None

    def _search(query: str, max_results: int = 100) -> list[Paper]:
        return search_semantic_scholar(
            query,
            max_results=max_results,
            base_url=url,
            delay_override=delay,
            raise_on_error=True,
            max_retries=max_retries,
            max_backoff_seconds=max_backoff_seconds,
            api_key=api_key,
        )

    return _search


def _openalex_search_fn(
    base_url: str | None,
    *,
    fast: bool,
) -> Callable[..., list[Paper]]:
    from literature.openalex_client import OPENALEX_API_URL, search_openalex

    url = base_url or OPENALEX_API_URL
    delay = _fast_delay() if fast else None

    def _search(query: str, max_results: int = 100) -> list[Paper]:
        return search_openalex(
            query,
            max_results=max_results,
            base_url=url,
            delay_override=delay,
        )

    return _search


def rebuild_snapshot(source: Path, output: Path, *, min_year: int | None = None) -> Path:
    """Start an independent, offline rebuild. Never copy extraction or analysis results."""
    source = source.resolve()
    output = output.resolve()
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("A rebuild needs a separate --output-dir outside the source snapshot")
    if output.exists() and any(output.iterdir()):
        raise ValueError("A rebuild needs an empty --output-dir")

    source_path = source / "data" / "corpus.jsonl"
    report_path = source / "reports" / "search_provenance.json"
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    if not isinstance(report, dict):
        raise ValueError("Expected a search provenance object")
    corpus = Corpus.load(source_path, min_year=min_year)
    if not corpus:
        raise ValueError("No papers remain for the offline rebuild")

    # Preserve every provider event and status, including failures. Only the
    # current inventory count changes. Bind it to the original source artifacts.
    report["reconciliation"] = {
        "corpus_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "search_provenance_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "source_total_unique_papers": report.get("total_unique_papers"),
        "min_year": min_year,
    }
    report["total_unique_papers"] = len(corpus)
    path = output / "data" / "corpus.jsonl"
    path.parent.mkdir(parents=True)
    (output / "reports").mkdir()
    corpus.save(path)
    (output / "reports" / report_path.name).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path


def run_literature_search(
    args: argparse.Namespace,
    *,
    project_root: Path,
    arxiv_base_url: str | None = None,
    semantic_scholar_base_url: str | None = None,
    openalex_base_url: str | None = None,
) -> Path:
    """Execute literature search; return path to saved corpus JSONL.

    Optional ``*_base_url`` kwargs wire pytest-httpserver endpoints into API
    clients without changing production defaults.
    """
    logger = logging.getLogger("literature_search")
    if getattr(args, "rebuild_from", None) is not None:
        if args.clear_corpus or getattr(args, "force_search", False) or args.resume is False:
            raise ValueError("--rebuild-from cannot be combined with clear, force or no-resume")
        path = rebuild_snapshot(Path(args.rebuild_from), Path(args.output_dir), min_year=args.start_year)
        print(str(path))
        return path
    config_path = Path(args.config) if args.config else project_root / "docs" / "manuscript" / "config.yaml"
    if config_path.exists():
        cfg = load_search_config(config_path)
        if cfg.get("query") and args.query is None:
            args.query = cfg["query"]
        if cfg.get("max_results") and args.max_results is None:
            args.max_results = cfg["max_results"]
        if cfg.get("resume") is not None and args.resume is None:
            args.resume = cfg["resume"]
        if cfg.get("clear_corpus") is not None and args.clear_corpus is None:
            args.clear_corpus = cfg["clear_corpus"]
        if cfg.get("start_year") is not None and args.start_year is None:
            args.start_year = cfg["start_year"]
        arxiv_queries = cfg["arxiv_queries"]
        relevance_keywords = cfg["relevance_keywords"]
        s2_cfg = cfg.get("semantic_scholar", {}) or {}
    else:
        from config import DEFAULT_ARXIV_QUERIES, DEFAULT_RELEVANCE_KEYWORDS

        arxiv_queries = list(DEFAULT_ARXIV_QUERIES)
        relevance_keywords = list(DEFAULT_RELEVANCE_KEYWORDS)
        s2_cfg = {}

    s2_cfg = s2_cfg or {}
    s2_max_retries = int(s2_cfg.get("max_retries", 3))
    s2_max_backoff_seconds = float(s2_cfg.get("max_backoff_seconds", 60.0))
    s2_api_key_env = str(s2_cfg.get("api_key_env", "SEMANTIC_SCHOLAR_API_KEY"))
    s2_api_key = os.environ.get(s2_api_key_env)

    if args.resume is None:
        args.resume = True
    if args.clear_corpus is None:
        args.clear_corpus = False
    # Final fallbacks if neither CLI nor config supplied a value (MED-10).
    if args.query is None:
        args.query = "active inference free energy principle"
    if args.max_results is None:
        args.max_results = 1000

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    corpus_path = data_dir / "corpus.jsonl"

    corpus = Corpus()
    if corpus_path.exists():
        reuse = args.resume and not args.clear_corpus
        offline_resume = reuse and not getattr(args, "force_search", False)
        existing = Corpus.load(corpus_path, require_current=not offline_resume)
        if offline_resume and existing:
            # Even filtering by year can invalidate the published evidence.
            # Ordinary resume is read-only. Reconcile into a new output instead.
            logger.info("Using populated snapshot unchanged: %s", corpus_path)
            print(str(corpus_path))
            return corpus_path
        if reuse:
            corpus = existing

    sources_searched: list[str] = []
    search_events: list[dict[str, object]] = []
    pipeline_start = time.monotonic()

    fast_api = any(
        url is not None
        for url in (arxiv_base_url, semantic_scholar_base_url, openalex_base_url)
    )

    if not args.skip_arxiv:
        arxiv_search = _arxiv_search_fn(arxiv_base_url, fast=fast_api)
        arxiv_total_before = len(corpus)
        for i, arxiv_query in enumerate(arxiv_queries, 1):
            logger.info("arXiv query %d/%d: %s", i, len(arxiv_queries), arxiv_query)
            result = search_source(
                f"arXiv[{i}]",
                arxiv_search,
                arxiv_query,
                args.max_results,
                corpus,
                logger,
                search_events,
            )
            if result:
                sources_searched.append(result)
        logger.info(
            "arXiv total: %d new unique papers from %d queries",
            len(corpus) - arxiv_total_before,
            len(arxiv_queries),
        )

    if not args.skip_s2:
        s2_search = _semantic_scholar_search_fn(
            semantic_scholar_base_url,
            fast=fast_api,
            max_retries=s2_max_retries,
            max_backoff_seconds=s2_max_backoff_seconds,
            api_key=s2_api_key,
        )
        result = search_source(
            "Semantic Scholar",
            s2_search,
            args.query,
            args.max_results,
            corpus,
            logger,
            search_events,
        )
        if result:
            sources_searched.append(result)

    if not args.skip_openalex:
        openalex_search = _openalex_search_fn(openalex_base_url, fast=fast_api)
        result = search_source(
            "OpenAlex",
            openalex_search,
            args.query,
            args.max_results,
            corpus,
            logger,
            search_events,
        )
        if result:
            sources_searched.append(result)

    apply_relevance_filter(corpus, relevance_keywords, logger)

    if args.start_year is not None:
        pre_year = len(corpus)
        dropped = corpus.drop_before_year(args.start_year)
        if dropped:
            logger.info(
                "Year filter: removed %d papers published before %d (%d → %d)",
                dropped,
                args.start_year,
                pre_year,
                len(corpus),
            )

    prior_search_report = {}
    prior_report_path = output_dir / "reports" / "search_provenance.json"
    if getattr(args, "force_search", False) and prior_report_path.exists():
        prior_search_report = json.loads(prior_report_path.read_text(encoding="utf-8"))
    prior_events = list(prior_search_report.get("events", []))
    all_events = prior_events + search_events
    latest_by_source: dict[str, dict[str, object]] = {}
    for event in prior_events:
        latest_by_source[str(event.get("source", "unknown"))] = event
    latest_by_source.update(prior_search_report.get("latest_source_status", {}))
    for event in search_events:
        latest_by_source[str(event.get("source", "unknown"))] = event
    current_requested_sources = {
        source for source, skipped in (
            ("arxiv", args.skip_arxiv),
            ("semantic_scholar", args.skip_s2),
            ("openalex", args.skip_openalex),
        ) if not skipped
    }
    requested_sources = sorted(
        set(prior_search_report.get("requested_sources", []))
        | current_requested_sources
    )
    search_report = {
        **prior_search_report,
        "query": args.query,
        "requested_sources": requested_sources,
        "events": all_events,
        "latest_source_status": latest_by_source,
        "successful_events": sum(bool(event.get("success")) for event in latest_by_source.values()),
        "failed_events": sum(not bool(event.get("success")) for event in latest_by_source.values()),
        "total_unique_papers": len(corpus),
    }
    corpus.save(corpus_path)
    report_path = output_dir / "reports" / "search_provenance.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(search_report, indent=2), encoding="utf-8")
    logger.info("Search provenance saved to: %s", report_path)
    total_elapsed = time.monotonic() - pipeline_start
    logger.info("--- Literature Search Summary ---")
    logger.info("Sources: %s", ", ".join(sources_searched) if sources_searched else "None")
    logger.info("Total unique papers: %d", len(corpus))
    logger.info("Corpus saved to: %s", corpus_path)
    logger.info("Total search time: %.1fs", total_elapsed)
    print(str(corpus_path))
    return corpus_path
