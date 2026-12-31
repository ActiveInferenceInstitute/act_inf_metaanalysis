"""Unified corpus management.

Provides a Corpus class that manages collections of Paper objects with
deduplication, merging, persistence (JSONL format), and filtering
capabilities.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Optional

from .models import Paper, arxiv_from_url, normalize_doi, normalize_identifier

logger = logging.getLogger(__name__)


def _source_order(paper: Paper) -> tuple[int, bool, bool, str, str]:
    """Rank actual observations only. Aliases must never improve a source's rank."""
    publication = bool(paper.doi and normalize_identifier(paper.doi).startswith("doi:"))
    return (
        -paper.metadata_completeness,
        not publication,
        not bool(paper.abstract),
        paper.title.casefold(),
        json.dumps(paper.to_dict(), sort_keys=True, ensure_ascii=False),
    )


def _combine(records: list[Paper]) -> Paper:
    """Keep a deterministic source's metadata and retain the other verified keys."""
    if len(records) == 1:
        return records[0]
    winner = min(records, key=_source_order)
    if not winner.abstract:
        donor = min((r for r in records if r.abstract), key=_source_order, default=None)
        if donor is not None:
            winner = replace(winner, abstract=donor.abstract, abstract_source_id=donor.historical_id)
    keys = {key for record in records for key in record.identifiers}
    # A repeated publication DOI may disagree on its secondary preprint.
    # The source rows retain both claims, but neither is a safe lookup key.
    arxiv_ids = frozenset(key for key in keys if key.startswith("arxiv:"))
    if len(arxiv_ids) > 1:
        keys.difference_update(arxiv_ids)
        winner = replace(
            winner, arxiv_id=None, identifier_aliases=[], disputed_arxiv_ids=arxiv_ids,
            arxiv_location_conflict=winner.arxiv_location_conflict
            or bool(winner.openalex_id and arxiv_from_url(winner.pdf_url)),
        )
    aliases = keys - set(winner.identifiers)
    # An arXiv DOI normalizes to the submission key, but a provider may
    # actually have supplied a DOI spelling that citation callers look up.
    # Preserve observed DOIs only. Never derive a DOI from an arXiv ID.
    for source in records:
        if source.doi and source.doi != winner.doi:
            key = normalize_identifier(source.doi)
            if key.startswith("arxiv:") and key in keys:
                aliases.add(f"doi:{normalize_doi(source.doi)}")
    if not aliases:
        return winner
    return replace(winner, identifier_aliases=sorted(aliases | set(winner.identifier_aliases)))


def _keys(record: Paper) -> tuple[str, ...]:
    return record.identifiers or (record.canonical_id,)


def _snapshot_rows(path: Path) -> Iterator[tuple[str, Paper, list[Paper]]]:
    """Read the recorded identity and the underlying provider observations."""
    merge_fields = {"identifier_aliases", "abstract_source_id", "source_record_count"}
    derived_fields = merge_fields | {"identity_version", "source_records"}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("A corpus row must be a JSON object")
            paper = Paper.from_dict(row)
            version = row.get("identity_version", 1)
            if type(version) is not int or version not in (1, 2):
                raise ValueError(f"Unsupported corpus identity_version: {version}")
            if version == 1 and merge_fields.intersection(row):
                raise ValueError("Unversioned merged rows lack verifiable source observations")
            key = paper.historical_id if version == 1 else paper.canonical_id
            if "source_records" in row:
                raw = row["source_records"]
                if (
                    version != 2 or not isinstance(raw, list) or len(raw) < 2
                    or type(row.get("source_record_count", len(raw))) is not int
                    or row.get("source_record_count", len(raw)) != len(raw)
                    or any(
                        not isinstance(item, dict) or "title" not in item
                        or derived_fields.intersection(item)
                        for item in raw
                    )
                ):
                    raise ValueError(f"Inconsistent source records for {key}")
                sources = [Paper.from_dict(source) for source in raw]
                rebuilt = Corpus(sources)
                if rebuilt.papers != [paper] or len(rebuilt._sources[key]) != len(sources):
                    raise ValueError(f"Inconsistent source records for {key}")
                # Retain the validated source claims for snapshot reference lookup.
                paper.disputed_arxiv_ids = rebuilt.papers[0].disputed_arxiv_ids
            else:
                if merge_fields.intersection(row):
                    raise ValueError(f"Merged row {key} requires original source_records")
                sources = [paper]
            yield key, paper, sources


def read_snapshot(path: Path) -> dict[str, Paper]:
    """Index the exact rows used by a publication, without normalizing their keys.

    Unversioned snapshots use the original spelling and title-hash algorithm.
    The returned keys, not the current Paper.canonical_id, identify the historical
    evidence. A duplicate key cannot safely identify a publication row.
    """
    rows: dict[str, Paper] = {}
    for key, paper, _ in _snapshot_rows(path):
        if key in rows:
            raise ValueError(f"Duplicate snapshot paper ID: {key}")
        rows[key] = paper
    return rows


class Corpus:
    """Reconcile provider IDs for new analyses. Titles never link identified works."""

    def __init__(self, papers: Optional[list[Paper]] = None) -> None:
        self._papers: dict[str, Paper] = {}
        self._sources: dict[str, list[Paper]] = {}
        self._by_id: dict[str, set[str]] = defaultdict(set)
        for paper in papers or []:
            self.add(paper)

    def _discard(self, cid: str) -> None:
        del self._papers[cid]
        for key in {key for source in self._sources.pop(cid) for key in _keys(source)}:
            self._by_id[key].remove(cid)
            if not self._by_id[key]:
                del self._by_id[key]

    def _store(self, records: list[Paper]) -> None:
        paper = _combine(records)
        cid = paper.canonical_id
        self._papers[cid] = paper
        self._sources[cid] = records
        for source in records:
            for key in _keys(source):
                self._by_id[key].add(cid)

    def add(self, paper: Paper) -> None:
        """Re-evaluate only the connected component touched by this observation.

        A late conflict can retract a bridge, even after save and reload. In an
        ambiguous component only identical primary keys are safe to combine.
        """
        if (
            paper.identifier_aliases or paper.abstract_source_id is not None
            or paper.disputed_arxiv_ids
        ):
            raise ValueError("Use Corpus.merge to preserve original source_records")
        keys = set(_keys(paper))
        pending = list(keys)
        owners: set[str] = set()
        while pending:
            for cid in self._by_id.get(pending.pop(), ()):
                if cid in owners:
                    continue
                owners.add(cid)
                for source in self._sources[cid]:
                    for key in _keys(source):
                        if key not in keys:
                            pending.append(key)
                            keys.add(key)
        if not owners:
            self._store([paper])
            return
        records = [source for cid in sorted(owners) for source in self._sources[cid]]
        if paper in records:
            return
        records.append(paper)
        records.sort(key=_source_order)
        for cid in owners:
            self._discard(cid)
        if any(sum(k.startswith(kind) for k in keys) > 1 for kind in ("doi:", "arxiv:")):
            groups: dict[str, list[Paper]] = defaultdict(list)
            for source in records:
                groups[source.canonical_id].append(source)
            for group in groups.values():
                self._store(group)
        else:
            self._store(records)

    def merge(self, other: Corpus) -> None:
        """Import observations, retaining the ability to retract ambiguous bridges."""
        for sources in list(other._sources.values()):
            for source in sources:
                self.add(source)

    @property
    def papers(self) -> list[Paper]:
        return list(self._papers.values())

    def get(self, canonical_id: str) -> Optional[Paper]:
        """Look up a canonical ID or an unambiguous normalized alias."""
        key = normalize_identifier(canonical_id)
        if key in self._papers:
            return self._papers[key]
        owners = self._by_id.get(key)
        if not owners or len(owners) != 1:
            return None
        paper = self._papers[next(iter(owners))]
        return paper if key in paper.identifiers else None

    def __len__(self) -> int:
        return len(self._papers)

    def __contains__(self, canonical_id: str) -> bool:
        return self.get(canonical_id) is not None

    def remove(self, canonical_id: str) -> bool:
        """Remove the selected work, including its provider observations."""
        paper = self.get(canonical_id)
        if paper is None:
            return False
        self._remove_groups({paper.canonical_id})
        return True

    def _remove_groups(self, cids: set[str]) -> None:
        # Removing a conflicting owner may make a previously ambiguous bridge
        # safe. Revisit the surviving neighbors before writing the next snapshot.
        neighbors = {
            owner for cid in cids for source in self._sources[cid]
            for key in _keys(source) for owner in self._by_id[key]
        } - cids
        survivors = [row for cid in sorted(neighbors) for row in self._sources[cid]]
        for cid in cids | neighbors:
            self._discard(cid)
        for source in survivors:
            self.add(source)

    def drop_where(self, predicate: Callable[[Paper], bool]) -> int:
        """Remove matching groups together and return the number selected."""
        # A single deletion can merge a survivor into another group due for removal.
        to_remove = {cid for cid, paper in self._papers.items() if predicate(paper)}
        self._remove_groups(to_remove)
        return len(to_remove)

    def drop_before_year(self, start_year: int) -> int:
        """Remove papers published before start_year, retaining unknown years."""
        return self.drop_where(lambda paper: paper.year is not None and paper.year < start_year)

    def _subset(self, papers: list[Paper]) -> Corpus:
        return Corpus([source for p in papers for source in self._sources[p.canonical_id]])

    def filter_by_year(
        self, start: Optional[int] = None, end: Optional[int] = None
    ) -> Corpus:
        """Filter papers by publication year range.

        Args:
            start: Minimum year (inclusive). None means no lower bound.
            end: Maximum year (inclusive). None means no upper bound.

        Returns:
            New Corpus containing only papers within the year range.
            Papers with year=None are excluded.
        """
        if start is not None and end is not None and start > end:
            raise ValueError(f"filter_by_year: start={start} > end={end}")
        filtered: list[Paper] = []
        for paper in self.papers:
            if paper.year is None:
                continue
            if start is not None and paper.year < start:
                continue
            if end is not None and paper.year > end:
                continue
            filtered.append(paper)
        return self._subset(filtered)

    def filter_by_subfield(self, subfield: str) -> Corpus:
        """Filter papers by Active Inference domain classification.

        Uses lazy import of classify_paper from analysis.subfield_classifier
        to avoid circular dependencies at module load time.

        Args:
            subfield: Domain name to filter for (e.g., "C1_neuroscience",
                "C2_robotics", "A2_philosophy").

        Returns:
            New Corpus containing only papers classified under the domain.
        """
        from analysis.subfield_classifier import classify_paper

        filtered: list[Paper] = []
        for paper in self.papers:
            classification = classify_paper(paper)
            if classification == subfield:
                filtered.append(paper)
        return self._subset(filtered)

    def save(self, path: Path) -> None:
        """Persist one row per work. Merged rows retain their source observations."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for cid, paper in self._papers.items():
                row = {**paper.to_dict(), "identity_version": 2}
                if len(self._sources[cid]) > 1:
                    row["source_record_count"] = len(self._sources[cid])
                    row["source_records"] = [source.to_dict() for source in self._sources[cid]]
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        logger.info("Saved %d papers to %s", len(self), path)

    @classmethod
    def load(
        cls, path: Path, *, min_year: Optional[int] = None, require_current: bool = False
    ) -> Corpus:
        """Reconcile an input in memory. Writers must require a consistent snapshot."""
        corpus = cls()
        recorded = []
        for key, paper, sources in _snapshot_rows(path):
            if require_current:
                recorded.append((key, paper))
            for source in sources:
                corpus.add(source)
        if require_current and (
            len(recorded) != len(corpus)
            or any(corpus._papers.get(key) != paper for key, paper in recorded)
        ):
            raise ValueError(
                "Corpus identities have changed. Preserve the original output and use "
                "Stage 01 --rebuild-from with a separate --output-dir."
            )
        if min_year is not None:
            corpus.drop_before_year(min_year)
        logger.info("Loaded %d papers from %s", len(corpus), path)
        return corpus

    @classmethod
    def for_analysis(cls, path: Path, data_dir: Path) -> Corpus:
        """Refuse to mix a supplied corpus with a different output snapshot."""
        existing = data_dir / "corpus.jsonl"
        if existing.exists() and not existing.samefile(path):
            raise ValueError("Output already contains a different corpus. Use a separate --output-dir.")
        return cls.load(path, require_current=True)
