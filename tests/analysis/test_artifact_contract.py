"""Tests for the cross-stage artifact contract."""

from __future__ import annotations

import json
from pathlib import Path

import networkx as nx
import pytest

from analysis.artifact_contract import validate_artifacts
from config import PIPELINE_VERSION
from knowledge_graph.hypothesis import STANDARD_HYPOTHESES
from knowledge_graph.llm_config import LLMConfig
from knowledge_graph.llm_extraction import extraction_input_hashes
from knowledge_graph.llm_prompts import hypothesis_dicts, prompt_version
from knowledge_graph.nanopublication import (
    Assertion,
    create_nanopub,
    serialize_nanopubs,
    serialize_nanopubs_to_trig,
)
from knowledge_graph.provenance import ExtractionProvenance, write_provenance_summary
from literature.corpus import Corpus
from literature.fulltext_assessment import assess_corpus
from literature.models import Paper


@pytest.fixture
def complete_artifact_project(tmp_path: Path) -> Path:
    project = tmp_path
    output = project / "output"
    data = output / "data"
    figures = output / "figures"
    manuscript = output / "manuscript"
    reports = output / "reports"
    for directory in (data, figures, manuscript, reports, project / "docs" / "manuscript"):
        directory.mkdir(parents=True)

    (project / "docs" / "manuscript" / "config.yaml").write_text(
        "analysis:\n  n_topics: 2\n  topic_stability_seeds: [42, 43]\n",
        encoding="utf-8",
    )
    figure_labels = "\n".join(f"fig:figure_{index}" for index in range(16))
    (project / "docs" / "manuscript" / "00_abstract.md").write_text(
        "Corpus {{CORPUS_SIZE}}\n" + figure_labels, encoding="utf-8"
    )
    corpus = Corpus()
    corpus.add(Paper(
        "Test paper", "active inference abstract", year=2024, doi="10.1/test", citation_count=1,
    ))
    input_hashes = extraction_input_hashes(
        corpus.papers, LLMConfig(), hypotheses=hypothesis_dicts(STANDARD_HYPOTHESES),
    )
    corpus.save(data / "corpus.jsonl")
    (data / "subfield_classification.json").write_text(
        json.dumps({"A1_formal": 1, "A2_philosophy": 0, "B_tools": 0, "C1_neuroscience": 0,
                    "C2_robotics": 0, "C3_language": 0, "C4_psychiatry": 0, "C5_biology": 0}),
        encoding="utf-8",
    )
    (data / "temporal_analysis.json").write_text(
        json.dumps({"year_counts": {"2024": 1}, "total_papers": 1,
                    "first_year": 2024, "last_year": 2024,
                    "current_year_is_partial": False, "cagr_end_year": 2024,
                    "current_year": 2024}), encoding="utf-8"
    )
    (data / "tfidf_data.json").write_text(
        json.dumps({"matrix": [[1.0]], "feature_names": ["term"],
                    "labels": ["A1_formal"], "doc_tokens": [["term"]]}), encoding="utf-8"
    )
    (data / "topics.json").write_text(
        json.dumps([{"topic_id": 0, "top_words": ["term"], "weights": [1.0]},
                    {"topic_id": 1, "top_words": ["other"], "weights": [1.0]}]), encoding="utf-8"
    )
    (data / "topic_stability.json").write_text(
        json.dumps({
            "n_topics": 2,
            "seeds": [42, 43],
            "primary_seed": 42,
            "pairwise_comparisons": [{"seed_a": 42, "seed_b": 43, "mean_jaccard": 1.0}],
            "mean_jaccard": 1.0,
            "min_jaccard": 1.0,
        }), encoding="utf-8"
    )
    graph = nx.DiGraph()
    graph.add_node("doi:10.1/test")
    nx.write_gml(graph, data / "citation_graph.gml")
    (data / "citation_network.json").write_text(
        json.dumps({"num_nodes": 1, "num_edges": 0}), encoding="utf-8"
    )

    assertion = Assertion("a1", "doi:10.1/test", "claim", "supports", "FEP_UNIVERSALITY", 0.9, 1)
    provenance = ExtractionProvenance.create(
        paper_id="doi:10.1/test", source_passage="abstract",
        model_id="gemma3:4b", llm_url="http://localhost:11434",
        pipeline_version=PIPELINE_VERSION, prompt_version=prompt_version(), run_id="run1"
    ).to_dict()
    provenance["extraction_input_sha256"] = input_hashes[assertion.paper_id]
    nanopub = create_nanopub(assertion, attribution="test", provenance=provenance)
    serialize_nanopubs([nanopub], data / "nanopublications.jsonl")
    serialize_nanopubs_to_trig([nanopub], data / "nanopublications.trig")
    write_provenance_summary(data / "nanopublications.jsonl",
                             reports / "extraction_provenance_summary.json")
    (data / "assertion_summary.json").write_text(
        json.dumps({"total_assertions": 1, "type_counts": {"supports": 1},
                    "per_hypothesis": {"FEP_UNIVERSALITY": {"supports": 1}}}), encoding="utf-8"
    )
    fixture_scores = {key: 0.0 for key in (
        "FEP_UNIVERSALITY", "AIF_OPTIMALITY", "MARKOV_BLANKET_REALISM", "PREDICTIVE_CODING",
        "SCALABILITY", "CLINICAL_UTILITY", "MORPHOGENESIS", "LANGUAGE_AIF")}
    fixture_scores["FEP_UNIVERSALITY"] = 1.0
    (data / "hypothesis_scores.json").write_text(json.dumps(fixture_scores), encoding="utf-8")
    for name, payload in {
        "analysis_run.json": {"seed": 42, "n_topics": 2, "topic_stability_seeds": [42, 43]},
        "hypothesis_trends.json": {}, "hypothesis_sensitivity.json": {},
        "fulltext_assessment.json": assess_corpus(corpus),
        "validation_metrics.json": {"sample_size": 1},
        "extraction_coverage.json": {"total_papers": 1, "eligible_papers": 1, "processed_papers": 1,
                                      "failed_papers": 0, "unprocessed_papers": 0,
                                      "assertions": 1,
                                      "run_id": "run1", "model_id": "gemma3:4b",
                                      "prompt_version": prompt_version(), "pipeline_version": PIPELINE_VERSION},
        "extraction_state.json": {"status": "complete", "run_id": "run1",
                                   "completion_ledger_version": 2, "assertions": 1,
                                   "extraction_input_sha256": input_hashes,
                                   "processed_paper_ids": ["doi:10.1/test"],
                                   "zero_assertion_paper_ids": [],
                                   "model_id": "gemma3:4b", "prompt_version": prompt_version(),
                                   "pipeline_version": PIPELINE_VERSION},
    }.items():
        (data / name).write_text(json.dumps(payload), encoding="utf-8")

    (reports / "search_provenance.json").write_text(json.dumps({
        "requested_sources": ["arxiv", "semantic_scholar", "openalex"],
        "latest_source_status": {
            "arXiv[1]": {"success": True},
            "Semantic Scholar": {"success": True},
            "OpenAlex": {"success": True},
        },
    }), encoding="utf-8")

    registry = {}
    for index in range(16):
        filename = f"figure_{index}.png"
        (figures / filename).write_bytes(b"png")
        registry[f"fig:figure_{index}"] = {"filename": filename}
    (figures / "figure_registry.json").write_text(json.dumps(registry), encoding="utf-8")
    (manuscript / "00_abstract.md").write_text("Corpus 1\n" + figure_labels, encoding="utf-8")
    (data / "manuscript_variables.json").write_text(
        json.dumps({"source_tokens": {"CORPUS_SIZE": ["00_abstract.md"]},
                    "variables": {"CORPUS_SIZE": "1"}}), encoding="utf-8"
    )

    return project


def test_validate_complete_artifact_fixture(complete_artifact_project: Path) -> None:
    project = complete_artifact_project
    output = project / "output"
    data = output / "data"
    reports = output / "reports"
    report = validate_artifacts(output, project)
    assert report["status"] == "pass", report["errors"]

    # Adversarial controls cover the fail-closed source and stability gates.
    search_path = reports / "search_provenance.json"
    search = json.loads(search_path.read_text(encoding="utf-8"))
    search["latest_source_status"]["arXiv[1]"]["success"] = False
    search_path.write_text(json.dumps(search), encoding="utf-8")
    incomplete_path = data / "topic_stability.json"
    incomplete = json.loads(incomplete_path.read_text(encoding="utf-8"))
    incomplete["pairwise_comparisons"] = []
    incomplete_path.write_text(json.dumps(incomplete), encoding="utf-8")
    fulltext_path = data / "fulltext_assessment.json"
    fulltext = json.loads(fulltext_path.read_text(encoding="utf-8"))
    fulltext["total_papers"] = 2
    fulltext["abstract_coverage"]["has_abstract"] = 0
    fulltext["fulltext_source_breakdown"]["none"] = 0
    fulltext_path.write_text(json.dumps(fulltext), encoding="utf-8")
    adversarial = validate_artifacts(output, project)
    assert any("arxiv" in error for error in adversarial["errors"])
    assert any("pairwise comparison count" in error for error in adversarial["errors"])
    assert any("full-text assessment total" in error for error in adversarial["errors"])
    assert any("full-text abstract_coverage" in error for error in adversarial["errors"])
    assert any("full-text fulltext_source_breakdown" in error for error in adversarial["errors"])


@pytest.mark.parametrize("requested", [[], ["arxiv", "openalex"]])
def test_skipped_source_cannot_weaken_release_contract(
    complete_artifact_project: Path, requested: list[str],
) -> None:
    output = complete_artifact_project / "output"
    path = output / "reports" / "search_provenance.json"
    report = json.loads(path.read_text())
    report["requested_sources"] = requested
    del report["latest_source_status"]["Semantic Scholar"]
    path.write_text(json.dumps(report))
    result = validate_artifacts(output, complete_artifact_project)
    assert result["status"] == "fail"
    assert "literature source did not complete successfully: semantic_scholar" in result["errors"]


def test_effective_seed_override_is_admitted_and_stale_stability_rejected(
    complete_artifact_project: Path,
) -> None:
    output = complete_artifact_project / "output"
    data = output / "data"
    run_path = data / "analysis_run.json"
    run = json.loads(run_path.read_text())
    run.update(seed=0, topic_stability_seeds=[42, 43, 0])
    run_path.write_text(json.dumps(run))
    stability_path = data / "topic_stability.json"
    stability = json.loads(stability_path.read_text())
    stability.update(
        primary_seed=0, seeds=[42, 43, 0],
        pairwise_comparisons=[
            {"seed_a": a, "seed_b": b, "mean_jaccard": 1.0}
            for a, b in ((42, 43), (42, 0), (43, 0))
        ],
    )
    stability_path.write_text(json.dumps(stability))
    result = validate_artifacts(output, complete_artifact_project)
    assert result["status"] == "pass", result["errors"]
    stability["primary_seed"] = 42
    stability_path.write_text(json.dumps(stability))
    result = validate_artifacts(output, complete_artifact_project)
    assert result["status"] == "fail"
    assert "topic stability primary seed does not match effective analysis run" in result["errors"]


def test_artifact_contract_rejects_noncanonical_duplicate_rows(
    complete_artifact_project: Path,
) -> None:
    output = complete_artifact_project / "output"
    path = output / "data" / "corpus.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps({"title": "Other title", "doi": "https://doi.org/10.1/TEST"}) + "\n"
        )
    report = validate_artifacts(output, complete_artifact_project)
    assert "corpus contains duplicate or invalid paper records" in report["errors"]


def test_artifact_contract_rejects_stale_nanopub_after_identity_change(
    complete_artifact_project: Path,
) -> None:
    output = complete_artifact_project / "output"
    path = output / "data" / "corpus.jsonl"
    paper = json.loads(path.read_text())
    paper["doi"] = "10.1/replacement"
    path.write_text(json.dumps(paper) + "\n", encoding="utf-8")
    report = validate_artifacts(output, complete_artifact_project)
    assert (
        "nanopublication references a paper ID absent from the reconciled corpus"
        in report["errors"]
    )


def test_missing_summary_does_not_disable_assertion_or_ledger_checks(
    complete_artifact_project: Path,
) -> None:
    output = complete_artifact_project / "output"
    data = output / "data"
    (output / "reports" / "extraction_provenance_summary.json").unlink()
    Corpus([Paper("Replacement", "eligible", doi="10.1/other")]).save(data / "corpus.jsonl")
    report = validate_artifacts(output, complete_artifact_project)
    assert report["status"] == "fail"
    assert "missing report artifact: extraction_provenance_summary.json" in report["errors"]
    assert "nanopublication references a paper ID absent from the reconciled corpus" in report["errors"]
    assert "completion ledger IDs absent from the eligible corpus: processed_paper_ids" in report["errors"]
    assert "citation graph paper IDs disagree with the reconciled corpus" in report["errors"]


@pytest.mark.parametrize(
    ("update", "error"),
    [
        ({"zero_assertion_paper_ids": ["doi:10.1/old"]},
         "completion ledger IDs absent from the eligible corpus: zero_assertion_paper_ids"),
        ({"processed_paper_ids": ["doi:10.1/old"]},
         "completion ledger IDs absent from the eligible corpus: processed_paper_ids"),
        ({"processed_paper_ids": ["doi:10.1/test", "doi:10.1/test"]},
         "duplicate completion ledger IDs: processed_paper_ids"),
        ({"processed_paper_ids": [None]}, "invalid completion ledger field: processed_paper_ids"),
        ({"zero_assertion_paper_ids": ["doi:10.1/test"]},
         "completion ledger outcomes disagree with persisted assertions"),
        ({"completion_ledger_version": 1}, "extraction state needs a version 2 completion ledger"),
        ({"completion_ledger_version": 2.0}, "extraction state needs a version 2 completion ledger"),
        ({"assertions": 0}, "extraction state disagrees with coverage: assertions"),
        ({"status": "running"}, "extraction state is not complete: running"),
        ({"run_id": "different"}, "extraction state disagrees with coverage: run_id"),
        ({"processed_paper_ids": []}, "completed paper IDs do not cover exactly the eligible corpus"),
    ],
)
def test_artifact_contract_requires_exact_completion_ledger(
    complete_artifact_project: Path, update: dict, error: str,
) -> None:
    output = complete_artifact_project / "output"
    state_path = output / "data" / "extraction_state.json"
    state_path.write_text(json.dumps({**json.loads(state_path.read_text()), **update}))
    report = validate_artifacts(output, complete_artifact_project)
    assert report["status"] == "fail"
    assert error in report["errors"]


def test_missing_nanopubs_cannot_hide_retired_zero_outcome(complete_artifact_project: Path):
    output = complete_artifact_project / "output"
    data = output / "data"
    (data / "nanopublications.jsonl").unlink()
    state_path = data / "extraction_state.json"
    state = json.loads(state_path.read_text())
    state["zero_assertion_paper_ids"] = ["doi:10.1/retired"]
    state_path.write_text(json.dumps(state))
    report = validate_artifacts(output, complete_artifact_project)
    assert "completion ledger IDs absent from the eligible corpus: zero_assertion_paper_ids" in report["errors"]
    assert "zero-assertion IDs are missing from completed paper IDs" in report["errors"]


def test_record_without_abstract_cannot_be_claimed_as_completed(complete_artifact_project: Path):
    output = complete_artifact_project / "output"
    data = output / "data"
    Corpus([Paper("Empty", doi="10.1/test")]).save(data / "corpus.jsonl")
    report = validate_artifacts(output, complete_artifact_project)
    assert "extraction eligible-paper count disagrees with corpus abstracts" in report["errors"]
    assert "nanopublication references an ineligible paper" in report["errors"]
    assert "completion ledger IDs absent from the eligible corpus: processed_paper_ids" in report["errors"]


def test_artifact_contract_rejects_stale_stored_source_evidence(complete_artifact_project: Path):
    output = complete_artifact_project / "output"
    data = output / "data"
    path = data / "corpus.jsonl"
    row = json.loads(path.read_text())
    row["source_records"] = [{"title": "other", "doi": "10.1/test"}]
    path.write_text(json.dumps(row) + "\n")
    (data / "extraction_state.json").write_text("[]")
    errors = validate_artifacts(output, complete_artifact_project)["errors"]
    assert any("invalid corpus snapshot" in error for error in errors)
    assert "invalid extraction completion ledger" in errors
    path.write_text('{"title": "Test", "identifier_aliases": ["invalid"]}\n')
    errors = validate_artifacts(output, complete_artifact_project)["errors"]
    assert any("invalid corpus record" in error for error in errors)


def test_validation_sample_rejects_a_stale_extraction(complete_artifact_project: Path):
    from analysis.validation_sample import build_stratified_sample

    data = complete_artifact_project / "output" / "data"
    Corpus([Paper("New", "abstract", doi="10.1/other")]).save(data / "corpus.jsonl")
    with pytest.raises(ValueError, match="no matching snapshot paper"):
        build_stratified_sample(data / "nanopublications.jsonl", data / "corpus.jsonl")


def test_unreadable_extraction_inputs_do_not_suppress_other_identity_checks(
    complete_artifact_project: Path,
):
    output = complete_artifact_project / "output"
    data = output / "data"
    report_path = output / "reports" / "extraction_provenance_summary.json"
    report_path.write_text("invalid")
    state = data / "extraction_state.json"
    state.write_text("invalid")
    Corpus([Paper("Replacement", "abstract", doi="10.1/other")]).save(data / "corpus.jsonl")
    errors = validate_artifacts(output, complete_artifact_project)["errors"]
    assert "provenance summary does not match nanopublication JSONL" in errors
    assert "invalid extraction completion ledger" in errors
    assert "nanopublication references a paper ID absent from the reconciled corpus" in errors
    (data / "nanopublications.jsonl").write_text("invalid")
    state.write_text(json.dumps({"processed_paper_ids": ["doi:10.1/test"]}))
    errors = validate_artifacts(output, complete_artifact_project)["errors"]
    assert "cannot read nanopublication records" in errors
    assert "completion ledger IDs absent from the eligible corpus: processed_paper_ids" in errors


@pytest.mark.parametrize("update", [
    {"citation_count": 238},
    {"title": "Corrected title"},
    {"abstract": "Different evidence"},
    {"year": 2025},
    {"references": ["openalex:W33"]},
])
def test_same_id_cannot_validate_stale_evidence_or_scores(complete_artifact_project: Path, update: dict):
    output = complete_artifact_project / "output"
    data = output / "data"
    corpus = data / "corpus.jsonl"
    corpus.write_text(json.dumps({**json.loads(corpus.read_text()), **update}) + "\n")
    # A stale score must never even be interpreted when its inputs fail.
    (data / "hypothesis_scores.json").write_text("invalid")
    report = validate_artifacts(output, complete_artifact_project)
    assert report["status"] == "fail"
    assert any("extraction input validation failed" in error for error in report["errors"])
    if "citation_count" in update:
        assert any("citation count disagrees" in error for error in report["errors"])


@pytest.mark.parametrize("new_settings", [
    "llm_extraction:\n  min_confidence: 0.8\n",
    "llm_extraction:\n  temperature: 0.0\n",
    "hypothesis_definitions:\n  H1:\n    name: Changed\n    description: New question\n",
])
def test_publication_recomputes_the_actual_request_from_configuration(
    complete_artifact_project: Path, new_settings: str,
):
    config = complete_artifact_project / "docs" / "manuscript" / "config.yaml"
    config.write_text(config.read_text() + new_settings)
    report = validate_artifacts(complete_artifact_project / "output", complete_artifact_project)
    assert any("incompatible extraction inputs for assertion" in error for error in report["errors"])


def test_artifact_validation_checks_zero_outcome_digest_independently(
    complete_artifact_project: Path,
):
    output = complete_artifact_project / "output"
    data = output / "data"
    path = data / "corpus.jsonl"
    paper = Paper("No retained assertion", "Original text", year=2024, doi="10.1/empty")
    corpus = Corpus.load(path)
    corpus.add(paper)
    corpus.save(path)
    ledger = data / "extraction_state.json"
    state = json.loads(ledger.read_text())
    state["processed_paper_ids"].append(paper.canonical_id)
    state["zero_assertion_paper_ids"] = [paper.canonical_id]
    state["extraction_input_sha256"][paper.canonical_id] = "0" * 64
    ledger.write_text(json.dumps(state))
    report = validate_artifacts(output, complete_artifact_project)
    assert any("incompatible extraction inputs in completion ledger" in e for e in report["errors"])


def test_artifact_validation_catches_balanced_but_stale_fulltext_format(complete_artifact_project: Path):
    output = complete_artifact_project / "output"
    path = output / "data" / "fulltext_assessment.json"
    data = json.loads(path.read_text())
    data["identifier_coverage"]["arxiv_id"] = 1
    data["fulltext_format"].update(no_fulltext_available=0, latex_source_and_pdf=1)
    path.write_text(json.dumps(data))
    errors = validate_artifacts(output, complete_artifact_project)["errors"]
    for group in ("identifier_coverage", "fulltext_format"):
        assert f"full-text {group} disagrees with reconciled identifiers" in errors
