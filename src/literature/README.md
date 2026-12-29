# Literature Retrieval Module

Multi-source corpus generation for the Active Inference Meta-Analysis. Retrieves papers from
three academic APIs, deduplicates by canonical identifier, and persists to JSONL.

## Components

### `models.py`
Core data structures: `Paper`, `Author`, `Citation`. `Paper.canonical_id` returns the best
available identifier in priority order: DOI > arXiv ID > Semantic Scholar ID > OpenAlex ID >
title hash. An arXiv DOI belongs to the arXiv tier. `Paper.metadata_completeness` counts populated optional fields — used by corpus
merge to select the richer version of duplicate papers. Serializes to/from JSON dicts.

Key fields on `Paper`:
- `title, abstract, year` — abstract and year may be missing
- `doi, arxiv_id, s2_id, openalex_id` — identifier cascade
- `citation_count` — used in hypothesis scoring weight `log(1 + citations)`
- `references: list[str]` — raw reference strings for citation network resolution
- `pdf_url, is_open_access` — used by full-text ingestion (future Step 2)

### `corpus.py`
`Corpus` class: dict-backed collection keyed by `paper.canonical_id`. `add(paper)` merges
with existing by keeping the version with higher `metadata_completeness`. `merge(other_corpus)`
incorporates the source observations from another corpus. The JSONL format stores one
row per retained work, with its identity version and any contributing source records.

Key methods:
- `add(paper)` — deduplication merge
- `merge(other)` — in-place corpus merge
- `filter_by_year(start, end) -> Corpus`
- `filter_by_subfield(subfield) -> Corpus` — classifies on-the-fly; expensive on large corpora
- `Corpus.load(path)` — reconcile input records in memory
- `save(path)` — write the current identities and source observations
- `read_snapshot(path)` — look up a historical or corrected row by its recorded key

### `arxiv_client.py`
Searches arXiv Atom API (`http://export.arxiv.org/api/query`). Pagination: 100 results per page.
Rate limiting: 3s between requests. Retries: 3 attempts with exponential backoff. Parses XML
Atom format; strips version suffix from arXiv IDs for deduplication canonicalization.

- `search_arxiv(query, max_results, base_url, session, rate_limit_seconds) -> list[Paper]`

### `semantic_scholar.py`
Searches Semantic Scholar Graph API (`/paper/search/bulk`) with continuation-token pagination
and up to 1,000 records per request. Bulk search requests only fields supported by that endpoint;
nested references are obtained through the detail endpoint. Retries transient 429/5xx and transport
failures with bounded `Retry-After`-aware backoff. A terminal 429 raises a structured,
secret-safe `SemanticScholarRateLimitError` when `raise_on_error=True` and is recorded as a failed
source by the search runner.

- `search_semantic_scholar(query, max_results, base_url, session) -> list[Paper]`
- `get_paper_details(paper_id, base_url, session) -> Paper`

### `openalex_client.py`
Searches OpenAlex `/works` endpoint. Cursor-based pagination: 200 per page (more robust
than offset). Reconstructs abstracts from OpenAlex inverted-index format. Parses ORCID and
DOI URL prefixes automatically.

- `search_openalex(query, max_results, base_url, session) -> list[Paper]`
- `get_work_by_doi(doi, base_url, session) -> Paper`

## Deduplication Strategy

DOI comparisons ignore case, the DOI label and resolver prefixes. An observed
`10.48550/arxiv.<id>` DOI and the corresponding versionless arXiv ID identify the
same preprint. This comparison does not assign a DOI to a submission. OpenAlex can
supply an arXiv ID from agreeing arXiv repository links. An archived OpenAlex
record can also supply the submission through its stored arXiv abstract or PDF
URL. This lookup leaves the recorded fields and completeness score intact.
Explicit submission IDs take precedence. When OpenAlex locations disagree,
`arxiv_location_conflict` prevents a single retained URL from restoring the
disputed link on reload. A publication DOI and verified preprint ID on the
same record can join the two observations.

Matching titles, author lists, venues and dates are insufficient to join distinct
identifiers. Review possible publication and preprint pairs against source evidence.
Only records without provider IDs use a local hash of the normalized title and any
available year, venue, abstract, author names and ORCIDs. If connected records
disagree on a publication DOI or arXiv ID, only equal primary keys are combined.
Ambiguous aliases cannot resolve a citation. A later conflict can split an earlier
join after saving and reloading.

The source with the highest metadata completeness supplies the year, references and
citation count. Ties favor a source with a non-arXiv publication DOI, then one with an
abstract, then the lexicographically first case-folded title and sorted-key source JSON.
Citation counts are never added. If the selected source lacks an abstract, another
observation of that verified work can supply it. The corpus and extraction provenance
record its original key in `abstract_source_id`.

Stage 06 counts each identifier type at most once per reconciled work.
arXiv coverage and the full-text format categories include retained aliases,
arXiv DOIs and verified repository URLs. A bare submission ID supplies no DOI.
PDF availability still counts recorded URLs. These are metadata indicators.
No PDF or LaTeX source is downloaded or checked by this stage.

## Reading publications and rebuilding independently

Use `literature.corpus.read_snapshot(path)` for published evidence. It returns a mapping
from the exact recorded key to each paper. Unversioned rows use the original DOI
spelling, arXiv or provider ID, or the original title hash. Use the mapping keys when
joining historical assertions. The current `Paper.canonical_id` may differ. Manuscript
counts and citation nodes describe the rows of that same publication. Duplicate
historical keys are an error.

Use `Corpus.load(path)` to reconcile a corpus for new work. New JSONL rows use
`identity_version: 2`. Merged rows include the original provider observations in
`source_records`, their `source_record_count` and any `identifier_aliases` needed
for lookup. The reader checks that distinct observations reproduce the selected
record. It rejects nested merges and aliases or abstract donors without sources.
Use `Corpus.merge(other)` to import a reconciled corpus with its observations.
The analysis, extraction and full-text stages check identities before writing results.
Stage 01 resume leaves a populated snapshot unchanged.

Start a correction with a separate empty destination. The first command runs offline.
It preserves search events and failures, records input hashes and copies no
extraction, annotations or dependent results. The second rebuilds bibliometrics.

```sh
uv run --frozen python scripts/01_literature_search.py --rebuild-from output --output-dir candidate
uv run --frozen python scripts/02_meta_analysis_pipeline.py --corpus candidate/data/corpus.jsonl --output-dir candidate
```

Stage 03 needs a fresh extraction in that same destination with the configured model.
Use `--corpus candidate/data/corpus.jsonl --output-dir candidate`. Never rename old
assertion IDs or reuse the old ledger. Keep the original directory intact.

The version 2 completion ledger records `extraction_input_sha256` for every
completed paper, including zero-assertion outcomes. Each assertion also stores
its own input digest in provenance. The digest covers the paper ID, title,
abstract and donor, year, citations, references, both prompts with the ordered
hypotheses, model, pipeline and prompt versions, generation and retry options,
and confidence floor. Batch limits and worker allocation may change on resume.
Legacy or mismatched evidence blocks resume, scoring and `--clear-assertions`.
An explicit reset may replace the model after verifying the old inputs. Stage 08
recomputes the digests with the publication configuration and checks the stored
citation weights against the corpus.

Regenerate figures, validation, manuscript and release artifacts together in the
independent project before publication.
Stages that use a fixed project-relative output path require the independent project's
own `output/` directory. An unresolved source failure still blocks release.

## Output

`output/data/corpus.jsonl` — one JSON object per line, each representing a `Paper`.
Corpus size and inclusion period are injected at render time via `{{CORPUS_SIZE}}` and
`{{INCLUSION_PERIOD}}` from `src/manuscript/variables.py` (never hard-code N or years here).

See [AGENTS.md](AGENTS.md) for agent constraints and extension guidance.
