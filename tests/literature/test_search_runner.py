"""Tests for literature.search_runner."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import subprocess
import sys
import sysconfig
from dataclasses import replace
from itertools import permutations
from pathlib import Path

import pytest
import requests
from pytest_httpserver import HTTPServer

from analysis.source_status import literature_source_status
from literature.corpus import Corpus, read_snapshot
from literature.models import Paper
from literature.search_runner import (
    apply_relevance_filter, rebuild_snapshot, run_literature_search, search_source,
)
from literature.semantic_scholar import SemanticScholarRateLimitError


def _paper(title: str, abstract: str = "active inference study") -> Paper:
    return Paper(title=title, abstract=abstract, authors=[], year=2020)


def test_apply_relevance_filter_removes_off_topic() -> None:
    corpus = Corpus()
    corpus.add(_paper("On topic", "free energy principle analysis"))
    corpus.add(_paper("Off topic", "unrelated gardening methods"))
    apply_relevance_filter(corpus, ["free energy"], __import__("logging").getLogger("test"))
    assert len(corpus) == 1


def test_relevance_filter_preserves_draft_with_conflicting_journals(tmp_path: Path) -> None:
    draft = Paper("Draft", arxiv_id="2301.12345", abstract="Source-specific abstract")
    first = Paper("Journal", doi="10.1/first", arxiv_id="2301.12345", year=2024)
    other = replace(first, doi="10.1/other", year=2025)
    path = tmp_path / "corpus.jsonl"
    for order in permutations((draft, first, other)):
        Corpus(list(order[:2])).save(path)
        corpus = Corpus.load(path, require_current=True)
        corpus.add(order[2])
        assert len(corpus) == 3
        apply_relevance_filter(corpus, ["draft"], logging.getLogger("test"))
        assert corpus.papers == [draft]
        assert first.canonical_id not in corpus and other.canonical_id not in corpus
        corpus.save(path)
        assert Corpus.load(path, require_current=True).papers == [draft]


def test_search_source_adds_papers(tmp_path: Path) -> None:
    corpus = Corpus()
    logger = __import__("logging").getLogger("test")

    def fake_search(_query: str, max_results: int = 100) -> list[Paper]:
        return [_paper("Fetched")]

    result = search_source("Test", fake_search, "query", 10, corpus, logger)
    assert result is not None
    assert len(corpus) == 1


def test_run_literature_search_skips_sources(tmp_output_dir: str) -> None:
    args = argparse.Namespace(
        query="active inference",
        max_results=10,
        output_dir=tmp_output_dir,
        skip_arxiv=True,
        skip_s2=True,
        skip_openalex=True,
        resume=False,
        clear_corpus=False,
        start_year=None,
        config=None,
    )
    project_root = Path(__file__).resolve().parents[2]
    path = run_literature_search(args, project_root=project_root)
    assert path.exists()


def test_search_source_returns_none_on_failure() -> None:
    corpus = Corpus()
    logger = __import__("logging").getLogger("test")

    def failing_search(_query: str, max_results: int = 100) -> list[Paper]:
        raise RuntimeError("network unavailable")

    assert search_source("Fail", failing_search, "query", 10, corpus, logger) is None
    assert len(corpus) == 0


def test_search_source_records_safe_rate_limit_diagnostics() -> None:
    corpus = Corpus()
    logger = __import__("logging").getLogger("test")
    events: list[dict[str, object]] = []

    def rate_limited_search(_query: str, max_results: int = 100) -> list[Paper]:
        raise SemanticScholarRateLimitError(
            url="https://api.semanticscholar.org/graph/v1/paper/search/bulk",
            attempts=4,
            api_key_configured=True,
            retry_after=0.0,
            response_body="Too Many Requests",
        )

    assert search_source(
        "Semantic Scholar",
        rate_limited_search,
        "query",
        10,
        corpus,
        logger,
        events,
    ) is None
    assert events[0]["success"] is False
    assert events[0]["error_type"] == "SemanticScholarRateLimitError"
    assert events[0]["status_code"] == 429
    assert events[0]["rate_limited"] is True
    assert events[0]["api_key_configured"] is True
    assert events[0]["retry_after"] == 0.0
    assert "Too Many Requests" not in str(events[0])


def test_search_source_records_status_from_standard_http_error() -> None:
    corpus = Corpus()
    logger = __import__("logging").getLogger("test")
    events: list[dict[str, object]] = []
    response = requests.Response()
    response.status_code = 500
    response.url = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"

    def failing_search(_query: str, max_results: int = 100) -> list[Paper]:
        response.raise_for_status()
        return []

    assert search_source(
        "Semantic Scholar", failing_search, "query", 10, corpus, logger, events
    ) is None
    assert events[0]["status_code"] == 500


def test_run_literature_search_resumes_populated_corpus(
    sample_papers: list[Paper],
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "output"
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True)
    corpus_path = data_dir / "corpus.jsonl"
    corpus = Corpus()
    for paper in sample_papers:
        corpus.add(paper)
    corpus.save(corpus_path)

    args = argparse.Namespace(
        query="active inference",
        max_results=10,
        output_dir=str(output_dir),
        skip_arxiv=True,
        skip_s2=True,
        skip_openalex=True,
        resume=True,
        clear_corpus=False,
        start_year=None,
        config=None,
    )
    project_root = Path(__file__).resolve().parents[2]
    path = run_literature_search(args, project_root=project_root)
    assert path == corpus_path
    reloaded = Corpus.load(corpus_path)
    assert len(reloaded) == len(sample_papers)


def test_run_literature_search_loads_yaml_config(
    sample_papers: list[Paper],
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
project_config:
  search:
    query: "custom query"
    max_results: 42
    resume: false
    arxiv_queries:
      - 'all:"active inference"'
    relevance_keywords:
      - "active inference"
""".strip(),
        encoding="utf-8",
    )
    output_dir = tmp_path / "output"
    args = argparse.Namespace(
        query=None,
        max_results=None,
        output_dir=str(output_dir),
        skip_arxiv=True,
        skip_s2=True,
        skip_openalex=True,
        resume=None,
        clear_corpus=False,
        start_year=None,
        config=str(config_path),
    )
    project_root = tmp_path
    run_literature_search(args, project_root=project_root)
    assert args.query == "custom query"
    assert args.max_results == 42
    assert args.resume is False


def test_run_literature_search_cli_wins_over_config(
    sample_papers: list[Paper],
    tmp_path: Path,
) -> None:
    """Explicitly-passed CLI values are preserved even when config differs (MED-10)."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
project_config:
  search:
    query: "custom query"
    max_results: 42
    resume: false
""".strip(),
        encoding="utf-8",
    )
    output_dir = tmp_path / "output"
    args = argparse.Namespace(
        query="cli query",
        max_results=7,
        output_dir=str(output_dir),
        skip_arxiv=True,
        skip_s2=True,
        skip_openalex=True,
        resume=None,
        clear_corpus=False,
        start_year=None,
        config=str(config_path),
    )
    run_literature_search(args, project_root=tmp_path)
    assert args.query == "cli query"
    assert args.max_results == 7
    # resume was left unset, so config fills it
    assert args.resume is False


def test_search_source_counts_duplicates() -> None:
    corpus = Corpus()
    logger = __import__("logging").getLogger("test")
    paper = _paper("Duplicate title", "free energy principle study")

    def duplicate_search(_query: str, max_results: int = 100) -> list[Paper]:
        return [paper, paper]

    result = search_source("Dup", duplicate_search, "query", 10, corpus, logger)
    assert result is not None
    assert len(corpus) == 1


def test_run_literature_search_resume_empty_corpus_searches(
    httpserver: HTTPServer,
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "output"
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "corpus.jsonl").write_text("", encoding="utf-8")

    httpserver.expect_request("/api/query").respond_with_data(
        """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>Resume fetch</title><summary>free energy active inference</summary></entry>
</feed>""",
        content_type="application/atom+xml",
    )

    args = argparse.Namespace(
        query="active inference",
        max_results=5,
        output_dir=str(output_dir),
        skip_arxiv=False,
        skip_s2=True,
        skip_openalex=True,
        resume=True,
        clear_corpus=False,
        start_year=None,
        config=None,
    )
    path = run_literature_search(
        args,
        project_root=tmp_path,
        arxiv_base_url=httpserver.url_for("/api/query"),
    )
    assert len(Corpus.load(path)) >= 1


@pytest.mark.parametrize(
    "mode",
    [
        "no-resume", "clear-corpus", "yaml-no-resume", "yaml-clear-corpus",
        "missing", "empty", "resume",
    ],
)
def test_force_search_inherits_provenance_only_with_retained_corpus(
    httpserver: HTTPServer, tmp_path: Path, mode: str
) -> None:
    output = tmp_path / "output"
    old = Paper("Prior active inference", arxiv_id="2301.12345", openalex_id="W1")
    if mode != "missing":
        Corpus([] if mode == "empty" else [old]).save(output / "data" / "corpus.jsonl")
    events = [
        {"source": "arXiv[1]", "success": True},
        {"source": "OpenAlex", "success": True},
        {"source": "Semantic Scholar", "success": False, "error_type": "TimeoutError"},
    ]
    prior = {
        "requested_sources": ["arxiv", "openalex", "semantic_scholar"],
        "events": events,
        "latest_source_status": {event["source"]: event for event in events},
        "reconciliation": {"source_total_unique_papers": 2},
        "total_unique_papers": 1,
    }
    report_path = output / "reports" / "search_provenance.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps(prior), encoding="utf-8")

    args = argparse.Namespace(
        query="active inference", max_results=1, output_dir=str(output),
        skip_arxiv=True, skip_s2=False, skip_openalex=True, force_search=True,
        resume=False if mode == "no-resume" else None,
        clear_corpus=True if mode == "clear-corpus" else None,
        start_year=None, config=None,
    )
    if mode.startswith("yaml-"):
        setting = "resume: false" if mode == "yaml-no-resume" else "clear_corpus: true"
        config = tmp_path / "config.yaml"
        config.write_text(f"project_config:\n  search:\n    {setting}\n", encoding="utf-8")
        args.config = str(config)
    httpserver.expect_request("/paper/search/bulk").respond_with_json(
        {"data": [{"paperId": "new", "title": "New active inference"}]}
    )
    base = httpserver.url_for("")
    path = run_literature_search(
        args,
        project_root=tmp_path,
        arxiv_base_url=httpserver.url_for("/api/query"),
        semantic_scholar_base_url=base,
        openalex_base_url=base,
    )
    corpus = Corpus.load(path, require_current=True)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    current = report["events"][-1]
    assert current["source"] == "Semantic Scholar" and current["success"] is True
    assert "s2:new" in corpus
    assert report["total_unique_papers"] == len(corpus)
    assert report["failed_events"] == 0
    statuses = literature_source_status(report)
    assert {name: status["success"] for name, status in statuses.items()} == {
        "arxiv": mode == "resume",
        "semantic_scholar": True,
        "openalex": mode == "resume",
    }
    if mode == "resume":
        assert len(corpus) == 2 and corpus.get(old.canonical_id) == old
        assert report["requested_sources"] == prior["requested_sources"]
        assert report["events"] == events + [current]
        assert report["latest_source_status"] == {
            **prior["latest_source_status"], "Semantic Scholar": current,
        }
        assert report["successful_events"] == 3
        assert report["reconciliation"] == prior["reconciliation"]
    else:
        assert len(corpus) == 1 and old.canonical_id not in corpus
        assert report["requested_sources"] == ["semantic_scholar"]
        assert report["events"] == [current]
        assert report["latest_source_status"] == {"Semantic Scholar": current}
        assert report["successful_events"] == 1
        assert "reconciliation" not in report


def test_run_literature_search_uses_defaults_without_manuscript_config(
    tmp_path: Path,
) -> None:
    args = argparse.Namespace(
        query="active inference",
        max_results=10,
        output_dir=str(tmp_path / "output"),
        skip_arxiv=True,
        skip_s2=True,
        skip_openalex=True,
        resume=False,
        clear_corpus=False,
        start_year=None,
        config=None,
    )
    run_literature_search(args, project_root=tmp_path)


def test_offline_rebuild_and_checkpoint_imports_do_not_initialize_http(
    tmp_path: Path, sample_papers: list[Paper]
) -> None:
    """Use a fresh interpreter so pytest collection cannot hide an eager client import."""
    source, rebuilt = tmp_path / "source", tmp_path / "rebuilt"
    corpus = Corpus(sample_papers)
    corpus.save(source / "data" / "corpus.jsonl")
    report = source / "reports" / "search_provenance.json"
    report.parent.mkdir()
    report.write_text(json.dumps({"total_unique_papers": len(corpus)}), encoding="utf-8")
    # Site startup can preload dependencies. Supply just the installed package directories.
    probe = """
import runpy
import sys

events = []
def guard(event, args):
    if event in {
        "socket.bind", "socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
        "socket.gethostbyaddr", "socket.sendto", "socket.sendmsg",
    }:
        events.append(event)
        raise RuntimeError(event)

sys.addaudithook(guard)
sys.path.extend(sys.argv[1:3])
sys.argv = sys.argv[3:]
runpy.run_path(sys.argv[0], run_name="__main__")
from knowledge_graph.llm_extraction import extract_assertions_llm
from knowledge_graph.llm_client import parse_llm_response

assert callable(extract_assertions_llm)
assert parse_llm_response("[]") == []
clients = {"requests", "urllib3", "literature.arxiv_client", "literature.semantic_scholar",
           "literature.openalex_client"}
assert not events, events  # urllib3 can catch the denial and continue
assert clients.isdisjoint(sys.modules), clients.intersection(sys.modules)
"""
    script = Path(__file__).resolve().parents[2] / "scripts" / "01_literature_search.py"
    subprocess.run(
        [
            sys.executable, "-I", "-B", "-S", "-c", probe,
            sysconfig.get_path("purelib"), sysconfig.get_path("platlib"),
            str(script), "--rebuild-from", str(source), "--output-dir", str(rebuilt),
        ],
        cwd=tmp_path,
        check=True,
        timeout=30,
    )
    assert len(read_snapshot(rebuilt / "data" / "corpus.jsonl")) == len(corpus)


def test_public_client_exports_keep_the_original_callables() -> None:
    import literature
    from literature import arxiv_client, openalex_client, semantic_scholar

    for client, names in (
        (arxiv_client, ("search_arxiv",)),
        (semantic_scholar, ("search_semantic_scholar", "get_paper_details", "get_citations")),
        (openalex_client, ("search_openalex", "get_work_by_doi")),
    ):
        for name in names:
            assert name in literature.__all__ and name in dir(literature)
            assert getattr(literature, name) is getattr(client, name)
    with pytest.raises(AttributeError, match="missing_client"):
        getattr(literature, "missing_client")


def test_offline_resume_is_read_only_and_rebuild_is_independent(tmp_path: Path):
    output = tmp_path / "output"
    data = output / "data"
    reports = output / "reports"
    data.mkdir(parents=True)
    reports.mkdir()
    raw = [
        Paper(title="Draft", arxiv_id="2410.06633"),
        Paper(title="Indexed", doi="10.48550/ArXiv.2410.06633", openalex_id="W1"),
    ]
    (data / "corpus.jsonl").write_text(
        "".join(json.dumps(p.to_dict()) + "\n" for p in raw), encoding="utf-8"
    )
    failure = {"source": "Semantic Scholar", "success": False}
    prior = {
        "total_unique_papers": 2, "events": [failure],
        "latest_source_status": {"Semantic Scholar": failure}, "failed_events": 1,
    }
    report = reports / "search_provenance.json"
    report.write_text(json.dumps(prior), encoding="utf-8")
    (data / "nanopublications.jsonl").write_text("prior extraction")
    original = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
    args = argparse.Namespace(
        query="active inference",
        max_results=10,
        output_dir=str(output),
        skip_arxiv=True,
        skip_s2=True,
        skip_openalex=True,
        resume=True,
        clear_corpus=False,
        start_year=None,
        config=None,
    )
    original_path = run_literature_search(args, project_root=tmp_path)
    assert len(read_snapshot(original_path)) == 2
    assert {p: p.read_bytes() for p in original} == original
    args.force_search = True
    with pytest.raises(ValueError, match="--rebuild-from"):
        run_literature_search(args, project_root=tmp_path)
    args.rebuild_from = output
    with pytest.raises(ValueError, match="cannot be combined"):
        run_literature_search(args, project_root=tmp_path)
    args.force_search = False
    with pytest.raises(ValueError, match="separate"):
        run_literature_search(args, project_root=tmp_path)
    with pytest.raises(ValueError, match="separate"):
        rebuild_snapshot(output, output / "nested")
    corrected = tmp_path / "corrected"
    args.output_dir = str(corrected)
    args.skip_arxiv = args.skip_s2 = args.skip_openalex = False
    path = run_literature_search(args, project_root=tmp_path)
    assert len(Corpus.load(path, require_current=True)) == 1
    assert list(read_snapshot(path)) == ["arxiv:2410.06633"]
    assert not (path.parent / "nanopublications.jsonl").exists()
    rebuilt = json.loads((corrected / "reports" / report.name).read_text())
    assert rebuilt.pop("reconciliation") == {
        "source_total_unique_papers": 2,
        "corpus_sha256": hashlib.sha256(original[original_path]).hexdigest(),
        "search_provenance_sha256": hashlib.sha256(original[report]).hexdigest(),
        "min_year": None,
    }
    assert rebuilt == {**prior, "total_unique_papers": 1}
    with pytest.raises(ValueError, match="empty"):
        rebuild_snapshot(output, corrected)
    args.rebuild_from = None
    args.force_search = True
    args.skip_arxiv = args.skip_s2 = args.skip_openalex = True
    run_literature_search(args, project_root=tmp_path)
    refreshed = json.loads((corrected / "reports" / report.name).read_text())
    assert refreshed["latest_source_status"] == prior["latest_source_status"]
    assert refreshed["failed_events"] == 1
    assert refreshed["reconciliation"]["source_total_unique_papers"] == 2
    assert {p: p.read_bytes() for p in original} == original


def test_rebuild_refuses_missing_or_invalid_provenance_and_empty_selection(tmp_path: Path):
    source, target = tmp_path / "source", tmp_path / "candidate"
    Corpus([Paper("Old", year=1999)]).save(source / "data" / "corpus.jsonl")
    with pytest.raises(FileNotFoundError):
        rebuild_snapshot(source, target)
    report = source / "reports" / "search_provenance.json"
    report.parent.mkdir()
    report.write_text("[]")
    with pytest.raises(ValueError, match="provenance"):
        rebuild_snapshot(source, target)
    report.write_text("{}")
    with pytest.raises(ValueError, match="No papers"):
        rebuild_snapshot(source, target, min_year=2000)
    assert not target.exists()


def test_bridge_source_counts_are_bounded_even_when_corpus_shrinks():
    corpus = Corpus(
        [Paper(title="Journal", doi="10.1/one"), Paper(title="Draft", arxiv_id="2410.06633")]
    )

    def bridge_search(_query: str, max_results: int) -> list[Paper]:
        return [Paper(title="Both", doi="10.1/one", arxiv_id="2410.06633")]

    events: list[dict[str, object]] = []
    search_source(
        "Bridge", bridge_search, "query", 1, corpus, __import__("logging").getLogger("test"), events
    )
    assert len(corpus) == 1
    assert events[0]["new"] == 0
    assert events[0]["duplicates"] == 1
    assert events[0]["net_corpus_change"] == -1
