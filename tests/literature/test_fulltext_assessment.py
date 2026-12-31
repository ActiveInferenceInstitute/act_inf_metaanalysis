"""Tests for literature.fulltext_assessment."""

from __future__ import annotations

import csv
from pathlib import Path

from analysis.pilot_protocol import prepare_pilot_queues
from literature.corpus import Corpus
from literature.fulltext_assessment import assess_corpus
from literature.models import Paper


def test_assess_corpus_reports_coverage(sample_papers: list[Paper]) -> None:
    corpus = Corpus()
    for paper in sample_papers:
        corpus.add(paper)
    report = assess_corpus(corpus)
    assert report["total_papers"] == len(sample_papers)
    assert "abstract_coverage" in report
    assert "pdf_availability" in report


def test_assess_corpus_pdf_domains_and_malformed_urls() -> None:
    corpus = Corpus()
    corpus.add(
        Paper(
            title="With PDF",
            abstract="active inference",
            authors=[],
            year=2020,
            pdf_url="https://arxiv.org/pdf/1709.02341.pdf",
        )
    )
    corpus.add(
        Paper(
            title="Bad URL",
            abstract="free energy",
            authors=[],
            year=2021,
            pdf_url="not-a-valid-url",
        )
    )
    report = assess_corpus(corpus)
    domains = report["pdf_domain_breakdown"]
    assert "arxiv.org" in domains or len(domains) >= 1
    assert report["pdf_availability"]["has_pdf_url"] == 2


def test_reconciled_identifiers_drive_coverage_and_pilot_selection(tmp_path: Path) -> None:
    # Only the discarded observation carries the arXiv and S2 fields.
    paper = Paper(
        "Published", "abstract", doi="10.1/j", year=2023, venue="Journal", citation_count=7,
    )
    linked = Paper("Draft", doi="10.1/J", arxiv_id="2201.00001", s2_id="P1")
    corpus = Corpus([
        paper, linked,
        Paper("arXiv DOI", doi="10.48550/arxiv.2201.00002"),
        Paper("URL", openalex_id="W3", pdf_url="https://arxiv.org/pdf/2201.00003v2"),
        Paper("Submission", arxiv_id="2201.00004"),
        Paper("Publisher", doi="10.1/p", pdf_url="https://publisher.example/p.pdf"),
        Paper("Missing", openalex_id="W4"),
    ])
    path = tmp_path / "data" / "corpus.jsonl"
    corpus.save(path)
    restored = Corpus.load(path, require_current=True)
    assert restored.get(paper.canonical_id).arxiv_id is None
    report = assess_corpus(restored)
    assert report["identifier_coverage"] == {
        "doi": 3, "arxiv_id": 4, "s2_id": 1, "openalex_id": 2,
    }
    assert report["fulltext_format"] == {
        "latex_source_and_pdf": 4, "publisher_pdf_only": 1, "no_fulltext_available": 1,
    }
    assert report["pdf_availability"]["has_pdf_url"] == 2
    prepare_pilot_queues(tmp_path)
    with (tmp_path / "validation" / "fulltext_pilot_queue.csv").open() as handle:
        rows = {row["paper_id"]: row for row in csv.DictReader(handle)}
    assert len(rows) == 5
    assert rows[paper.canonical_id]["full_text_source"] == "arxiv"
    assert rows[paper.canonical_id]["pdf_url"] == ""
