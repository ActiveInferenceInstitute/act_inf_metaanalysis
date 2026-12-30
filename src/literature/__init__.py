"""Multi-source literature retrieval and corpus management."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

from .models import Paper, Author, Citation
from .corpus import Corpus

if TYPE_CHECKING:
    from .arxiv_client import search_arxiv
    from .semantic_scholar import search_semantic_scholar, get_paper_details, get_citations
    from .openalex_client import search_openalex, get_work_by_doi

__all__ = [
    "Paper",
    "Author",
    "Citation",
    "Corpus",
    "search_arxiv",
    "search_semantic_scholar",
    "get_paper_details",
    "get_citations",
    "search_openalex",
    "get_work_by_doi",
]

# Importing the corpus for an offline rebuild must not initialize HTTP clients.
_CLIENT_MODULES = {
    "search_arxiv": ".arxiv_client",
    "search_semantic_scholar": ".semantic_scholar",
    "get_paper_details": ".semantic_scholar",
    "get_citations": ".semantic_scholar",
    "search_openalex": ".openalex_client",
    "get_work_by_doi": ".openalex_client",
}


def __getattr__(name: str) -> object:
    """Resolve the public client functions only when a caller requests one."""
    module = _CLIENT_MODULES.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    function = getattr(import_module(module, __name__), name)
    globals()[name] = function
    return function


def __dir__() -> list[str]:
    return sorted(set(globals()).union(__all__))
