"""Tests for knowledge_graph.kg_runner."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

import pytest
from pytest_httpserver import HTTPServer

from config import PIPELINE_VERSION
from config_loader import load_kg_config
from knowledge_graph.hypothesis import (
    STANDARD_HYPOTHESES,
    configure_hypotheses,
    load_hypotheses_from_config,
)
from knowledge_graph.kg_runner import run_knowledge_graph_pipeline
from knowledge_graph.llm_config import LLMConfig
from knowledge_graph.llm_extraction import extract_assertions_llm, extraction_input_hashes
from knowledge_graph.llm_prompts import hypothesis_dicts, prompt_version
from knowledge_graph.nanopublication import (
    Assertion,
    create_nanopub,
    deserialize_nanopubs,
    serialize_nanopubs,
)
from knowledge_graph.provenance import ExtractionProvenance
from literature.corpus import Corpus
from literature.models import Paper
from tests.knowledge_graph.llm_extraction_fixtures import (
    httpserver_base_url,
    make_paper,
    valid_llm_response,
)


def _seed_nanopubs(
    corpus: Corpus, nanopub_path: Path, *, config_path: Path | None = None, zero_result: bool = False,
) -> None:
    settings = load_kg_config(config_path) if config_path else {}
    config = LLMConfig.from_settings(settings)
    definitions = load_hypotheses_from_config(config_path) if config_path else STANDARD_HYPOTHESES
    version = settings.get("pipeline_version") or PIPELINE_VERSION
    hashes = extraction_input_hashes(
        corpus.papers, config, version, hypotheses=hypothesis_dicts(definitions),
    )
    nanopubs = []
    for paper in corpus.papers:
        if not paper.abstract or zero_result:
            continue
        assertion = Assertion(
            assertion_id=f"test_{paper.canonical_id}",
            paper_id=paper.canonical_id,
            claim="Cached assertion for runner test.",
            assertion_type="supports",
            hypothesis_id="FEP_UNIVERSALITY",
            confidence=0.9,
            citation_count=paper.citation_count or 0,
        )
        provenance = ExtractionProvenance.create(
            paper_id=paper.canonical_id, source_passage=paper.abstract, model_id=config.model,
            llm_url=config.base_url, pipeline_version=version, run_id="previous",
        ).to_dict()
        provenance["extraction_input_sha256"] = hashes[paper.canonical_id]
        nanopubs.append(create_nanopub(assertion, attribution="test", provenance=provenance))
    serialize_nanopubs(nanopubs, nanopub_path)
    state = {
        "completion_ledger_version": 2, "status": "complete", "run_id": "previous",
        "assertions": len(nanopubs), "model_id": config.model,
        "prompt_version": prompt_version(), "pipeline_version": version,
        "processed_paper_ids": sorted(hashes),
        "zero_assertion_paper_ids": sorted(hashes) if zero_result else [],
        "extraction_input_sha256": hashes,
    }
    nanopub_path.with_name("extraction_state.json").write_text(json.dumps(state))


def test_kg_runner_skips_llm_when_corpus_covered(
    sample_papers: list,
    tmp_path: Path,
) -> None:
    corpus = Corpus()
    for paper in sample_papers:
        corpus.add(paper)

    corpus_path = tmp_path / "corpus.jsonl"
    corpus.save(corpus_path)

    output_dir = tmp_path / "output"
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True)
    _seed_nanopubs(
        corpus, data_dir / "nanopublications.jsonl",
        config_path=Path(__file__).resolve().parents[2] / "docs" / "manuscript" / "config.yaml",
    )

    args = argparse.Namespace(
        corpus=str(corpus_path),
        output_dir=str(output_dir),
        config=None,
        llm_model="gemma3:4b",
        llm_url="http://127.0.0.1:11434",
        checkpoint_interval=50,
        clear_assertions=False,
        max_papers=None,
    )
    project_root = Path(__file__).resolve().parents[2]
    run_knowledge_graph_pipeline(args, project_root=project_root)

    assert (data_dir / "hypothesis_scores.json").exists()
    assert (data_dir / "hypothesis_trends.json").exists()
    assert (data_dir / "assertion_summary.json").exists()


def test_kg_runner_loads_yaml_config(
    sample_papers: list,
    tmp_path: Path,
) -> None:
    corpus = Corpus()
    for paper in sample_papers:
        corpus.add(paper)
    corpus_path = tmp_path / "corpus.jsonl"
    corpus.save(corpus_path)

    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
project_config:
  knowledge_graph:
    checkpoint_interval: 25
    clear_assertions: false
  llm_extraction:
    model: test-model
    base_url: http://127.0.0.1:11434
""".strip(),
        encoding="utf-8",
    )

    output_dir = tmp_path / "output"
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True)
    _seed_nanopubs(corpus, data_dir / "nanopublications.jsonl", config_path=config_path)

    args = argparse.Namespace(
        corpus=str(corpus_path),
        output_dir=str(output_dir),
        config=str(config_path),
        llm_model="gemma3:4b",
        llm_url="http://127.0.0.1:11434",
        checkpoint_interval=50,
        clear_assertions=False,
        max_papers=None,
    )
    run_knowledge_graph_pipeline(args, project_root=tmp_path)
    assert args.checkpoint_interval == 25
    assert args.llm_model == "test-model"


def test_kg_runner_removes_stale_checkpoint(
    sample_papers: list,
    tmp_path: Path,
) -> None:
    corpus = Corpus()
    for paper in sample_papers:
        corpus.add(paper)
    corpus_path = tmp_path / "corpus.jsonl"
    corpus.save(corpus_path)

    output_dir = tmp_path / "output"
    data_dir = output_dir / "data"
    data_dir.mkdir(parents=True)
    _seed_nanopubs(
        corpus, data_dir / "nanopublications.jsonl",
        config_path=Path(__file__).resolve().parents[2] / "docs" / "manuscript" / "config.yaml",
    )
    stale = output_dir / "llm_checkpoint.jsonl"
    stale.write_text('{"stale": true}\n', encoding="utf-8")

    args = argparse.Namespace(
        corpus=str(corpus_path),
        output_dir=str(output_dir),
        config=None,
        llm_model="gemma3:4b",
        llm_url="http://127.0.0.1:11434",
        checkpoint_interval=50,
        clear_assertions=False,
        max_papers=None,
    )
    project_root = Path(__file__).resolve().parents[2]
    run_knowledge_graph_pipeline(args, project_root=project_root)
    assert not stale.exists()


def test_clear_cannot_remove_historical_extraction_before_identity_check(tmp_path: Path):
    output = tmp_path / "historical"
    data = output / "data"
    data.mkdir(parents=True)
    path = data / "corpus.jsonl"
    source = Paper("Original", "abstract", doi="10.1/Case")
    path.write_text(json.dumps(source.to_dict()) + "\n")
    for name in ("extraction_state.json", "extraction_coverage.json", "nanopublications.jsonl"):
        (data / name).write_text("preserve this checkpoint")
    legacy = output / "llm_checkpoint.jsonl"
    legacy.write_text("preserve legacy file")
    originals = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
    args = argparse.Namespace(
        corpus=str(path), output_dir=str(output), config=None,
        llm_model=None, llm_url=None, max_papers=0, checkpoint_interval=10, clear_assertions=True,
    )
    with pytest.raises(ValueError, match="--rebuild-from"):
        run_knowledge_graph_pipeline(args, project_root=tmp_path)
    corrected = tmp_path / "other" / "corpus.jsonl"
    Corpus([source]).save(corrected)
    args.corpus = str(corrected)
    with pytest.raises(ValueError, match="different corpus"):
        run_knowledge_graph_pipeline(args, project_root=tmp_path)
    assert {p: p.read_bytes() for p in originals} == originals


@pytest.mark.parametrize("zero_result", [True, False])
def test_clear_preserves_retired_checkpoint_in_a_corrected_directory(
    tmp_path: Path, zero_result: bool,
):
    output = tmp_path / "candidate"
    data = output / "data"
    path = data / "corpus.jsonl"
    current = Paper("Current", "abstract", doi="10.1/current")
    retired = Paper("Retired", "abstract", doi="10.1/old")
    Corpus([current]).save(path)
    _seed_nanopubs(Corpus([retired]), data / "nanopublications.jsonl", zero_result=zero_result)
    before = {p: p.read_bytes() for p in data.iterdir()}
    args = argparse.Namespace(
        corpus=str(path), output_dir=str(output), config=None,
        llm_model=None, llm_url=None, max_papers=0, checkpoint_interval=10, clear_assertions=True,
    )
    with pytest.raises(RuntimeError, match="retired paper IDs"):
        run_knowledge_graph_pipeline(args, project_root=tmp_path)
    assert before == {p: p.read_bytes() for p in data.iterdir()}


def test_explicit_clear_of_current_checkpoint_still_works_without_eligible_papers(tmp_path: Path):
    output = tmp_path / "candidate"
    data = output / "data"
    path = data / "corpus.jsonl"
    Corpus([Paper("No abstract", doi="10.1/current")]).save(path)
    _seed_nanopubs(Corpus.load(path), data / "nanopublications.jsonl")
    ledger = data / "extraction_state.json"
    args = argparse.Namespace(
        corpus=str(path), output_dir=str(output), config=None,
        llm_model=None, llm_url=None, max_papers=0, checkpoint_interval=10, clear_assertions=True,
    )
    run_knowledge_graph_pipeline(args, project_root=tmp_path)
    state = json.loads(ledger.read_text())
    assert state["run_id"] != "previous"
    assert state["status"] == "complete"
    assert state["processed_paper_ids"] == state["zero_assertion_paper_ids"] == []
    assert state["extraction_input_sha256"] == {}


@pytest.mark.parametrize("clear", [True, False])
@pytest.mark.parametrize("zero_result", [True, False])
def test_same_id_change_blocks_clear_and_score_without_mutating_files(
    tmp_path: Path, clear: bool, zero_result: bool,
):
    output = tmp_path / "candidate"
    data = output / "data"
    path = data / "corpus.jsonl"
    previous = Paper("Same title", "Same abstract", arxiv_id="1906.10184", citation_count=0)
    Corpus([replace(previous, citation_count=238)]).save(path)
    _seed_nanopubs(Corpus([previous]), data / "nanopublications.jsonl", zero_result=zero_result)
    (output / "llm_checkpoint.jsonl").write_text("must survive")
    (data / "hypothesis_scores.json").write_text("must survive")
    before = {p: p.read_bytes() for p in output.rglob("*") if p.is_file()}
    args = argparse.Namespace(
        corpus=str(path), output_dir=str(output), config=None, llm_model=None, llm_url=None,
        max_papers=0, checkpoint_interval=10, clear_assertions=clear,
    )
    with pytest.raises(RuntimeError, match="citation count|incompatible extraction inputs"):
        run_knowledge_graph_pipeline(args, project_root=tmp_path)
    assert {p: p.read_bytes() for p in output.rglob("*") if p.is_file()} == before


def test_score_only_rejects_partial_assertion_loss_for_one_paper(tmp_path: Path):
    output = tmp_path / "candidate"
    data = output / "data"
    path = data / "corpus.jsonl"
    corpus = Corpus([Paper("Same work", "abstract", doi="10.1/same")])
    corpus.save(path)
    _seed_nanopubs(corpus, data / "nanopublications.jsonl")
    state = data / "extraction_state.json"
    state.write_text(json.dumps({**json.loads(state.read_text()), "assertions": 2}))
    before = {p: p.read_bytes() for p in data.iterdir()}
    args = argparse.Namespace(
        corpus=str(path), output_dir=str(output), config=None, llm_model=None, llm_url=None,
        max_papers=0, checkpoint_interval=10, clear_assertions=False,
    )
    with pytest.raises(RuntimeError, match="assertion count"):
        run_knowledge_graph_pipeline(args, project_root=tmp_path)
    assert {p: p.read_bytes() for p in data.iterdir()} == before


def test_duplicate_assessments_agree_on_resume_and_score_only(
    httpserver: HTTPServer, tmp_path: Path,
) -> None:
    """Persist the last accepted claim and its provenance for each direction."""
    configure_hypotheses()
    output = tmp_path / "candidate"
    data = output / "data"
    path = data / "nanopublications.jsonl"
    papers = [make_paper(doi="10.1/a"), make_paper(doi="10.1/b")]
    Corpus(papers).save(data / "corpus.jsonl")
    config = LLMConfig(
        base_url=httpserver_base_url(httpserver), nanopub_path=str(path),
        checkpoint_interval=1, max_papers=1,
    )
    fixture = valid_llm_response()
    first = fixture[0]
    opposite = {**first, "direction": "contradicts"}
    revised = {
        **first, "confidence": 0.65, "reasoning": "Revised assessment",
        "evidence_quote": "a universal account of self-organization",
    }
    filtered = {**first, "confidence": 0.1}
    for response in ([first, first], [first, opposite, revised, filtered, fixture[2]]):
        httpserver.expect_ordered_request("/api/generate", method="POST").respond_with_json({
            "response": json.dumps(response), "done": True,
        })

    initial = extract_assertions_llm(papers, config, run_id="duplicate-assessments")
    assert len(initial) == 1
    assert initial == [record.assertion for record in deserialize_nanopubs(path)]
    state = json.loads((data / "extraction_state.json").read_text())
    assert state["status"] == "incomplete" and state["assertions"] == 1
    assert state["processed_paper_ids"] == [papers[0].canonical_id]
    assert len(httpserver.log) == 1

    resumed = extract_assertions_llm(papers, config)
    records = deserialize_nanopubs(path)
    assert resumed == [record.assertion for record in records]
    assert resumed[:1] == initial
    assert len({record.nanopub_id for record in records}) == len(records) == 4
    assert [(a.paper_id, a.hypothesis_id, a.assertion_type) for a in resumed] == [
        (papers[0].canonical_id, first["hypothesis_id"], "supports"),
        (papers[1].canonical_id, first["hypothesis_id"], "supports"),
        (papers[1].canonical_id, first["hypothesis_id"], "contradicts"),
        (papers[1].canonical_id, fixture[2]["hypothesis_id"], "contradicts"),
    ]
    assert resumed[1].claim == revised["reasoning"]
    assert resumed[1].confidence == revised["confidence"]
    assert records[1].provenance is not None
    assert records[1].provenance["source_passage"] == revised["evidence_quote"]
    for name in ("extraction_state.json", "extraction_coverage.json"):
        receipt = json.loads((data / name).read_text())
        assert receipt["status"] == "complete" and receipt["assertions"] == len(records)
        assert receipt["run_id"] == "duplicate-assessments"
    assert len(httpserver.log) == 2

    saved = path.read_bytes()
    args = argparse.Namespace(
        corpus=str(data / "corpus.jsonl"), output_dir=str(output), config=None,
        llm_model=config.model, llm_url=config.base_url, max_papers=0,
        checkpoint_interval=10, clear_assertions=False,
    )
    run_knowledge_graph_pipeline(args, project_root=tmp_path)
    assert path.read_bytes() == saved and len(httpserver.log) == 2
    summary = json.loads((data / "assertion_summary.json").read_text())
    assert summary["total_assertions"] == 4
    assert summary["per_hypothesis"][first["hypothesis_id"]] == {
        "supports": 2, "contradicts": 1,
    }
    scores = json.loads((data / "hypothesis_scores.json").read_text())
    # Both fixture papers have the same citation weight.
    assert scores[first["hypothesis_id"]] == pytest.approx(0.65 / (0.85 + 0.65 + 0.85))
