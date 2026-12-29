"""Tests for knowledge_graph.llm_extraction — nanopub resume."""

from __future__ import annotations

import json
import logging
from dataclasses import replace

import pytest
from pytest_httpserver import HTTPServer

from knowledge_graph.llm_extraction import (
    LLMConfig,
    extract_assertions_llm,
)
from tests.knowledge_graph.llm_extraction_fixtures import (
    httpserver_base_url,
    make_paper,
    valid_llm_response,
)

_make_paper = make_paper
_valid_llm_response = valid_llm_response

class TestNanopubResume:
    def test_resume_preserves_run_id_and_writes_state(self, httpserver: HTTPServer, tmp_path):
        """A checkpoint resume stays in one provenance run and records closure state."""
        from knowledge_graph.nanopublication import deserialize_nanopubs

        nanopub_path = tmp_path / "nanopublications.jsonl"
        run_id = "stable-resume-run"
        httpserver.expect_request("/api/generate", method="POST").respond_with_json({
            "response": json.dumps(valid_llm_response()),
            "done": True,
        })
        config = LLMConfig(
            base_url=httpserver_base_url(httpserver),
            model="test-model",
            max_retries=1,
            nanopub_path=str(nanopub_path),
            checkpoint_interval=100,
        )

        papers = [make_paper(doi="10.1/a"), make_paper(doi="10.1/b")]
        prior = extract_assertions_llm(papers[:1], config, run_id=run_id)
        assertions = extract_assertions_llm(papers, config)

        assert len(assertions) == 6
        assert assertions[:3] == prior
        assert len(httpserver.log) == 2
        nanopubs = deserialize_nanopubs(nanopub_path)
        assert {np_obj.provenance["run_id"] for np_obj in nanopubs} == {run_id}
        state = json.loads((tmp_path / "extraction_state.json").read_text())
        assert state["status"] == "complete"
        assert state["run_id"] == run_id
        assert state["processed_papers"] == 2
        assert state["unprocessed_papers"] == 0

    def test_resume_skips_processed(self, httpserver: HTTPServer, tmp_path):
        """Resume skips papers already in the nanopubs file."""
        nanopub_path = tmp_path / "nanopublications.jsonl"
        response_body = {
            "response": json.dumps(valid_llm_response()),
            "done": True,
        }
        httpserver.expect_request(
            "/api/generate", method="POST"
        ).respond_with_json(response_body)

        config = LLMConfig(
            base_url=httpserver_base_url(httpserver),
            model="test-model",
            max_retries=1,
            nanopub_path=str(nanopub_path),
            checkpoint_interval=100,
        )

        papers = [
            make_paper(doi="10.1/a", title="Paper 1"),
            make_paper(doi="10.1/b", title="Paper 2"),
        ]
        previous = extract_assertions_llm(papers[:1], config)
        assertions = extract_assertions_llm(papers, config)
        assert len(assertions) == 6
        assert assertions[:3] == previous
        assert len(httpserver.log) == 2

    def test_fresh_run_no_nanopub_file(self, httpserver: HTTPServer, tmp_path):
        """When no nanopub file exists, processes all papers."""
        response_body = {
            "response": json.dumps(valid_llm_response()),
            "done": True,
        }
        httpserver.expect_request(
            "/api/generate", method="POST"
        ).respond_with_json(response_body)

        nanopub_path = tmp_path / "nanopublications.jsonl"
        config = LLMConfig(
            base_url=httpserver_base_url(httpserver),
            model="test-model",
            max_retries=1,
            nanopub_path=str(nanopub_path),
            checkpoint_interval=100,
        )

        papers = [make_paper(doi=f"10.1/{i}") for i in range(2)]
        assertions = extract_assertions_llm(papers, config)
        # 2 papers × 3 non-irrelevant assertions = 6
        assert len(assertions) == 6
        # Nanopub file should have been created
        assert nanopub_path.exists()

    def test_nanopub_file_updated_after_extraction(self, httpserver: HTTPServer, tmp_path):
        """After extraction, nanopub file on disk contains all results."""
        from knowledge_graph.nanopublication import deserialize_nanopubs

        response_body = {
            "response": json.dumps(valid_llm_response()),
            "done": True,
        }
        httpserver.expect_request(
            "/api/generate", method="POST"
        ).respond_with_json(response_body)

        nanopub_path = tmp_path / "nanopublications.jsonl"
        config = LLMConfig(
            base_url=httpserver_base_url(httpserver),
            model="test-model",
            max_retries=1,
            nanopub_path=str(nanopub_path),
            checkpoint_interval=100,
        )

        papers = [make_paper(doi="10.1/x")]
        extract_assertions_llm(papers, config)

        nanopubs = deserialize_nanopubs(nanopub_path)
        assert len(nanopubs) == 3  # 3 non-irrelevant
        assert all(
            np_obj.assertion.paper_id == "doi:10.1/x"
            for np_obj in nanopubs
        )

    def test_logs_nanopub_path_on_fresh_run(self, httpserver: HTTPServer, tmp_path, caplog):
        """Fresh run logs the nanopub output path."""
        response_body = {
            "response": json.dumps(valid_llm_response()),
            "done": True,
        }
        httpserver.expect_request(
            "/api/generate", method="POST"
        ).respond_with_json(response_body)

        nanopub_path = tmp_path / "nanopublications.jsonl"
        config = LLMConfig(
            base_url=httpserver_base_url(httpserver),
            model="test-model",
            max_retries=1,
            nanopub_path=str(nanopub_path),
            checkpoint_interval=100,
        )

        papers = [make_paper(doi="10.1/log")]
        with caplog.at_level(logging.INFO, logger="knowledge_graph.llm_extraction"):
            extract_assertions_llm(papers, config)

        # Should log persistence file path and completion path
        assert any("Nanopub persistence file" in m for m in caplog.messages)
        assert any("Nanopublications saved" in m for m in caplog.messages)
        assert any(str(nanopub_path) in m for m in caplog.messages)

    def test_logs_resume_info(self, httpserver: HTTPServer, tmp_path, caplog):
        """Resume run logs how many papers were already processed."""
        nanopub_path = tmp_path / "nanopublications.jsonl"
        response_body = {
            "response": json.dumps(valid_llm_response()),
            "done": True,
        }
        httpserver.expect_request(
            "/api/generate", method="POST"
        ).respond_with_json(response_body)

        config = LLMConfig(
            base_url=httpserver_base_url(httpserver),
            model="test-model",
            max_retries=1,
            nanopub_path=str(nanopub_path),
            checkpoint_interval=100,
        )

        papers = [
            make_paper(doi="10.1/a", title="Paper A"),
            make_paper(doi="10.1/b", title="Paper B"),
        ]
        extract_assertions_llm(papers[:1], config)
        with caplog.at_level(logging.INFO, logger="knowledge_graph.llm_extraction"):
            extract_assertions_llm(papers, config)

        assert any("Resuming" in m for m in caplog.messages)
        assert any("1 papers already processed" in m for m in caplog.messages)


def test_resume_rejects_retired_identity_before_appending_or_scoring(tmp_path):
    from knowledge_graph.nanopublication import Assertion, create_nanopub, serialize_nanopubs

    path = tmp_path / "nanopublications.jsonl"
    assertion = Assertion(
        assertion_id="prior",
        paper_id="doi:10.48550/arxiv.2410.06633",
        claim="Previous extraction",
        assertion_type="supports",
        hypothesis_id="FEP_UNIVERSALITY",
        confidence=0.8,
        citation_count=3,
    )
    serialize_nanopubs([create_nanopub(assertion, attribution="test")], path)
    original = path.read_bytes()
    config = LLMConfig(nanopub_path=str(path), max_papers=0)
    paper = make_paper(doi=None, arxiv_id="2410.06633")
    with pytest.raises(RuntimeError, match="checkpoint paper IDs.*--clear-assertions"):
        extract_assertions_llm([paper], config)
    assert path.read_bytes() == original
    assert not (tmp_path / "extraction_state.json").exists()
    assert not (tmp_path / "extraction_coverage.json").exists()


def test_resume_rejects_retired_zero_assertion_without_writes(tmp_path):
    from config import PIPELINE_VERSION
    from knowledge_graph.llm_prompts import prompt_version

    path = tmp_path / "nanopublications.jsonl"
    path.write_bytes(b"")
    config = LLMConfig(nanopub_path=str(path), max_papers=0)
    ledger = tmp_path / "extraction_state.json"
    state = {
        "completion_ledger_version": 2, "run_id": "earlier-run", "model_id": config.model,
        "pipeline_version": PIPELINE_VERSION, "prompt_version": prompt_version(),
        "processed_paper_ids": ["doi:10.1/OLD"], "zero_assertion_paper_ids": ["doi:10.1/OLD"],
    }
    paper = make_paper(doi="10.1/old")
    for change, error in (
        ({}, "checkpoint paper IDs"),
        ({"completion_ledger_version": None}, "Unsupported"),
        ({"completion_ledger_version": 1}, "Unsupported"),
        ({"processed_paper_ids": ["a", "a"]}, "Invalid completion ledger field"),
    ):
        ledger.write_text(json.dumps({**state, **change}))
        before = ledger.read_bytes()
        with pytest.raises(RuntimeError, match=error):
            extract_assertions_llm([paper], config)
        assert ledger.read_bytes() == before
        assert path.read_bytes() == b""
        assert not (tmp_path / "extraction_coverage.json").exists()


def test_direct_extraction_rejects_duplicate_normalized_ids(tmp_path):
    path = tmp_path / "nanopublications.jsonl"
    config = LLMConfig(nanopub_path=str(path), max_papers=0)
    with pytest.raises(ValueError, match="Duplicate eligible paper IDs"):
        extract_assertions_llm([make_paper(doi="10.1/X"), make_paper(doi="10.1/x")], config)
    assert not path.exists()


@pytest.mark.parametrize("positive", [True, False])
def test_same_id_changed_inputs_are_rejected_before_writes_or_requests(
    httpserver: HTTPServer, tmp_path, positive: bool,
):
    from knowledge_graph.hypothesis import configure_hypotheses

    path = tmp_path / "nanopublications.jsonl"
    config = LLMConfig(
        base_url=httpserver_base_url(httpserver), model="test-model",
        nanopub_path=str(path), max_retries=1,
    )
    paper = make_paper(
        doi=None, arxiv_id="1906.10184", citation_count=0, abstract_source_id="openalex:W1",
    )
    httpserver.expect_ordered_request("/api/generate", method="POST").respond_with_json({
        "response": json.dumps(valid_llm_response() if positive else []), "done": True,
    })
    first = extract_assertions_llm([paper], config)
    assert bool(first) == positive
    state = json.loads((tmp_path / "extraction_state.json").read_text())
    digest = state["extraction_input_sha256"][paper.canonical_id]
    assert len(digest) == 64 and state["completion_ledger_version"] == 2
    assert state["zero_assertion_paper_ids"] == ([] if positive else [paper.canonical_id])
    for line in path.read_text().splitlines():
        provenance = json.loads(line)["provenance"]
        assert provenance["extraction_input_sha256"] == digest
        assert provenance["abstract_source_id"] == "openalex:W1"
    # Scheduling changes do not change scientific inputs.
    score_only = replace(config, max_papers=0, checkpoint_interval=7)
    assert extract_assertions_llm([paper], score_only) == first
    original = {f: f.read_bytes() for f in tmp_path.iterdir()}
    for changed in (
        replace(paper, citation_count=238), replace(paper, title="New title"),
        replace(paper, abstract=paper.abstract + " Additional evidence."),
        replace(paper, abstract_source_id="openalex:W2"),
        replace(paper, abstract_source_id=None), replace(paper, year=2024),
        replace(paper, references=["doi:10.1/other"]),
    ):
        assert changed.canonical_id == paper.canonical_id
        with pytest.raises(RuntimeError, match="incompatible extraction inputs|citation count"):
            extract_assertions_llm([changed], score_only)
    for changed_config in (
        replace(config, temperature=0.9), replace(config, max_tokens=1024),
        replace(config, min_confidence=0.9), replace(config, max_retries=5),
    ):
        with pytest.raises(RuntimeError, match="incompatible extraction inputs"):
            extract_assertions_llm([paper], changed_config)
    definitions = tmp_path / "hypotheses.yaml"
    definitions.write_text("hypothesis_definitions:\n  H1:\n    name: Revised\n")
    try:
        configure_hypotheses(definitions)
        with pytest.raises(RuntimeError, match="incompatible extraction inputs"):
            extract_assertions_llm([paper], config)
    finally:
        configure_hypotheses()
    assert {f: f.read_bytes() for f in tmp_path.iterdir() if f != definitions} == original
    assert len(httpserver.log) == 1


def test_resume_refuses_unbound_assertions_even_with_matching_citations(tmp_path):
    from knowledge_graph.nanopublication import Assertion, create_nanopub, serialize_nanopubs

    paper = make_paper()
    path = tmp_path / "nanopublications.jsonl"
    assertion = Assertion(
        "existing", paper.canonical_id, "Previous result", "supports", "FEP_UNIVERSALITY",
        citation_count=paper.citation_count,
    )
    serialize_nanopubs([create_nanopub(assertion)], path)
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match="incompatible extraction inputs"):
        extract_assertions_llm([paper], LLMConfig(nanopub_path=str(path), max_papers=0))
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == original


def test_bound_assertion_requires_explicit_zero_citations(tmp_path):
    from knowledge_graph.nanopublication import Assertion, create_nanopub, nanopub_to_dict

    paper = make_paper(citation_count=0)
    config = LLMConfig(nanopub_path=str(tmp_path / "nanopublications.jsonl"), max_papers=0)
    path = tmp_path / "nanopublications.jsonl"
    assertion = Assertion("old", paper.canonical_id, "claim", "supports", "FEP_UNIVERSALITY")
    raw = nanopub_to_dict(create_nanopub(assertion, provenance={"extraction_input_sha256": "0" * 64}))
    for value in (None, -1, False, 0.0):
        if value is None:
            del raw["assertion"]["citation_count"]
        else:
            raw["assertion"]["citation_count"] = value
        path.write_text(json.dumps(raw) + "\n")
        before = path.read_bytes()
        with pytest.raises(ValueError, match="explicit nonnegative citation_count"):
            extract_assertions_llm([paper], config)
        assert path.read_bytes() == before
    path.unlink()
    with pytest.raises(ValueError, match="Invalid citation_count"):
        extract_assertions_llm([replace(paper, citation_count=-1)], config)
    assert not list(tmp_path.iterdir())


def test_assertions_ahead_of_ledger_need_their_own_valid_input_hash(
    httpserver: HTTPServer, tmp_path,
):
    paper = make_paper()
    path = tmp_path / "nanopublications.jsonl"
    state_path = tmp_path / "extraction_state.json"
    config = LLMConfig(
        base_url=httpserver_base_url(httpserver), nanopub_path=str(path), max_retries=1,
    )
    httpserver.expect_ordered_request("/api/generate", method="POST").respond_with_json({
        "response": json.dumps(valid_llm_response()), "done": True,
    })
    first = extract_assertions_llm([paper], config)
    state = json.loads(state_path.read_text())
    # Simulate interruption between the atomic JSONL write and the state write.
    state.update(
        status="running", processed_paper_ids=[], processed_papers=0, assertions=0,
        extraction_input_sha256={},
    )
    state_path.write_text(json.dumps(state))
    saved = path.read_bytes()
    rows = [json.loads(line) for line in saved.splitlines()]
    for field, bad in (("extraction_input_sha256", "0" * 64), ("run_id", "unrelated")):
        changed = json.loads(saved.splitlines()[0])
        changed["provenance"][field] = bad
        path.write_text("".join(json.dumps(row) + "\n" for row in [changed, *rows[1:]]))
        before = {f: f.read_bytes() for f in tmp_path.iterdir()}
        with pytest.raises(RuntimeError, match="incompatible"):
            extract_assertions_llm([paper], config)
        assert {f: f.read_bytes() for f in tmp_path.iterdir()} == before
    path.write_bytes(saved)
    assert extract_assertions_llm([paper], config) == first
    assert json.loads(state_path.read_text())["processed_paper_ids"] == [paper.canonical_id]
    assert len(httpserver.log) == 1


def test_zero_result_receipts_cannot_lose_or_forge_input_bindings(tmp_path):
    from config import PIPELINE_VERSION
    from knowledge_graph.llm_prompts import prompt_version

    path = tmp_path / "nanopublications.jsonl"
    path.write_bytes(b"")
    config = LLMConfig(nanopub_path=str(path), max_papers=0)
    paper = make_paper()
    ledger = tmp_path / "extraction_state.json"
    state = {
        "completion_ledger_version": 2, "run_id": "zero-result", "model_id": config.model,
        "pipeline_version": PIPELINE_VERSION, "prompt_version": prompt_version(),
        "processed_paper_ids": [paper.canonical_id], "zero_assertion_paper_ids": [paper.canonical_id],
        "assertions": 0,
    }
    for hashes in (None, {}, {paper.canonical_id: "0" * 64}, {"other": "0" * 64}):
        ledger.write_text(json.dumps({**state, "extraction_input_sha256": hashes}))
        before = ledger.read_bytes()
        with pytest.raises(RuntimeError, match="incompatible extraction inputs in completion ledger"):
            extract_assertions_llm([paper], config)
        assert ledger.read_bytes() == before and path.read_bytes() == b""
        assert not (tmp_path / "extraction_coverage.json").exists()


def test_count_only_or_orphaned_receipts_cannot_certify_empty_outcomes(tmp_path):
    path = tmp_path / "nanopublications.jsonl"
    path.write_bytes(b"")
    config = LLMConfig(nanopub_path=str(path), max_papers=0)
    coverage = tmp_path / "extraction_coverage.json"
    ledger = tmp_path / "extraction_state.json"
    original = b'{"status": "complete", "processed_papers": 1, "assertions": 0}'
    coverage.write_bytes(original)
    with pytest.raises(RuntimeError, match="no completion ledger"):
        extract_assertions_llm([make_paper()], config)
    assert not ledger.exists()
    for raw, error in (
        (original, "Unsupported"), (b"[]", "must be an object"), (b"{", "Cannot read"),
    ):
        ledger.write_bytes(raw)
        with pytest.raises(RuntimeError, match=error):
            extract_assertions_llm([make_paper()], config)
        assert ledger.read_bytes() == raw and coverage.read_bytes() == original
        assert path.read_bytes() == b""
