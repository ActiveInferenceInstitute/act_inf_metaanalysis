"""Citation network analysis using networkx.

Builds directed citation graphs and computes network-level metrics
including PageRank, degree distributions, and community structure.
"""

from __future__ import annotations

import logging

import networkx as nx

from literature.models import Citation, Paper, normalize_doi, normalize_identifier

logger = logging.getLogger(__name__)


def build_citation_graph(
    papers: list[Paper], citations: list[Citation]
) -> nx.DiGraph:
    """Build a directed citation graph from papers and citation links.

    Each paper becomes a node with attributes (title, year, citation_count).
    Each citation becomes a directed edge from source to target.

    Args:
        papers: List of Paper objects to include as nodes.
        citations: List of Citation objects defining directed edges.

    Returns:
        Directed graph with paper nodes and citation edges.
    """
    graph = nx.DiGraph()

    for paper in papers:
        attrs: dict[str, object] = {}
        if paper.title is not None:
            attrs["title"] = paper.title
        if paper.year is not None:
            attrs["year"] = int(paper.year)
        if paper.citation_count is not None:
            attrs["citation_count"] = int(paper.citation_count)
            
        graph.add_node(paper.canonical_id, **attrs)

    for citation in citations:
        # Only add edges between nodes that exist in the graph
        if graph.has_node(citation.source_id) and graph.has_node(citation.target_id):
            graph.add_edge(citation.source_id, citation.target_id)

    return graph


def compute_network_metrics(
    graph: nx.DiGraph,
    hits_max_iter: int = 200,
    hits_tol: float = 1e-06,
) -> dict:
    """Compute summary metrics for a citation network.

    Args:
        graph: Directed citation graph.
        hits_max_iter: Maximum iterations for HITS convergence (default: 200).
        hits_tol: Convergence tolerance for HITS algorithm (default: 1e-06).

    Returns:
        Dictionary with keys:
            num_nodes: Number of nodes
            num_edges: Number of edges
            density: Graph density
            avg_in_degree: Average in-degree
            avg_out_degree: Average out-degree
            pagerank: Dict of top-10 nodes by PageRank score
            connected_components: Number of weakly connected components
    """
    num_nodes = graph.number_of_nodes()
    num_edges = graph.number_of_edges()

    density = nx.density(graph)

    if num_nodes > 0:
        in_degrees = [d for _, d in graph.in_degree()]
        out_degrees = [d for _, d in graph.out_degree()]
        avg_in_degree = sum(in_degrees) / num_nodes
        avg_out_degree = sum(out_degrees) / num_nodes
        max_in_degree = max(in_degrees) if in_degrees else 0
        max_out_degree = max(out_degrees) if out_degrees else 0
    else:
        avg_in_degree = 0.0
        avg_out_degree = 0.0
        max_in_degree = 0
        max_out_degree = 0

    # PageRank and HITS
    if num_nodes > 0:
        # PageRank
        pr = nx.pagerank(graph)
        sorted_pr = sorted(pr.items(), key=lambda x: (-x[1], str(x[0])))
        pagerank = {node: score for node, score in sorted_pr[:10]}
        
        # HITS (Hubs and Authorities)
        try:
            # Isolates make the HITS normalization singular. Exclude them and
            # use a fixed, uniform start vector so scores are repeatable.
            active_nodes = [
                node for node in sorted(graph.nodes(), key=str)
                if graph.degree(node) > 0
            ]
            hits_graph = graph.subgraph(active_nodes)
            nstart = {node: 1.0 for node in active_nodes}
            h, a = nx.hits(
                hits_graph, max_iter=hits_max_iter, tol=hits_tol, nstart=nstart
            )
            sorted_hubs = sorted(h.items(), key=lambda x: (-x[1], str(x[0])))
            sorted_auth = sorted(a.items(), key=lambda x: (-x[1], str(x[0])))
            hubs = {node: score for node, score in sorted_hubs[:10]}
            authorities = {node: score for node, score in sorted_auth[:10]}
        except Exception as e:
            logger.error("HITS algorithm failed: %s", e)
            hubs = {}
            authorities = {}
    else:
        pagerank = {}
        hubs, authorities = {}, {}

    # Weakly connected components
    if num_nodes > 0:
        connected_components = nx.number_weakly_connected_components(graph)
    else:
        connected_components = 0

    return {
        "num_nodes": num_nodes,
        "num_edges": num_edges,
        "density": density,
        "avg_in_degree": avg_in_degree,
        "avg_out_degree": avg_out_degree,
        "max_in_degree": max_in_degree,
        "max_out_degree": max_out_degree,
        "pagerank": pagerank,
        "hubs": hubs,
        "authorities": authorities,
        "connected_components": connected_components,
    }


def detect_communities(graph: nx.DiGraph) -> dict[str, int]:
    """Detect communities using greedy modularity on the undirected projection.

    Args:
        graph: Directed citation graph.

    Returns:
        Dictionary mapping node_id to community_id (integer).
        Returns empty dict if graph has fewer than 2 nodes.
    """
    if graph.number_of_nodes() < 2:
        return {}

    undirected = graph.to_undirected()

    # Isolates naturally become singleton communities here; greedy modularity
    # handles them. (Historical comment promised explicit isolate removal that
    # is not implemented — this note is kept in sync with the code, MIN-04.)
    communities = sorted(
        nx.community.greedy_modularity_communities(undirected),
        key=lambda community: tuple(sorted(str(node) for node in community)),
    )

    node_to_community: dict[str, int] = {}
    for community_id, community in enumerate(communities):
        for node in sorted(community, key=str):
            node_to_community[node] = community_id

    n_communities = len(set(node_to_community.values()))
    logger.info(
        "Community detection: %d communities from %d nodes",
        n_communities, graph.number_of_nodes(),
    )
    return node_to_community


def build_reference_index(papers: list[Paper]) -> dict[str, str]:
    """Build a lookup index mapping raw identifiers to corpus canonical IDs.

    Creates mappings from DOI, arXiv ID, S2 ID, and OpenAlex ID to the
    canonical_id of papers in the corpus. This enables cross-matching
    references that use source-specific identifier formats.

    Args:
        papers: List of Paper objects in the corpus.

    Returns:
        Dictionary mapping raw identifier strings to canonical IDs.
    """
    index: dict[str, str] = {}
    ambiguous: set[str] = set()
    # Corpus.get gives an independently observed preprint its primary key.
    # A merged publication can also retain conflicting source claims.
    reserved = {key for paper in papers for key in paper.disputed_arxiv_ids}
    reserved.update(p.canonical_id for p in papers if p.canonical_id.startswith("arxiv:"))
    for paper in papers:
        cid = paper.canonical_id
        keys = set(paper.identifiers)
        keys.update(paper.identifier_aliases)
        # Retain the original spellings for callers that access this dict directly.
        if paper.doi:
            keys.update((f"doi:{paper.doi}", f"doi:{normalize_doi(paper.doi)}"))
        if paper.arxiv_id:
            arxiv = paper.arxiv_id.strip()
            keys.add(arxiv if arxiv.lower().startswith("arxiv:") else f"arxiv:{arxiv}")
        # Drop only secondary claims before adding their raw spellings.
        for key in list(keys):
            normalized = normalize_identifier(key)
            if normalized in reserved and normalized != cid:
                keys.discard(key)
                continue
            kind, _, raw = key.partition(":")
            keys.add(raw)
            if kind == "openalex":
                short = raw.removeprefix("https://openalex.org/")
                keys.update((short, f"openalex:{short}"))
        for key in keys:
            if index.setdefault(key, cid) != cid:
                ambiguous.add(key)
    # A shared provider alias cannot identify which publication was cited.
    for key in list(index):
        if key in ambiguous or normalize_identifier(key) in ambiguous:
            del index[key]
    logger.info(
        "Reference index built: %d entries from %d papers",
        len(index), len(papers),
    )
    return index


def resolve_citations(
    papers: list[Paper],
    ref_index: dict[str, str],
    logger: logging.Logger,
) -> list[Citation]:
    """Resolve paper references to Citation objects using the reference index.

    For each paper's references, attempts to match against known corpus
    identifiers via the reference index. Logs match statistics.

    Args:
        papers: List of papers with references.
        ref_index: Lookup index from build_reference_index.
        logger: Logger for statistics output.

    Returns:
        List of Citation objects with resolved source and target IDs.
    """
    citations: list[Citation] = []
    total_refs = 0
    matched_refs = 0

    for paper in papers:
        for ref_id in paper.references:
            total_refs += 1
            resolved = ref_index.get(ref_id) or ref_index.get(normalize_identifier(ref_id))
            if resolved is None:
                # Support legacy free-form prefixes without crossing provider
                # namespaces when a typed ID is ambiguous or missing.
                if ":" in ref_id and ref_id.partition(":")[0].lower() not in {
                    "doi", "arxiv", "s2", "openalex", "http", "https",
                }:
                    raw = ref_id.split(":", 1)[1]
                    resolved = ref_index.get(raw) or ref_index.get(normalize_identifier(raw))

            if resolved and resolved != paper.canonical_id:
                citations.append(
                    Citation(source_id=paper.canonical_id, target_id=resolved)
                )
                matched_refs += 1

    logger.info(
        "Reference normalization: %d/%d refs resolved to corpus papers (%.1f%%)",
        matched_refs, total_refs,
        (matched_refs / total_refs * 100) if total_refs > 0 else 0,
    )
    return citations
