"""Tests for the Corpus class.

Tests add, merge, dedup, save/load round-trip with tmp_path, filter_by_year,
and contains/get operations. Uses real Paper objects with Active Inference
content.
"""

import json
from dataclasses import replace
from datetime import date
from itertools import permutations
from pathlib import Path

import pytest

from literature.corpus import Corpus, read_snapshot
from literature.models import Author, Paper
from literature.openalex_client import _parse_openalex_work


# ---------------------------------------------------------------------------
# Fixtures: reusable Paper objects
# ---------------------------------------------------------------------------


def make_friston_2010() -> Paper:
    """Create the Friston 2010 FEP paper."""
    return Paper(
        title="The free-energy principle: a unified brain theory?",
        abstract="A free-energy principle for the brain is proposed.",
        authors=[
            Author(name="Karl Friston", affiliation="UCL"),
        ],
        year=2010,
        doi="10.1038/nrn2787",
        venue="Nature Reviews Neuroscience",
        citation_count=3500,
        publication_date=date(2010, 2, 13),
    )


def make_friston_2017() -> Paper:
    """Create the Friston 2017 Active Inference process theory paper."""
    return Paper(
        title="Active Inference: A Process Theory",
        abstract="This paper introduces active inference.",
        authors=[
            Author(name="Karl Friston"),
            Author(name="Thomas Parr"),
        ],
        year=2017,
        doi="10.1162/NECO_a_00912",
        arxiv_id="1709.02341",
        venue="Neural Computation",
        citation_count=450,
    )


def make_parr_2022() -> Paper:
    """Create a Parr 2022 Active Inference textbook-related paper."""
    return Paper(
        title="Active Inference: The Free Energy Principle in Mind, Brain, and Behavior",
        abstract="A comprehensive introduction to active inference.",
        authors=[
            Author(name="Thomas Parr"),
            Author(name="Giovanni Pezzulo"),
            Author(name="Karl Friston"),
        ],
        year=2022,
        doi="10.7551/mitpress/12441.001.0001",
    )


def make_paper_no_doi() -> Paper:
    """Create a paper with only arXiv ID."""
    return Paper(
        title="Bayesian Mechanics for Active Inference",
        abstract="We describe a Bayesian mechanics.",
        authors=[Author(name="Dalton Sakthivadivel")],
        year=2023,
        arxiv_id="2301.12345",
    )


def make_paper_title_only() -> Paper:
    """Create a paper with minimal metadata (title only)."""
    return Paper(title="Unpublished Active Inference Draft")


# ---------------------------------------------------------------------------
# Corpus construction and add
# ---------------------------------------------------------------------------


class TestCorpusAdd:
    """Tests for Corpus add and basic operations."""

    def test_empty_corpus(self):
        """Empty corpus has length 0."""
        c = Corpus()
        assert len(c) == 0
        assert c.papers == []

    def test_init_with_papers(self):
        """Corpus initialized with papers has correct length."""
        papers = [make_friston_2010(), make_friston_2017()]
        c = Corpus(papers)
        assert len(c) == 2

    def test_add_single(self):
        """Adding a single paper increases length."""
        c = Corpus()
        c.add(make_friston_2010())
        assert len(c) == 1
        assert c.papers[0].title == "The free-energy principle: a unified brain theory?"

    def test_add_multiple(self):
        """Adding distinct papers gives correct count."""
        c = Corpus()
        c.add(make_friston_2010())
        c.add(make_friston_2017())
        c.add(make_parr_2022())
        assert len(c) == 3

    def test_dedup_same_canonical_id(self):
        """Adding a paper with same canonical_id deduplicates."""
        c = Corpus()
        p1 = Paper(title="Test", doi="10.1234/test", abstract="Short")
        p2 = Paper(title="Test Paper Full", doi="10.1234/test", abstract="Full abstract", year=2020)
        c.add(p1)
        c.add(p2)
        assert len(c) == 1

    def test_dedup_keeps_more_complete(self):
        """Dedup keeps the paper with more metadata."""
        c = Corpus()
        sparse = Paper(title="Test", doi="10.1234/test")
        rich = Paper(
            title="Test Full",
            doi="10.1234/test",
            abstract="Full abstract text",
            year=2020,
            venue="Nature",
            citation_count=50,
        )
        c.add(sparse)
        c.add(rich)
        assert len(c) == 1
        # Rich version should be kept (more metadata)
        assert c.papers[0].abstract == "Full abstract text"
        assert c.papers[0].venue == "Nature"

    def test_dedup_breaks_equal_completeness_ties_deterministically(self):
        """The same source wins regardless of retrieval order."""
        first = Paper(title="Test", doi="10.1234/test", year=2020)
        second = Paper(title="Test Other", doi="10.1234/test", year=2021)
        for order in permutations((first, second)):
            assert Corpus(list(order)).papers == [first]

    def test_contains(self):
        """__contains__ checks canonical_id membership."""
        c = Corpus()
        p = make_friston_2010()
        c.add(p)
        assert p.canonical_id in c
        assert "doi:10.9999/nonexistent" not in c

    def test_get_existing(self):
        """get() returns paper by canonical_id."""
        c = Corpus()
        p = make_friston_2010()
        c.add(p)
        retrieved = c.get(p.canonical_id)
        assert retrieved is not None
        assert retrieved.title == p.title

    def test_get_nonexistent(self):
        """get() returns None for missing canonical_id."""
        c = Corpus()
        assert c.get("doi:10.9999/nonexistent") is None


# ---------------------------------------------------------------------------
# Corpus merge
# ---------------------------------------------------------------------------


class TestCorpusMerge:
    """Tests for merging two corpora."""

    def test_merge_disjoint(self):
        """Merging disjoint corpora combines all papers."""
        c1 = Corpus([make_friston_2010()])
        c2 = Corpus([make_friston_2017(), make_parr_2022()])
        c1.merge(c2)
        assert len(c1) == 3

    def test_merge_overlapping(self):
        """Merging overlapping corpora deduplicates."""
        c1 = Corpus([make_friston_2010(), make_friston_2017()])
        c2 = Corpus([make_friston_2017(), make_parr_2022()])
        c1.merge(c2)
        assert len(c1) == 3  # Friston 2017 appears once

    def test_merge_keeps_better_metadata(self):
        """Merge keeps the more complete version of duplicate papers."""
        sparse = Paper(title="Test", doi="10.1234/test")
        rich = Paper(
            title="Test Full",
            doi="10.1234/test",
            abstract="Detailed abstract",
            year=2020,
            venue="Science",
        )
        c1 = Corpus([sparse])
        c2 = Corpus([rich])
        c1.merge(c2)
        assert len(c1) == 1
        assert c1.papers[0].abstract == "Detailed abstract"

    def test_merge_empty_into_populated(self):
        """Merging empty corpus into populated one has no effect."""
        c1 = Corpus([make_friston_2010()])
        c2 = Corpus()
        c1.merge(c2)
        assert len(c1) == 1

    def test_merge_populated_into_empty(self):
        """Merging populated corpus into empty one adds all papers."""
        c1 = Corpus()
        c2 = Corpus([make_friston_2010(), make_friston_2017()])
        c1.merge(c2)
        assert len(c1) == 2


# ---------------------------------------------------------------------------
# Corpus filter_by_year
# ---------------------------------------------------------------------------


class TestCorpusFilterByYear:
    """Tests for year-based filtering."""

    def test_filter_start_only(self):
        """Filter with start year only keeps papers >= start."""
        c = Corpus([make_friston_2010(), make_friston_2017(), make_parr_2022()])
        filtered = c.filter_by_year(start=2015)
        assert len(filtered) == 2
        years = {p.year for p in filtered.papers}
        assert years == {2017, 2022}

    def test_filter_end_only(self):
        """Filter with end year only keeps papers <= end."""
        c = Corpus([make_friston_2010(), make_friston_2017(), make_parr_2022()])
        filtered = c.filter_by_year(end=2017)
        assert len(filtered) == 2
        years = {p.year for p in filtered.papers}
        assert years == {2010, 2017}

    def test_filter_start_and_end(self):
        """Filter with both start and end keeps papers in range."""
        c = Corpus([make_friston_2010(), make_friston_2017(), make_parr_2022()])
        filtered = c.filter_by_year(start=2015, end=2020)
        assert len(filtered) == 1
        assert filtered.papers[0].year == 2017

    def test_filter_excludes_none_year(self):
        """Papers with year=None are excluded from filtered results."""
        c = Corpus([make_friston_2010(), make_paper_title_only()])
        filtered = c.filter_by_year(start=2000)
        assert len(filtered) == 1
        assert filtered.papers[0].year == 2010

    def test_filter_no_bounds(self):
        """Filter with no bounds keeps all papers with years."""
        c = Corpus([make_friston_2010(), make_friston_2017(), make_paper_title_only()])
        filtered = c.filter_by_year()
        # Papers with year=None are excluded
        assert len(filtered) == 2

    def test_filter_empty_result(self):
        """Filter that matches nothing returns empty corpus."""
        c = Corpus([make_friston_2010()])
        filtered = c.filter_by_year(start=2025)
        assert len(filtered) == 0

    def test_filter_returns_new_corpus(self):
        """filter_by_year returns a new Corpus, not mutating original."""
        c = Corpus([make_friston_2010(), make_friston_2017()])
        filtered = c.filter_by_year(start=2015)
        assert len(c) == 2
        assert len(filtered) == 1


# ---------------------------------------------------------------------------
# Corpus filter_by_subfield
# ---------------------------------------------------------------------------


class TestCorpusFilterBySubfieldPrimary:
    """Tests for subfield-based filtering using classify_paper."""

    def test_filter_neuroscience(self):
        """Papers about neural/cortical topics match neuroscience subfield."""
        neuro_paper = Paper(
            title="Cortical Hierarchies and Active Inference",
            abstract="We model cortical hierarchical processing using active inference with neural circuits.",
            doi="10.1234/neuro",
            year=2020,
        )
        general_paper = Paper(
            title="The Free Energy Principle",
            abstract="A general overview of the free energy principle and active inference.",
            doi="10.1234/general",
            year=2019,
        )
        c = Corpus([neuro_paper, general_paper])
        filtered = c.filter_by_subfield("C1_neuroscience")
        assert len(filtered) == 1
        assert "Cortical" in filtered.papers[0].title

    def test_filter_robotics(self):
        """Papers about robot control match robotics subfield."""
        robot_paper = Paper(
            title="Robot Control with Active Inference",
            abstract="An embodied robot navigation system using sensorimotor active inference.",
            doi="10.1234/robot",
            year=2021,
        )
        c = Corpus([robot_paper, make_friston_2010()])
        filtered = c.filter_by_subfield("C2_robotics")
        assert len(filtered) == 1
        assert "Robot" in filtered.papers[0].title

    def test_filter_no_matches(self):
        """Filtering for a subfield with no matching papers returns empty corpus."""
        c = Corpus([make_friston_2010()])
        filtered = c.filter_by_subfield("C3_language")
        assert len(filtered) == 0

    def test_filter_returns_new_corpus(self):
        """filter_by_subfield returns new Corpus, original unchanged."""
        c = Corpus([make_friston_2010(), make_friston_2017()])
        filtered = c.filter_by_subfield("A2_philosophy")
        assert len(c) == 2
        assert isinstance(filtered, Corpus)


# ---------------------------------------------------------------------------
# Corpus save and load (JSONL)
# ---------------------------------------------------------------------------


class TestCorpusPersistence:
    """Tests for JSONL save/load round-trip."""

    def test_save_and_load_round_trip(self, tmp_path: Path):
        """Corpus survives save/load cycle."""
        original = Corpus([make_friston_2010(), make_friston_2017(), make_parr_2022()])
        filepath = tmp_path / "corpus.jsonl"

        original.save(filepath)
        loaded = Corpus.load(filepath)

        assert len(loaded) == 3

    def test_save_load_preserves_fields(self, tmp_path: Path):
        """All paper fields survive save/load."""
        p = make_friston_2010()
        original = Corpus([p])
        filepath = tmp_path / "corpus.jsonl"

        original.save(filepath)
        loaded = Corpus.load(filepath)

        lp = loaded.papers[0]
        assert lp.title == p.title
        assert lp.abstract == p.abstract
        assert lp.year == p.year
        assert lp.doi == p.doi
        assert lp.venue == p.venue
        assert lp.citation_count == p.citation_count
        assert lp.publication_date == p.publication_date
        assert len(lp.authors) == 1
        assert lp.authors[0].name == "Karl Friston"
        assert lp.authors[0].affiliation == "UCL"

    def test_save_load_preserves_canonical_id(self, tmp_path: Path):
        """Canonical IDs are preserved through save/load."""
        papers = [make_friston_2010(), make_paper_no_doi(), make_paper_title_only()]
        original = Corpus(papers)
        filepath = tmp_path / "corpus.jsonl"

        original_ids = {p.canonical_id for p in original.papers}
        original.save(filepath)
        loaded = Corpus.load(filepath)
        loaded_ids = {p.canonical_id for p in loaded.papers}

        assert original_ids == loaded_ids

    def test_save_creates_parent_dirs(self, tmp_path: Path):
        """save() creates parent directories if they don't exist."""
        filepath = tmp_path / "nested" / "dir" / "corpus.jsonl"
        c = Corpus([make_friston_2010()])
        c.save(filepath)
        assert filepath.exists()

    def test_load_empty_file(self, tmp_path: Path):
        """Loading an empty file returns empty corpus."""
        filepath = tmp_path / "empty.jsonl"
        filepath.write_text("")
        loaded = Corpus.load(filepath)
        assert len(loaded) == 0

    def test_load_nonexistent_raises(self, tmp_path: Path):
        """Loading from nonexistent path raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            Corpus.load(tmp_path / "nonexistent.jsonl")

    def test_jsonl_format(self, tmp_path: Path):
        """Saved file is valid JSONL (one JSON object per line)."""
        c = Corpus([make_friston_2010(), make_friston_2017()])
        filepath = tmp_path / "corpus.jsonl"
        c.save(filepath)

        lines = filepath.read_text().strip().split("\n")
        assert len(lines) == 2
        for line in lines:
            obj = json.loads(line)
            assert "title" in obj
            assert "doi" in obj

    def test_save_empty_corpus(self, tmp_path: Path):
        """Saving empty corpus creates empty file."""
        filepath = tmp_path / "empty.jsonl"
        c = Corpus()
        c.save(filepath)
        assert filepath.exists()
        assert filepath.read_text().strip() == ""

    def test_dedup_preserved_after_load(self, tmp_path: Path):
        """Papers with same canonical_id are deduped on load."""
        c = Corpus([make_friston_2010()])
        filepath = tmp_path / "corpus.jsonl"
        c.save(filepath)

        # Manually append a duplicate line
        with open(filepath, "a") as f:
            f.write(json.dumps(make_friston_2010().to_dict()) + "\n")

        loaded = Corpus.load(filepath)
        # Corpus constructor deduplicates on canonical_id
        assert len(loaded) == 1


# ---------------------------------------------------------------------------
# Corpus filter_by_subfield
# ---------------------------------------------------------------------------


class TestCorpusFilterBySubfield:
    """Tests for subfield-based filtering."""

    def test_filter_neuroscience(self):
        """Papers with neuroscience keywords classified correctly."""
        neuro = Paper(
            title="Neural correlates of active inference",
            abstract="Cortical neural dynamics fMRI study",
            doi="10.1234/neuro1",
            year=2021,
        )
        robot = Paper(
            title="Robot navigation via active inference",
            abstract="Embodied robot motor control",
            doi="10.1234/robot1",
            year=2021,
        )
        c = Corpus([neuro, robot])
        filtered = c.filter_by_subfield("C1_neuroscience")
        assert len(filtered) == 1
        assert filtered.papers[0].doi == "10.1234/neuro1"

    def test_filter_returns_empty_for_no_match(self):
        """Filtering for subfield with no matches returns empty corpus."""
        general = Paper(
            title="Active inference overview",
            abstract="The free energy principle",
            doi="10.1234/gen1",
            year=2020,
        )
        c = Corpus([general])
        filtered = c.filter_by_subfield("C3_language")
        assert len(filtered) == 0

    def test_filter_by_subfield_does_not_mutate_original(self):
        """Subfield filter returns new corpus, original unchanged."""
        papers = [
            Paper(title="Robot motor control", abstract="Robot embodied navigation", doi="10.1234/r1", year=2021),
            Paper(title="Active inference basics", abstract="Free energy principle variational", doi="10.1234/g1", year=2020),
        ]
        c = Corpus(papers)
        filtered = c.filter_by_subfield("C2_robotics")
        assert len(c) == 2
        assert len(filtered) == 1


# ---------------------------------------------------------------------------
# Corpus remove
# ---------------------------------------------------------------------------


class TestCorpusRemove:
    """Tests for Corpus.remove() method."""

    def test_remove_existing(self):
        """Removing an existing paper returns True and decreases length."""
        c = Corpus([make_friston_2010(), make_friston_2017()])
        cid = make_friston_2010().canonical_id
        assert c.remove(cid) is True
        assert len(c) == 1
        assert cid not in c

    def test_remove_nonexistent(self):
        """Removing a nonexistent paper returns False and length unchanged."""
        c = Corpus([make_friston_2010()])
        assert c.remove("doi:10.9999/nonexistent") is False
        assert len(c) == 1

    def test_remove_from_empty_corpus(self):
        """Removing from empty corpus returns False."""
        c = Corpus()
        assert c.remove("doi:10.1234/test") is False

    def test_remove_all(self):
        """Removing all papers leaves empty corpus."""
        p1 = make_friston_2010()
        p2 = make_friston_2017()
        c = Corpus([p1, p2])
        c.remove(p1.canonical_id)
        c.remove(p2.canonical_id)
        assert len(c) == 0
        assert c.papers == []

    def test_remove_then_add_back(self):
        """Can add a paper back after removing it."""
        p = make_friston_2010()
        c = Corpus([p])
        c.remove(p.canonical_id)
        assert len(c) == 0
        c.add(p)
        assert len(c) == 1


def test_doi_case_merges_preserve_source_ids_and_richest_record(tmp_path: Path):
    doi = "10.1109/TUFFC.2024.3466290"
    preprint = Paper(title="Draft", doi=doi, arxiv_id="2410.13310", citation_count=3)
    published = Paper(
        title="Final",
        doi="https://doi.org/" + doi.lower(),
        openalex_id="W1",
        year=2024,
        abstract="Complete",
        citation_count=8,
    )
    for order in permutations([preprint, published]):
        corpus = Corpus(list(order))
        assert len(corpus) == 1
        assert corpus.papers[0].title == "Final"
        assert corpus.papers[0].citation_count == 8
        assert corpus.get("doi:" + doi) is corpus.get("arxiv:2410.13310")
        assert corpus.get("openalex:W1") is corpus.papers[0]
        assert published.identifier_aliases == []
        path = tmp_path / "merged.jsonl"
        corpus.save(path)
        restored = Corpus.load(path)
        assert restored.papers == corpus.papers
        restored.add(Paper(title="Draft", arxiv_id="2410.13310"))
        assert len(restored) == 1
        assert restored.remove("arxiv:2410.13310")
        assert "doi:" + doi not in restored
        assert "openalex:W1" not in restored
        restored.add(preprint)
        assert restored.drop_before_year(2025) == 0  # no date on the original draft


def test_openalex_arxiv_doi_and_journal_versions_in_any_order(tmp_path: Path):
    title = "On the Minimal Theory of Consciousness Implicit in Active Inference"
    authors = [Author("Christopher J. Whyte"), Author("Anil K. Seth")]
    preprint = Paper(title=title, authors=authors, year=2024, arxiv_id="2410.06633v2")
    indexed = _parse_openalex_work(
        {
            "display_name": title,
            "publication_year": 2024,
            "doi": "https://doi.org/10.48550/arXiv.2410.06633",
            "id": "https://openalex.org/W4403345329",
            "authorships": [
                {"author": {"display_name": name}}
                for name in ["Christopher Whyte", "Seth, Anil K."]
            ],
            "cited_by_count": 9,
        }
    )
    journal = Paper(
        title="  " + title.lower().replace(" ", "  "),
        authors=authors,
        year=2025,
        doi="10.1016/j.plrev.2025.11.002",
        openalex_id="https://openalex.org/W4415828351",
        venue="Physics of Life Reviews",
        abstract="Published",
        citation_count=5,
    )
    assert indexed.canonical_id == preprint.canonical_id == "arxiv:2410.06633"
    for order in permutations([preprint, indexed, journal]):
        corpus = Corpus(list(order))
        assert len(corpus) == 2
        assert corpus.get(journal.canonical_id) == journal
        assert corpus.get("doi:10.48550/ARXIV.2410.06633") == indexed
        assert corpus.get("openalex:https://openalex.org/W4403345329") == indexed
        assert corpus.filter_by_year(2025).papers == [journal]
        path = tmp_path / "versions.jsonl"
        corpus.save(path)
        assert Corpus.load(path).papers == corpus.papers
        assert corpus.drop_before_year(2026) == 2
        assert len(corpus) == 0
        corpus.add(indexed)
        assert corpus.papers == [indexed]


def test_shared_identifiers_can_bridge_two_groups_without_reliance_on_title():
    journal = Paper(title="Journal", doi="10.1000/work")
    draft = Paper(title="Draft", arxiv_id="2410.06633")
    bridge = _parse_openalex_work(
        {
            "display_name": "Indexed work",
            "id": "https://openalex.org/W1",
            "doi": "HTTP://DX.DOI.ORG/10.1000/WORK",
            "locations": [
                {"landing_page_url": "https://arxiv.org/abs/2410.06633v2"},
                {"pdf_url": "https://arxiv.org/pdf/2410.06633.pdf?download=1"},
                {"pdf_url": "https://other.example/arxiv.org/pdf/2410.12345.pdf"},
            ],
        }
    )
    assert bridge.arxiv_id == "2410.06633"
    for order in permutations([journal, draft, bridge]):
        corpus = Corpus(list(order[:2]))
        corpus.merge(Corpus([order[2]]))
        assert corpus.papers == [bridge]
        assert corpus.get(draft.canonical_id) == bridge
        assert corpus.get(journal.canonical_id) == bridge


def test_openalex_ambiguous_or_non_arxiv_locations_are_not_identifiers():
    work = {
        "locations": [None, {"pdf_url": "https://arxiv.org.example/pdf/2410.01234.pdf"}],
    }
    assert _parse_openalex_work(work).arxiv_id is None
    wrong = _parse_openalex_work({
        "doi": "10.48550/arxiv.2410.06633",
        "locations": [{"landing_page_url": "https://arxiv.org/abs/2410.01234"}],
    })
    assert wrong.identifiers == ("arxiv:2410.06633",)
    assert wrong.arxiv_id is None
    work["locations"] = [
        {"landing_page_url": "https://arxiv.org/abs/2410.01234"},
        {"pdf_url": "https://arxiv.org/pdf/2410.05555"},
    ]
    assert _parse_openalex_work(work).arxiv_id is None


def test_same_title_is_insufficient_or_ambiguous_evidence(tmp_path: Path):
    title = "Expected Free Energy-based Planning as Variational Inference"
    draft = Paper(
        title=title, authors=[Author("Alice Smith", orcid="one")], arxiv_id="2504.14898", year=2025
    )
    journal = replace(draft, arxiv_id=None, doi="10.1/published", venue="Journal")
    other = replace(journal, doi="10.1/other")
    pair = Corpus([draft, journal])
    assert len(pair) == 2
    path = tmp_path / "pair.jsonl"
    pair.save(path)
    restored = Corpus.load(path, require_current=True)
    restored.add(other)
    assert restored.papers == [draft, journal, other]
    assert all(not p.identifier_aliases for p in restored.papers)
    for order in permutations([draft, journal, other]):
        corpus = Corpus(list(order))
        assert len(corpus) == 3
        assert corpus.get(other.canonical_id) == other
    for separate in (
        replace(draft, arxiv_id="2606.20658"),
        replace(journal, arxiv_id="2606.20658"),
        replace(journal, authors=[]),
        replace(journal, authors=[Author("Bob Smith")]),
        replace(journal, authors=[Author("Alice Smith", orcid="two")]),
        replace(journal, year=None),
        replace(journal, year=2028),
        replace(journal, venue=None),
        replace(journal, title=title + "?"),
    ):
        assert len(Corpus([draft, separate])) == 2
    assert (
        len(Corpus([replace(draft, title="Editorial"), replace(journal, title="Editorial")])) == 2
    )
    # A book and a journal article may share authors, title and publication year.
    assert len(Corpus([journal, other])) == 2


def test_conflicting_publication_dois_do_not_merge_via_shared_provider_id():
    left = Paper(title="First", doi="10.1/left", s2_id="shared")
    right = Paper(title="Second", doi="10.1/right", s2_id="shared")
    corpus = Corpus([left, right])
    assert len(corpus) == 2
    assert corpus.get("s2:shared") is None
    assert not corpus.remove("s2:shared")
    assert corpus.remove(left.canonical_id)
    assert corpus.get("s2:shared") == right


def test_disagreeing_secondary_arxiv_ids_do_not_fuse_separate_submissions():
    first = Paper(title="First", doi="10.1/work", arxiv_id="2504.14898", year=2025)
    conflicting = Paper(title="Variant", doi="10.1/work", arxiv_id="2606.20658")
    separate = Paper(title="Unrelated", arxiv_id="2606.20658")
    for order in permutations((first, conflicting, separate)):
        corpus = Corpus(list(order))
        assert len(corpus) == 2
        assert corpus.get(first.canonical_id) == replace(first, arxiv_id=None)
        assert corpus.get("arxiv:2504.14898") is None
        assert corpus.get(separate.canonical_id) == separate


def test_year_removal_does_not_drop_an_eligible_newly_paired_paper():
    draft = Paper(
        title="A title shared by three works",
        year=2023,
        arxiv_id="2301.00001",
        authors=[Author("A. Author")],
    )
    new = replace(draft, year=2024, arxiv_id=None, doi="10.1/new", venue="Journal")
    old = replace(new, doi="10.1/old", year=2001)
    corpus = Corpus([old, draft, new])
    assert len(corpus) == 3
    assert corpus.drop_before_year(2024) == 2
    assert corpus.papers == [new]


def test_late_provider_conflict_retracts_bridge_even_after_reload(tmp_path: Path):
    preprint = Paper("Draft", arxiv_id="2301.12345", abstract="Source-specific abstract")
    first = Paper("Journal", doi="10.1/first", arxiv_id="2301.12345", year=2024)
    other = replace(first, doi="10.1/other", year=2025)
    for order in permutations((preprint, first, other)):
        path = tmp_path / "corpus.jsonl"
        corpus = Corpus(list(order[:2]))
        corpus.save(path)
        restored = Corpus.load(path, require_current=True)
        restored.add(order[2])
        assert len(restored) == 3
        assert restored.get(preprint.canonical_id) == preprint
        assert restored.get(first.canonical_id) == first
        assert restored.get(other.canonical_id) == other
        restored.save(path)
        assert len(Corpus.load(path, require_current=True)) == 3
        assert restored.remove(other.canonical_id)
        assert len(restored) == 1
        restored.save(path)
        assert len(Corpus.load(path, require_current=True)) == 1


def test_metadata_tie_prefers_verified_publication_and_retains_sources(tmp_path: Path):
    preprint = Paper(
        "A", doi="10.48550/arxiv.2410.00001", year=2024, citation_count=9,
        abstract="Preprint", openalex_id="W1",
    )
    journal = Paper(
        "B", doi="10.1/publication", arxiv_id="2410.00001", year=2025,
        citation_count=5, references=["openalex:W75"],
    )
    assert preprint.metadata_completeness == journal.metadata_completeness
    path = tmp_path / "corpus.jsonl"
    for order in permutations((preprint, journal)):
        corpus = Corpus(list(order))
        assert len(corpus) == 1
        winner = corpus.papers[0]
        assert (winner.year, winner.citation_count, winner.references) == (2025, 5, journal.references)
        assert winner.abstract == preprint.abstract
        assert winner.abstract_source_id == preprint.historical_id
        corpus.filter_by_year(2025).save(path)
        assert json.loads(path.read_text())["source_records"] == [journal.to_dict(), preprint.to_dict()]
        assert Corpus.load(path, require_current=True).papers == [winner]


def test_snapshot_keys_are_explicit_and_validate_their_sources(tmp_path: Path):
    path = tmp_path / "corpus.jsonl"
    old = Paper("Old Title", year=2012)
    path.write_text("\n" + json.dumps(old.to_dict()) + "\n")
    assert list(read_snapshot(path)) == [old.historical_id]
    assert old.historical_id != old.canonical_id
    path.write_text(path.read_text() * 2)
    with pytest.raises(ValueError, match="Duplicate snapshot"):
        read_snapshot(path)
    path.write_text(json.dumps({"title": "Test", "identity_version": 3}))
    with pytest.raises(ValueError, match="identity_version"):
        read_snapshot(path)
    path.write_text(json.dumps({"title": "Test", "identity_version": 2, "source_records": []}))
    with pytest.raises(ValueError, match="Inconsistent source"):
        Corpus.load(path)
    path.write_text(json.dumps({"title": "Test", "identifier_aliases": ["doi:10.1/guess"]}))
    with pytest.raises(ValueError, match="Unversioned merged rows"):
        Corpus.load(path)
    # A source list is not proof unless its observations actually reconcile.
    paper = Paper("Published", doi="10.1/work", identifier_aliases=["arxiv:2410.06633"])
    path.write_text(json.dumps({
        **paper.to_dict(), "identity_version": 2,
        "source_records": [
            {"title": "Published", "doi": "10.1/work"},
            {"title": "Published", "arxiv_id": "2410.06633"},
        ],
    }))
    with pytest.raises(ValueError, match="Inconsistent source"):
        read_snapshot(path)


@pytest.mark.parametrize("location", [
    "https://arxiv.org/pdf/1907.03876",
    "http://export.arxiv.org/abs/1907.03876v2?download=1",
    "https://www.arxiv.org/pdf/1907.03876v3.pdf#page=2",
])
def test_historical_openalex_url_reconciles_without_rewriting_observations(
    tmp_path: Path, location: str,
):
    draft = Paper("Preprint", "Only abstract", arxiv_id="1907.03876", year=2019)
    publication = Paper(
        "Journal", doi="10.1/paper", openalex_id="W1", pdf_url=location,
        year=2020, citation_count=6, references=["openalex:W2"],
    )
    old = tmp_path / "old.jsonl"
    corrected = tmp_path / "new.jsonl"
    for observations in permutations((draft, publication)):
        original = "".join(json.dumps(p.to_dict()) + "\n" for p in observations)
        old.write_text(original)
        assert list(read_snapshot(old).values()) == list(observations)
        assert read_snapshot(old)[publication.historical_id].arxiv_id is None
        corpus = Corpus.load(old)
        assert len(corpus) == 1
        selected = corpus.get(draft.canonical_id)
        assert selected == replace(
            publication, abstract=draft.abstract, abstract_source_id=draft.historical_id,
        )
        assert corpus.get(publication.canonical_id) is selected
        corpus.save(corrected)
        assert old.read_text() == original
        row = json.loads(corrected.read_text())
        assert row["source_records"] == [publication.to_dict(), draft.to_dict()]
        restored = Corpus.load(corrected, require_current=True)
        restored.add(replace(publication, doi="10.1/other", openalex_id="W2"))
        assert len(restored) == 3
        assert restored.get(draft.canonical_id) == draft
        assert restored.get(publication.canonical_id) == publication
        assert not restored.get("doi:10.1/other").abstract


def test_openalex_pdf_cannot_overrule_explicit_ids_or_a_location_conflict(tmp_path: Path):
    draft = Paper("Draft", arxiv_id="2410.01234")
    url = "https://arxiv.org/pdf/2410.01234.pdf"
    ambiguous = _parse_openalex_work({
        "id": "W1", "doi": "10.1/journal",
        "best_oa_location": {"pdf_url": url},
        "locations": [{"landing_page_url": "https://arxiv.org/abs/2410.05555"}],
    })
    assert ambiguous.pdf_url == url and ambiguous.arxiv_location_conflict
    assert Paper.from_dict(ambiguous.to_dict()) == ambiguous
    for other in (
        ambiguous,
        Paper("Direct", arxiv_id="2410.05555", openalex_id="W2", pdf_url=url),
        Paper("DOI", doi="10.48550/arxiv.2410.05555", openalex_id="W3", pdf_url=url),
        Paper("Unrelated", doi="10.1/else", pdf_url=url),
        Paper("Lookalike", openalex_id="W4", pdf_url=url.replace(".org", ".org.example")),
    ):
        assert draft.canonical_id not in other.identifiers
        path = tmp_path / "corpus.jsonl"
        Corpus([draft, other]).save(path)
        assert len(Corpus.load(path, require_current=True)) == 2
    with pytest.raises(ValueError, match="boolean"):
        Paper.from_dict({"title": "Bad", "arxiv_location_conflict": "false"})


def test_disagreeing_urls_on_one_doi_remain_ambiguous_after_reload(tmp_path: Path):
    left = Paper(
        "First", doi="10.1/work", openalex_id="W1", pdf_url="https://arxiv.org/pdf/2301.00001",
    )
    right = replace(left, openalex_id="W2", pdf_url="https://arxiv.org/pdf/2301.00002")
    for order in permutations((left, right)):
        path = tmp_path / "corpus.jsonl"
        Corpus(list(order)).save(path)
        restored = Corpus.load(path, require_current=True)
        assert len(restored) == 1
        assert "arxiv" not in restored.papers[0].identifier_types
        assert restored.get("arxiv:2301.00001") is None
        assert restored.get("arxiv:2301.00002") is None


@pytest.mark.parametrize("field", ["identifier_aliases", "abstract_source_id", "source_record_count"])
def test_merged_snapshot_cannot_be_flattened_or_nested(tmp_path: Path, field: str):
    publication = Paper("Final", doi="10.1/work", year=2024, arxiv_id="2301.00001", venue="J")
    draft = Paper("Draft", "Evidence", arxiv_id="2301.00001", s2_id="S1")
    corpus = Corpus([publication, draft])
    path = tmp_path / "corpus.jsonl"
    corpus.save(path)
    row = json.loads(path.read_text())
    assert row["source_record_count"] == 2 and row[field]
    with pytest.raises(ValueError, match="Corpus.merge"):
        Corpus(corpus.papers)
    # Each signal alone is sufficient to require the original observations.
    flattened = {**publication.to_dict(), "identity_version": 2, field: row[field]}
    path.write_text(json.dumps(flattened))
    for reader in (Corpus.load, read_snapshot):
        with pytest.raises(ValueError, match="source_records"):
            reader(path)
    for nested in (
        {**publication.to_dict(), field: row[field]},
        {**publication.to_dict(), "source_records": row["source_records"]},
        {**publication.to_dict(), "identity_version": 2},
    ):
        path.write_text(json.dumps({**row, "source_records": [nested, draft.to_dict()]}))
        with pytest.raises(ValueError, match="Inconsistent source"):
            Corpus.load(path)


def test_duplicate_or_incomplete_observations_are_not_merge_evidence(tmp_path: Path):
    original = Paper("One", doi="10.1/one").to_dict()
    path = tmp_path / "corpus.jsonl"
    for sources in ([original, original], [original, None], [original, {}], None, {"input": original}):
        row = {**original, "identity_version": 2, "source_records": sources}
        path.write_text(json.dumps(row))
        with pytest.raises(ValueError, match="Inconsistent source"):
            Corpus.load(path)
    other = {**original, "title": "Two"}
    for count in (1, 2.0, "2"):
        path.write_text(json.dumps({
            **original, "identity_version": 2, "source_record_count": count,
            "source_records": [original, other],
        }))
        with pytest.raises(ValueError, match="Inconsistent source"):
            Corpus.load(path)
