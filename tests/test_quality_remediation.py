"""Tests for quality remediation modules (corpus invariant, weights, validation)."""

from __future__ import annotations

import hashlib
import json
import logging
from itertools import permutations
from pathlib import Path

import networkx as nx
import pytest

from config import PROJECT_ROOT
from analysis.citation_network import build_citation_graph, build_reference_index, resolve_citations
from analysis.source_status import literature_source_status
from analysis.validation_sample import build_stratified_sample
from analysis.validation_labeling import (
    apply_primary_rule_protocol,
    apply_secondary_rule_protocol,
)
from analysis.validation_metrics import classify_error, compute_validation_metrics
from knowledge_graph.hypothesis_weights import WeightPolicy, score_hypothesis_with_policy
from knowledge_graph.llm_extraction import LLMConfig, extract_assertions_llm
from knowledge_graph.nanopublication import Assertion, deserialize_nanopubs
from knowledge_graph.provenance import ExtractionProvenance, summarize_provenance
from literature.corpus import Corpus, read_snapshot
from literature.fulltext_assessment import assess_corpus
from literature.models import Paper
from manuscript.variables import compute_variables


def test_drop_before_year_mutates_corpus():
    corpus = Corpus(
        [
            Paper(title="old", year=1977, doi="10.1/old"),
            Paper(title="ok", year=2010, doi="10.1/ok"),
        ]
    )
    removed = corpus.drop_before_year(2000)
    assert removed == 1
    assert len(corpus) == 1
    assert corpus.papers[0].year == 2010


def test_corpus_load_applies_min_year(tmp_path: Path):
    corpus = Corpus(
        [
            Paper(title="old", year=1977, doi="10.1/old"),
            Paper(title="ok", year=2010, doi="10.1/ok"),
        ]
    )
    path = tmp_path / "corpus.jsonl"
    corpus.save(path)
    loaded = Corpus.load(path, min_year=2000)
    assert len(loaded) == 1


def test_weight_policies_differ():
    assertions = [
        Assertion(
            assertion_id="a1",
            paper_id="p1",
            claim="c",
            assertion_type="supports",
            hypothesis_id="FEP_UNIVERSALITY",
            confidence=1.0,
            citation_count=100,
        ),
        Assertion(
            assertion_id="a2",
            paper_id="p2",
            claim="c",
            assertion_type="contradicts",
            hypothesis_id="FEP_UNIVERSALITY",
            confidence=1.0,
            citation_count=1,
        ),
    ]
    log_score = score_hypothesis_with_policy(
        assertions, "FEP_UNIVERSALITY", WeightPolicy.LOG_CITATION
    )
    uniform_score = score_hypothesis_with_policy(
        assertions, "FEP_UNIVERSALITY", WeightPolicy.UNIFORM
    )
    assert log_score != uniform_score


def test_parse_confidence_robust_to_words_and_percents():
    """A word/percent/garbage confidence must never crash extraction."""
    from knowledge_graph.llm_extraction import _parse_confidence

    assert _parse_confidence("high") == 0.8
    assert _parse_confidence("HIGH") == 0.8
    assert _parse_confidence("very high") == 0.9
    assert _parse_confidence(0.7) == 0.7
    assert _parse_confidence("0.7") == 0.7
    assert _parse_confidence("80%") == 0.8
    assert _parse_confidence(85) == 1.0  # bare out-of-range number clamps
    assert _parse_confidence(1.5) == 1.0
    assert _parse_confidence(-0.3) == 0.0
    assert _parse_confidence("garbage") == 0.5
    assert _parse_confidence("") == 0.5
    assert 0.0 <= _parse_confidence("anything") <= 1.0


def test_rule_protocols_produce_labels():
    """The reference protocols are deterministic keyword rules, not humans."""
    abstract = "We show that the free energy principle is universal and self-organizing."
    primary = apply_primary_rule_protocol(abstract, "FEP_UNIVERSALITY")
    secondary = apply_secondary_rule_protocol(abstract, "FEP_UNIVERSALITY")
    assert primary.triage in {"supports", "contradicts", "neutral", "irrelevant"}
    assert secondary.triage in {"supports", "contradicts", "neutral", "irrelevant"}
    # Determinism: identical input yields identical labels.
    assert apply_primary_rule_protocol(abstract, "FEP_UNIVERSALITY").triage == primary.triage


def test_validation_metrics_on_labeled_rows():
    rows = [
        {
            "ref_triage": "supports",
            "secondary_triage": "supports",
            "pipeline_triage": "supports",
            "evidence_quote": "free energy",
            "abstract_excerpt": "This paper discusses free energy.",
            "evidence_status": "mentions",
            "evidence_type": "theoretical",
            "ref_evidence_status": "mentions",
            "ref_evidence_type": "theoretical",
        },
        {
            "ref_triage": "irrelevant",
            "secondary_triage": "neutral",
            "pipeline_triage": "supports",
            "evidence_quote": "",
            "abstract_excerpt": "Unrelated topic.",
            "evidence_status": "mentions",
            "evidence_type": "none",
            "ref_evidence_status": "no_evidence",
            "ref_evidence_type": "none",
        },
    ]
    metrics = compute_validation_metrics(rows)
    assert metrics["sample_size"] == 2
    assert metrics["reference_kind"] == "deterministic_rule_based"
    assert "kappa_interrule" in metrics
    assert "kappa_reference_pipeline" in metrics
    # Row 1 has a verbatim quote present in its abstract → fidelity measured.
    assert metrics["quote_fidelity_rate"] == 1.0
    assert metrics["quote_fidelity_status"] == "measured"


def test_validation_metrics_quote_fidelity_na_when_no_quotes():
    """Zero stored quotes → N/A, not a misleading 0.0 fidelity rate."""
    rows = [
        {
            "ref_triage": "supports",
            "secondary_triage": "neutral",
            "pipeline_triage": "supports",
            "evidence_quote": "",
            "abstract_excerpt": "Some abstract text.",
            "evidence_status": "mentions",
            "evidence_type": "theoretical",
            "ref_evidence_status": "mentions",
            "ref_evidence_type": "theoretical",
        }
    ]
    metrics = compute_validation_metrics(rows)
    assert metrics["quote_fidelity_rate"] is None
    assert metrics["quote_fidelity_status"] == "not_applicable_no_evidence_quotes"


def test_classify_error_detects_each_known_bad_case():
    """Proof-of-detection: classify_error must fire on each planted defect shape,
    not just return "none" on well-formed rows (BUILD-time detection proof, not
    deferred until an auditor demands it)."""
    base = {
        "ref_triage": "supports",
        "pipeline_triage": "supports",
        "evidence_quote": "free energy",
        "abstract_excerpt": "This paper discusses free energy.",
        "evidence_status": "mentions",
        "evidence_type": "theoretical",
        "ref_evidence_status": "mentions",
        "ref_evidence_type": "theoretical",
    }

    over_extraction = {**base, "ref_triage": "irrelevant", "pipeline_triage": "supports"}
    assert classify_error(over_extraction) == "over_extraction"

    direction_inversion = {**base, "ref_triage": "supports", "pipeline_triage": "contradicts"}
    assert classify_error(direction_inversion) == "direction_inversion"

    quote_mismatch = {**base, "evidence_quote": "not in the abstract"}
    assert classify_error(quote_mismatch) == "quote_mismatch"

    triage_mismatch = {**base, "ref_triage": "supports", "pipeline_triage": "neutral"}
    assert classify_error(triage_mismatch) == "triage_mismatch"

    evidence_status_error = {**base, "evidence_status": "explicit_claim"}
    assert classify_error(evidence_status_error) == "evidence_status_error"

    evidence_type_error = {**base, "evidence_type": "empirical"}
    assert classify_error(evidence_type_error) == "evidence_type_error"

    assert classify_error(base) == "none"


def test_provenance_summary():
    record = {
        "provenance": ExtractionProvenance.create(
            paper_id="doi:10.1/x",
            source_passage="abstract text",
            model_id="gemma3:4b",
            llm_url="http://localhost:11434",
            pipeline_version="2.0.1",
            run_id="abc",
        ).to_dict()
    }
    summary = summarize_provenance([record])
    assert summary["total"] == 1


def test_corpus_size_alignment_when_output_present(tmp_path: Path) -> None:
    """Compare the graph, extraction and manuscript using the same snapshot keys."""
    root = PROJECT_ROOT
    corpus_path = root / "output" / "data" / "corpus.jsonl"
    if not corpus_path.exists():
        pytest.skip("pipeline output not present")
    variables = compute_variables(root / "output", project_root=root)
    assert variables["CORPUS_SIZE"] == variables["CITATION_NODES"]
    snapshot = read_snapshot(corpus_path)
    assert str(len(snapshot)) == variables["CORPUS_SIZE"]
    assert set(nx.read_gml(corpus_path.with_name("citation_graph.gml"))) == set(snapshot)
    years = [p.year for p in snapshot.values() if p.year is not None]
    if years:
        assert min(years) >= int(variables["INCLUSION_YEAR_START"])
    nanopub_path = corpus_path.with_name("nanopublications.jsonl")
    assertions = [obj.assertion for obj in deserialize_nanopubs(nanopub_path)]
    assert all(a.paper_id in snapshot and snapshot[a.paper_id].abstract for a in assertions)
    current = Corpus.load(corpus_path, min_year=2000)
    current_ids = {p.canonical_id for p in current.papers}
    if current_ids == set(snapshot):
        assert len(Corpus.load(corpus_path, require_current=True)) == len(snapshot)
        return

    # Only the tracked, unversioned publication has this known discrepancy.
    # A different stale snapshot must not silently inherit this exception.
    assert hashlib.sha256(corpus_path.read_bytes()).hexdigest() == (
        "728bc398340a47621e6005c7f1cdf5954d4b08d1b88c527e713a0339750229b2"
    )
    with pytest.raises(ValueError, match="--rebuild-from"):
        Corpus.load(corpus_path, require_current=True)
    assert len(snapshot) == 1106 and len(current) == 1075
    assert sum(bool(p.abstract) for p in current.papers) == 1041
    assert all(current.get(key) is not None for p in snapshot.values() for key in p.identifiers)
    assert all(current.get(key).abstract for key, p in snapshot.items() if p.abstract)
    retired = [a.paper_id for a in assertions if a.paper_id not in current_ids]
    assert (len(assertions), len(retired), len(set(retired))) == (2561, 153, 63)
    stale_counts = [
        a.paper_id for a in assertions if a.paper_id in current_ids
        and current.get(a.paper_id).citation_count != a.citation_count
    ]
    assert (len(stale_counts), len(set(stale_counts))) == (55, 23)
    assert stale_counts.count("arxiv:1906.10184") == 2
    assert current.get("arxiv:1906.10184").citation_count == 238
    historical = tmp_path / "partial" / "nanopublications.jsonl"
    historical.parent.mkdir()
    partial = b"".join(
        line for line in nanopub_path.read_bytes().splitlines(keepends=True)
        if json.loads(line)["assertion"]["paper_id"] == "arxiv:1906.10184"
    )
    historical.write_bytes(partial)
    with pytest.raises(RuntimeError, match="citation count disagrees"):
        extract_assertions_llm(
            current.papers, LLMConfig(nanopub_path=str(historical), max_papers=0),
        )
    assert historical.read_bytes() == partial and list(historical.parent.iterdir()) == [historical]

    corrected = tmp_path / "rebuilt.jsonl"
    current.save(corrected)
    assert hashlib.sha256(corrected.read_bytes()).hexdigest() == (
        "854176168caa5df33159eb9ecc91b0946f93e986da2be5f1c41e463cf308c0db"
    )
    reloaded = Corpus.load(corrected, require_current=True)
    reloaded.save(tmp_path / "round-trip.jsonl")
    assert (tmp_path / "round-trip.jsonl").read_bytes() == corrected.read_bytes()
    saved = [json.loads(line) for line in corrected.read_text().splitlines()]
    inputs = [Paper.from_dict(item) for row in saved for item in row.get("source_records", [row])]
    assert len(inputs) == len(snapshot)
    assert {paper.historical_id: paper for paper in inputs} == snapshot
    index = build_reference_index(reloaded.papers)
    keys = {key for paper in snapshot.values() for key in paper.identifiers}
    assert len(keys) == 1687
    assert all(index[key] == current.get(key).canonical_id for key in keys)
    citations = resolve_citations(reloaded.papers, index, logging.getLogger(__name__))
    graph = build_citation_graph(reloaded.papers, citations)
    assert graph.number_of_edges() == 4822 and nx.number_of_selfloops(graph) == 0
    report = assess_corpus(reloaded)
    assert report["identifier_coverage"] == {
        "doi": 596, "arxiv_id": 606, "s2_id": 0, "openalex_id": 509,
    }
    assert report["fulltext_format"] == {
        "latex_source_and_pdf": 606, "publisher_pdf_only": 376, "no_fulltext_available": 93,
    }
    sample = build_stratified_sample(nanopub_path, corpus_path, fraction=1.0)
    assert len(sample) == len(assertions)
    assert all(row.abstract_excerpt == snapshot[row.paper_id].abstract[:400] for row in sample)
    reports = root / "output" / "reports"
    status = literature_source_status(json.loads((reports / "search_provenance.json").read_text()))
    assert not status["semantic_scholar"]["success"]
    contract = json.loads((reports / "artifact_contract.json").read_text())
    assert contract["status"] == "fail"
    assert "literature source did not complete successfully: semantic_scholar" in contract["errors"]

    rows = list(snapshot.values())
    for draft_line, publication_line in ((232, 798), (255, 978)):
        draft, publication = rows[draft_line - 1], rows[publication_line - 1]
        assert draft.abstract and not publication.abstract
        assert current.get(draft.canonical_id) == draft
        assert current.get(publication.canonical_id) == publication
        assert sum(a.paper_id == draft.historical_id for a in assertions) == 2

    # Archived OpenAlex PDF URLs identify both of these submissions. The
    # second publication needs the original preprint as its abstract donor.
    for draft_line, publication_line in ((319, 1065), (365, 1007)):
        draft, publication = rows[draft_line - 1], rows[publication_line - 1]
        assert publication.arxiv_id is None
        assert draft.canonical_id in publication.identifiers
        merged = reloaded.get(draft.canonical_id)
        assert merged is reloaded.get(publication.canonical_id)
        assert merged.canonical_id == publication.canonical_id
        assert merged.abstract == draft.abstract
        assert merged.abstract_source_id == (None if publication.abstract else draft.historical_id)
        assert merged.citation_count == publication.citation_count
        assert merged.references == publication.references

    # Both OpenAlex rows score nine. Only the two preprint records have
    # a shared ID. A matching title cannot move 2024 citations to the journal.
    draft, indexed, journal = (rows[i - 1] for i in (155, 989, 1083))
    assert indexed.metadata_completeness == journal.metadata_completeness == 9
    for order in permutations((draft, indexed, journal)):
        pair = Corpus(list(order))
        assert len(pair) == 2
        assert pair.get(draft.canonical_id) == indexed
        assert pair.get(journal.canonical_id) == journal
        assert (indexed.year, indexed.citation_count, len(indexed.references)) == (2024, 9, 0)
        assert (journal.year, journal.citation_count, len(journal.references)) == (2025, 5, 145)
        path = tmp_path / "corrected.jsonl"
        pair.save(path)
        assert set(read_snapshot(path)) == {draft.canonical_id, journal.canonical_id}
        assert Corpus.load(path, require_current=True).papers == pair.papers


def test_compute_variables_inclusion_period(tmp_path: Path):
    manuscript = tmp_path / "docs" / "manuscript"
    manuscript.mkdir(parents=True)
    (manuscript / "config.yaml").write_text(
        "project_config:\n  search:\n    start_year: 2000\n"
    )
    data = tmp_path / "data"
    data.mkdir()
    (data / "corpus.jsonl").write_text(
        '{"title":"t","year":2010,"doi":"10.1/a"}\n'
        '{"title":"t2","year":2020,"doi":"10.1/b"}\n'
    )
    (data / "temporal_analysis.json").write_text(
        '{"first_year":2010,"last_year":2020,"year_counts":{"2010":1,"2020":1},"cagr":0.1,"doubling_time":2.0,"peak_year":2020}'
    )
    (data / "citation_network.json").write_text(
        '{"num_edges":1,"num_nodes":2,"connected_components":1,"density":0.01,"avg_in_degree":0.5}'
    )
    (data / "subfield_classification.json").write_text('{"A1_formal":1,"A2_philosophy":1}')
    vars_ = compute_variables(tmp_path, project_root=tmp_path)
    assert vars_["CORPUS_SIZE"] == "2"
    assert vars_["CITATION_NODES"] == "2"
    assert vars_["INCLUSION_YEAR_START"] == "2000"
    assert vars_["INCLUSION_PERIOD"] == "2000–2020"
