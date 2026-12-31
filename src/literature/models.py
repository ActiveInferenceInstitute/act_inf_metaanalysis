"""Data models for literature corpus.

Provides Paper, Author, and Citation dataclasses used throughout
the Active Inference meta-analysis pipeline for representing
bibliographic records, authorship, and citation relationships.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional


_ARXIV_ID = r"(?:\d{4}\.\d{4,5}|[a-z][a-z0-9.-]*/\d{7})"
_ID_PRIORITY = {"doi": 0, "arxiv": 1, "s2": 2, "openalex": 3}


def normalize_doi(value: str) -> str:
    """Return a comparison key without changing the recorded source spelling."""
    value = value.strip().lower().removeprefix("doi:").strip()
    return re.sub(r"^(?:https?://)?(?:dx\.)?doi\.org/", "", value).strip()


def arxiv_from_url(url: str | None) -> str | None:
    """Extract a versionless ID only from an arXiv abstract or PDF URL."""
    match = re.fullmatch(
        rf"https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/({_ARXIV_ID})"
        r"(?:v\d+)?(?:\.pdf)?(?:[?#].*)?",
        (url or "").strip().lower(),
    )
    return match[1] if match else None


def normalize_identifier(value: str) -> str:
    """Normalize DOI and arXiv references while preserving opaque provider IDs."""
    value = value.strip()
    doi = normalize_doi(value)
    if doi.startswith("10.") or value.lower().startswith("doi:"):
        match = re.fullmatch(rf"10\.48550/arxiv\.({_ARXIV_ID})(?:v\d+)?", doi)
        return f"arxiv:{match[1]}" if match else f"doi:{doi}"
    arxiv = value.lower().removeprefix("arxiv:").strip()
    match = re.fullmatch(rf"({_ARXIV_ID})(?:v\d+)?", arxiv)
    arxiv_id = match[1] if match else arxiv_from_url(arxiv)
    return f"arxiv:{arxiv_id}" if arxiv_id else value


@dataclass
class Author:
    """Represents a paper author.

    Attributes:
        name: Full name (e.g., "Karl Friston")
        affiliation: Institution name, if known
        orcid: ORCID identifier, if known
    """

    name: str
    affiliation: Optional[str] = None
    orcid: Optional[str] = None


@dataclass
class Citation:
    """A directional citation link between two papers.

    Attributes:
        source_id: Canonical ID of the citing paper
        target_id: Canonical ID of the cited paper
        context: Optional citation context text
    """

    source_id: str
    target_id: str
    context: Optional[str] = None


@dataclass
class Paper:
    """Represents a single research paper.

    The canonical_id property returns the best available identifier
    with priority: doi > arxiv_id > s2_id > openalex_id > title hash.

    Attributes:
        title: Paper title
        abstract: Paper abstract text
        authors: List of Author objects
        year: Publication year
        doi: Digital Object Identifier
        arxiv_id: arXiv identifier (e.g., "2301.12345")
        s2_id: Semantic Scholar paper ID
        openalex_id: OpenAlex work ID
        venue: Publication venue/journal
        citation_count: Number of citations
        references: List of canonical IDs this paper cites
        publication_date: Full publication date if available
        pdf_url: Direct URL to a PDF of the full text, if available
        is_open_access: Whether the paper is open access
        full_text_source: Provenance of the full text (e.g., "arxiv",
            "publisher", "repository")
        identifier_aliases: Additional source IDs retained from merged records.
        abstract_source_id: Recorded source key if another observation supplied the abstract.
        arxiv_location_conflict: An OpenAlex URL cannot establish a unique submission.
    """

    title: str
    abstract: str = ""
    authors: list[Author] = field(default_factory=list)
    year: Optional[int] = None
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    s2_id: Optional[str] = None
    openalex_id: Optional[str] = None
    venue: Optional[str] = None
    citation_count: int = 0
    references: list[str] = field(default_factory=list)
    publication_date: Optional[date] = None
    pdf_url: Optional[str] = None
    is_open_access: Optional[bool] = None
    full_text_source: Optional[str] = None
    identifier_aliases: list[str] = field(default_factory=list)
    abstract_source_id: Optional[str] = None
    arxiv_location_conflict: bool = False
    # Corpus derives these lookup exclusions from validated source_records.
    # They do not participate in serialization, source ranking or equality.
    disputed_arxiv_ids: frozenset[str] = field(
        default=frozenset(), kw_only=True, repr=False, compare=False,
    )

    def __post_init__(self) -> None:
        if not isinstance(self.arxiv_location_conflict, bool):
            raise ValueError("arxiv_location_conflict must be a boolean")
        if not isinstance(self.identifier_aliases, list) or any(
            not isinstance(key, str)
            or key.partition(":")[0] not in _ID_PRIORITY
            or not key.partition(":")[2].strip()
            for key in self.identifier_aliases
        ):
            raise ValueError("identifier_aliases must contain typed paper identifiers")
        for prefix in ("doi:", "arxiv:"):
            if sum(key.startswith(prefix) for key in self.identifiers) > 1:
                raise ValueError(f"conflicting {prefix} identifiers on one paper")

    @property
    def identifiers(self) -> tuple[str, ...]:
        """Return all persistent identity keys, strongest first, without title guesses."""
        keys = []
        doi = normalize_doi(self.doi or "")
        if doi:
            keys.append(normalize_identifier(f"doi:{doi}"))
        if self.arxiv_id and self.arxiv_id.strip():
            arxiv = re.sub(r"^arxiv:\s*", "", self.arxiv_id.strip(), flags=re.I)
            if arxiv:
                keys.append(normalize_identifier(f"arxiv:{arxiv}"))
        if self.s2_id and self.s2_id.strip():
            keys.append(f"s2:{self.s2_id.strip()}")
        if self.openalex_id and self.openalex_id.strip():
            keys.append(f"openalex:{self.openalex_id.strip()}")
        keys.extend(normalize_identifier(key) for key in self.identifier_aliases)
        # Older OpenAlex rows retained the PDF location but omitted arxiv_id.
        # Derive a lookup key without changing the observation or its rank.
        # Direct IDs and known location conflicts take precedence over one URL.
        if (
            self.openalex_id and self.openalex_id.strip()
            and not self.arxiv_location_conflict
            and not any(key.startswith("arxiv:") for key in keys)
            and (submission := arxiv_from_url(self.pdf_url))
        ):
            keys.append(f"arxiv:{submission}")
        return tuple(sorted(dict.fromkeys(keys), key=lambda k: _ID_PRIORITY[k.partition(":")[0]]))

    @property
    def identifier_types(self) -> frozenset[str]:
        """Report normalized IDs and actually supplied DOI spellings once per work."""
        kinds = {key.partition(":")[0] for key in self.identifiers}
        if normalize_doi(self.doi or "") or any(
            key.startswith("doi:") for key in self.identifier_aliases
        ):
            kinds.add("doi")
        return frozenset(kinds)

    @property
    def historical_id(self) -> str:
        """Reproduce unversioned publication keys exactly, including DOI case."""
        for kind, raw in (
            ("doi", self.doi), ("arxiv", self.arxiv_id),
            ("s2", self.s2_id), ("openalex", self.openalex_id),
        ):
            if raw:
                return f"{kind}:{raw}"
        digest = hashlib.sha256(self.title.lower().strip().encode("utf-8")).hexdigest()
        return f"title:{digest[:16]}"

    @property
    def canonical_id(self) -> str:
        """Return best available identifier with priority: doi > arxiv_id > s2_id > openalex_id > title hash."""
        keys = self.identifiers
        if keys:
            return keys[0]
        # Deterministic title fallback: builtin hash() is process-randomized
        # (PYTHONHASHSEED) and can be negative, so it must not be used for a
        # stable cross-run identity. Truncated sha256 matches src/literature/AGENTS.md.
        title_key = " ".join(self.title.casefold().split())
        if self.authors or self.year is not None or self.venue or self.abstract:
            # Two unattributed records with incompatible evidence should stay
            # separate. This local key never supplies a missing provider ID.
            fields = [title_key, str(self.year), self.venue or "", self.abstract or ""]
            for author in self.authors:
                fields.extend((author.name, author.orcid or ""))
            title_key = "\0".join(" ".join(value.casefold().split()) for value in fields)
        digest = hashlib.sha256(title_key.encode("utf-8")).hexdigest()[:16]
        return f"title:{digest}"

    @property
    def metadata_completeness(self) -> int:
        """Count of non-None metadata fields for merge priority.

        Returns:
            Number of populated optional fields.
        """
        count = 0
        if self.abstract:
            count += 1
        if self.authors:
            count += 1
        if self.year is not None:
            count += 1
        if self.doi:
            count += 1
        if self.arxiv_id:
            count += 1
        if self.s2_id:
            count += 1
        if self.openalex_id:
            count += 1
        if self.venue:
            count += 1
        if self.citation_count > 0:
            count += 1
        if self.references:
            count += 1
        if self.publication_date:
            count += 1
        if self.pdf_url:
            count += 1
        if self.is_open_access is not None:
            count += 1
        return count

    def to_dict(self) -> dict:
        """Serialize paper to dictionary for JSONL storage.

        Returns:
            Dictionary representation suitable for JSON serialization.
        """
        return {
            "title": self.title,
            "abstract": self.abstract,
            "authors": [
                {"name": a.name, "affiliation": a.affiliation, "orcid": a.orcid}
                for a in self.authors
            ],
            "year": self.year,
            "doi": self.doi,
            "arxiv_id": self.arxiv_id,
            "s2_id": self.s2_id,
            "openalex_id": self.openalex_id,
            "venue": self.venue,
            "citation_count": self.citation_count,
            "references": self.references,
            "publication_date": self.publication_date.isoformat()
            if self.publication_date
            else None,
            "pdf_url": self.pdf_url,
            "is_open_access": self.is_open_access,
            "full_text_source": self.full_text_source,
            **({"identifier_aliases": self.identifier_aliases} if self.identifier_aliases else {}),
            **({"abstract_source_id": self.abstract_source_id} if self.abstract_source_id else {}),
            **({"arxiv_location_conflict": True} if self.arxiv_location_conflict else {}),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Paper:
        """Deserialize paper from dictionary.

        Args:
            data: Dictionary with paper fields.

        Returns:
            Paper instance reconstructed from the dictionary.
        """
        if "disputed_arxiv_ids" in data:
            raise ValueError("Disputed arXiv IDs must be derived from source_records")
        authors = [Author(**a) for a in data.get("authors", [])]
        pub_date = None
        if data.get("publication_date"):
            pub_date = date.fromisoformat(data["publication_date"])
        return cls(
            title=data["title"],
            abstract=data.get("abstract", ""),
            authors=authors,
            year=data.get("year"),
            doi=data.get("doi"),
            arxiv_id=data.get("arxiv_id"),
            s2_id=data.get("s2_id"),
            openalex_id=data.get("openalex_id"),
            venue=data.get("venue"),
            citation_count=data.get("citation_count", 0),
            references=data.get("references", []),
            publication_date=pub_date,
            pdf_url=data.get("pdf_url"),
            is_open_access=data.get("is_open_access"),
            full_text_source=data.get("full_text_source"),
            identifier_aliases=data.get("identifier_aliases", []),
            abstract_source_id=data.get("abstract_source_id"),
            arxiv_location_conflict=data.get("arxiv_location_conflict", False),
        )
