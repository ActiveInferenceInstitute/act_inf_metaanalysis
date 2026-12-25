# Active Inference Meta-Analysis — Documentation

**Paper:** *A Living Literature Review Architecture for Active Inference: Scalable Assertion Extraction, Nanopublications, and Citation-Weighted Hypothesis Scoring*

**Package / upstream reference:** [github.com/ActiveInferenceInstitute/act_inf_metaanalysis](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis)

**Current publication PDF:** [act_inf_metaanalysis_v2.0.6_2026-07-26.pdf](../act_inf_metaanalysis_v2.0.6_2026-07-26.pdf). The root PDF is the dated public release copy; `output/pdf/act_inf_metaanalysis_combined.pdf` is the reproducible pipeline render.

**Template monorepo path:** `projects_archive/act_inf_metaanalysis/` (archived; not pipeline-discovered).

Project-level documentation for the `act_inf_metaanalysis` pipeline.

Use the [documentation index](documentation-index.md) to browse the
[reference guides](reference/). The current
[tooling source registry](reference/tooling_inventory.yaml) lives alongside
those guides. Historical pipeline receipts record its original
`doc/tooling_inventory.yaml` path.

The generated `output/` tree is versioned in the public repository for
reproducibility. It contains the current data, 16 figures, hydrated manuscript,
HTML/PDF renders, reports and validation records. The archived trees (the dated
snapshot `output/snapshots/20260724T161303Z/` and the staged nanopublication
packages `output/release/nanopublications-2026-07-24/` and `-2026-07-26/`, about
71 MB) are published as assets of the
[`output-archive-v2.0.6`](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis/releases/tag/output-archive-v2.0.6)
release; [`output/release-manifest.tsv`](../output/release-manifest.tsv) lists each
file's original path, size and SHA-256, and `scripts/fetch_release_assets.sh`
restores them in place (checked against the manifest). Reports that cite those
paths (for example `output/reports/evidence_registry.json` and
`pipeline_manifest.json`) keep their original paths and hashes. New snapshots and
staged packages stay local (`.gitignore`) and are published the same way.
Local environments and caches remain excluded by `.gitignore`.

> See the [reference guide conventions](reference/AGENTS.md),
> [project-wide contributor conventions](../AGENTS.md), and
> [project setup and overview](../README.md).

## Gates

`./run.sh` (repository root) is the only gate entry point. Each arm runs the
command defined once in `scripts/gate.py`, and `.github/workflows/ci.yml`
invokes the same arms. Hosted GitHub Actions is currently unavailable for the
organization, so the local gate (`./run.sh lint && ./run.sh types && ./run.sh docs && ./run.sh gnn && ./run.sh test-full`) is the evidence.

| Arm | What it runs |
| --- | --- |
| `./run.sh` | default: `test-fast` (pytest with the `slow` marker excluded) |
| `./run.sh lint` | `ruff check src/ scripts/ tests/` |
| `./run.sh types` | `mypy src/` |
| `./run.sh test-full` | `pytest tests/ --cov=src --cov-fail-under=90` |
| `./run.sh docs` | `scripts/check_docs.py` (relative links, anchors, index coverage) |
| `./run.sh gnn` | pinned GNN conformance parse/type check |
| `./run.sh render` | `scripts/15_render_publication.py --output-root .render-check` |
| `./run.sh all` | lint, types, test-full, docs, gnn, render |
| `./run.sh bench` | refreshes [`_generated/gate_arms.md`](_generated/gate_arms.md) |

The GNN conformance step runs in the workflow's single `gate` job (display name
`gate (lint, types, docs, gnn, tests)`); the step is named
`Pinned GNN conformance` and executes `./run.sh gnn`. It reads
`.github/gnn-pin.json` — schema `gnn-importer-pin/v1`, repository
`ActiveInferenceInstitute/Generalized_Notation_Notation`, tag `v6.0.0`,
revision `fe5f9cc0d717e71e3855e0029843da4cc98ef3d4` — and parses the three
sketches listed in [`../.github/GNN.md`](../.github/GNN.md). The workflow does
not use the `ActiveInferenceInstitute/.github` `setup-python-uv` composite
action; it pins `actions/checkout`, `actions/setup-python`, and
`astral-sh/setup-uv` directly.

The authoritative forward backlog is the [project-level TODO](../TODO.md). It
contains only scoped minor and medium work; each item has dependencies and an
acceptance gate.

---

## Central Philosophy: Reproducible Generative Research

This pipeline rejects ad-hoc analysis in favor of **Reproducible Generative Research**. It is built from **13 numbered pipeline scripts** (01–04, 06–14), the render stage (`15_render_publication.py`), and the canonical manuscript hydrator: retrieval, analysis, extraction, figures, hydration, PDF/HTML render, full-text QA, deterministic validation, cross-artifact validation, manifest closure, review-queue preparation, safe snapshot inventory, tooling-source verification, release preflight, and release-package verification. By structuring the literature review this way, this platform ensures:

1. **Verifiable Provenance**: Every paper, classification, and assertion is strictly mapped from public APIs (arXiv, Semantic Scholar, and OpenAlex) through atomic JSONL intermediate states into the final visual output.
2. **Robust Extensibility**: New papers incrementally stream into the corpus, and new LLM models can instantly backfill metadata assessments via checkpointed resumes.
3. **Artifact Duality**: Project documentation adheres to strict constraints, requiring human-readable `README.md` and semantic subagent parameters in `AGENTS.md` for every single module.

---

## Onboarding Path for Researchers

If you are joining the Active Inference Institute to extend this pipeline, you should consume the documentation hub in the following order:

1. **[architecture.md](reference/architecture.md)** — Understand the 5-stage core data flow (plus the QA/closure scripts 06–14) and why we enforce a "Thin Orchestrator" scripting pattern.
2. **[data_formats.md](reference/data_formats.md)** — Internalize the schemas (especially JSONL/TriG) that form the nervous system between modules.
3. **[scripts.md](reference/scripts.md)** — Learn how to execute, pause, configure, and troubleshoot the pipeline from the command line.
4. **[hypotheses.md](reference/hypotheses.md)** — Understand the theoretical domain bounds and the mathematical formulation of our citation-weighted scoring logic.
5. **[ai_meta_analysis_playbook.md](reference/ai_meta_analysis_playbook.md)** — Follow the complete reproducible operating procedure and recovery paths.
6. **[../TODO.md](../TODO.md)** — Review the forward minor/medium backlog and acceptance gates.
7. **[../gnn/README.md](../gnn/README.md)** — See the illustrative GNN structural sketches for three of the eight hypotheses (documentation only; they carry no evidence and are not pipeline inputs).
8. **[../.github/GNN.md](../.github/GNN.md)** — Read what the pinned GNN conformance job parses and which revision it uses.
9. **[_generated/gate_arms.md](_generated/gate_arms.md)** — Check the measured wall time per gate arm on the current host.

---

## Quick Start

```bash
# From the project root (projects_archive/act_inf_metaanalysis/ in the monorepo,
# or the repository root in a standalone clone)

# Core content-generation chain (run in order):
uv run python scripts/01_literature_search.py --config docs/manuscript/config.yaml
uv run python scripts/02_meta_analysis_pipeline.py
uv run python scripts/03_build_knowledge_graph.py --config docs/manuscript/config.yaml
uv run python scripts/04_generate_figures.py
uv run python scripts/z_generate_manuscript_variables.py --project .

# Render the hydrated manuscript (pandoc -> XeLaTeX -> BibTeX).
# Use ./run.sh render to render into .render-check/ without touching output/.
uv run python scripts/15_render_publication.py

# QA and closure scripts (run after the content chain):
uv run python scripts/06_fulltext_assessment.py
uv run python scripts/07_run_validation_study.py --sample-fraction 0.10 --min-size 200
uv run python scripts/08_validate_artifacts.py
uv run python scripts/09_write_pipeline_manifest.py
uv run python scripts/11_prepare_evidence_pilots.py
uv run python scripts/12_snapshot_output.py
uv run python scripts/13_verify_tooling_inventory.py
uv run python scripts/10_release_preflight.py
uv run python scripts/14_verify_release_package.py
```

---

## Pipeline Overview

```mermaid
flowchart LR
    subgraph "Stage 1"
        S1["01_literature_search.py"]
    end
    subgraph "Stage 2"
        S2["02_meta_analysis_pipeline.py"]
    end
    subgraph "Stage 3"
        S3["03_build_knowledge_graph.py"]
    end
    subgraph "Stage 4"
        S4["04_generate_figures.py"]
    end
    subgraph "Stage 5"
        S5["z_generate_manuscript_variables.py"]
    end
    subgraph "Render"
        S5B["15_render_publication.py"]
    end
    subgraph "QA and closure"
        S6["06_fulltext_assessment.py"]
        S7["07_run_validation_study.py"]
        S8["08_validate_artifacts.py"]
        S9["09_write_pipeline_manifest.py"]
        S10["10_release_preflight.py"]
        S11["11_prepare_evidence_pilots.py"]
        S12["12_snapshot_output.py"]
        S13["13_verify_tooling_inventory.py"]
        S14["14_verify_release_package.py"]
    end

    APIs["arXiv / S2 / OpenAlex"] --> S1
    S1 -->|corpus.jsonl| S2
    S1 -->|corpus.jsonl| S3
    S2 -->|7 JSON files| S4
    S3 -->|5 JSON/JSONL files| S4
    S4 -->|16 PNG figures| Figs["output/figures/"]
    S2 & S3 -->|analysis JSONs| S5
    S5 -->|rendered .md| MS["output/manuscript/"]
    S5 & S4 -->|hydrated .md + figures| S5B
    S5B -->|PDF and HTML| Render["output/pdf/, output/web/"]
    S1 -->|corpus.jsonl| S6
    S6 -->|fulltext_assessment.json| Data["output/data/"]
    S1 & S3 -->|corpus + nanopublications| S7
    S7 -->|sample.csv, labels_rule_reference.csv, validation_metrics.json| Val["output/validation/, output/reports/"]
    S8 & S9 --> S10
    S7 --> S11
    S11 -->|review queues and protocols| Pilot["output/validation/"]
    S12 -->|inventory and optional snapshot copy| Snap["output/reports/ and output/snapshots/"]
    S13 -->|dated source/license/activity report| Tool["output/reports/tooling_verification.json"]
    S11 & S12 & S13 --> S10
    S10 -->|release_preflight.json, RDF package, final manifest| Rel["output/release/, output/reports/"]
    S10 --> S14
    S14 -->|hash/count verification| Rel
```

| Stage | Script | Key Inputs | Key Outputs |
| --- | --- | --- | --- |
| 1. Literature Search | `01_literature_search.py` | API access, config.yaml | `corpus.jsonl` |
| 2. Meta-Analysis | `02_meta_analysis_pipeline.py` | `corpus.jsonl` | `subfield_classification.json`, `temporal_analysis.json`, `tfidf_data.json`, `topics.json`, `citation_network.json`, `citation_graph.gml`, `subfield_timeline.json` |
| 3. Knowledge Graph | `03_build_knowledge_graph.py` | `corpus.jsonl`, Ollama LLM | `nanopublications.jsonl`, `nanopublications.trig`, `hypothesis_scores.json`, `hypothesis_trends.json`, `assertion_summary.json` |
| 4. Visualization | `04_generate_figures.py` | All Stage 2+3 outputs | 16 PNG figures in `output/figures/` |
| 5. Variable Hydration | `z_generate_manuscript_variables.py` | All Stage 2+3 outputs | Rendered manuscript in `output/manuscript/`, `output/data/manuscript_variables.json` |
| 5b. Render | `15_render_publication.py` | Hydrated sections, `manuscript_variables.json`, `figure_registry.json` | `output/pdf/act_inf_metaanalysis_combined.pdf`, `output/web/index.html`, `output/reports/render_receipt.json` |
| 6. Full-Text Assessment | `06_fulltext_assessment.py` | `corpus.jsonl` | `output/data/fulltext_assessment.json` |
| 7. Validation Study | `07_run_validation_study.py` | `corpus.jsonl`, `nanopublications.jsonl` | `output/validation/sample.csv`, `output/validation/labels_rule_reference.csv`, `output/reports/validation_metrics.json` |
| 8. Artifact Contract | `08_validate_artifacts.py` | All current artifacts | `output/reports/artifact_contract.json` |
| 9. Pipeline Manifest | `09_write_pipeline_manifest.py` | Inputs, outputs, versions, gates | `output/reports/pipeline_manifest.json` |
| 10. Release Preflight | `10_release_preflight.py` | Current artifacts, render outputs, tests, tooling gate | `output/reports/release_preflight.json`, `output/release/` |
| 11. Evidence Pilots | `11_prepare_evidence_pilots.py` | Corpus, validation sample | Review queues, protocols, pilot manifest |
| 12. Snapshot Inventory | `12_snapshot_output.py` | Current output tree | Inventory and optional non-overwriting snapshot |
| 13. Tooling Verification | `13_verify_tooling_inventory.py` | Retained tooling registry, public sources | `output/reports/tooling_verification.json` |
| 14. Release Package Verification | `14_verify_release_package.py` | Staged nanopublication package | `output/reports/release_package_verification.json` |

*Stage 7 is a deterministic **rule-based reference-annotator agreement** study (a reproducibility floor), **not** a human validation. Stages 8 and 9 close the cross-artifact and provenance gates; Stages 11–13 prepare the remaining release inputs, Stage 10 runs the fail-closed release gate and refreshes the final manifest, and Stage 14 verifies the package.*

---

## Configuration

The pipeline reads settings from `docs/manuscript/config.yaml`. CLI flags override config values.

**Priority:** CLI flags > config.yaml > script defaults

| Section | Key | Default | Description |
| --- | --- | --- | --- |
| `search` | `query` | `"active inference free energy principle"` | Search query for all APIs |
| `search` | `max_results` | `1000` | Max results per source |
| `search` | `resume` | `true` | Merge with existing corpus |
| `search` | `clear_corpus` | `false` | Delete corpus before searching |
| `search` | `arxiv_queries` | (5 default queries) | Override arXiv multi-query list |
| `search` | `relevance_keywords` | (10 default keywords) | Override relevance filter keyword list |
| `knowledge_graph` | `checkpoint_interval` | `25` | Flush nanopubs every N papers |
| `knowledge_graph` | `clear_assertions` | `false` | Delete nanopubs and restart |
| `knowledge_graph` | `max_papers` | `null` | Limit papers for LLM (null = all) |
| `hypothesis_definitions` | `H1`..`H8` | (8 standard) | Custom hypothesis names and descriptions |
| `subfield_keywords` | `A1_formal`..`C5_biology` | (8 domains) | Override domain classification keywords |

---

## Output Files

| File | Stage | Format | Description |
| --- | --- | --- | --- |
| `corpus.jsonl` | 1 | JSON Lines | Deduplicated papers (15 fields per record) |
| `subfield_classification.json` | 2 | JSON | Domain → paper count mapping |
| `subfield_timeline.json` | 2 | JSON | Domain → {year → count} nested mapping |
| `temporal_analysis.json` | 2 | JSON | Year counts, cumulative, CAGR, peak year, doubling time |
| `tfidf_data.json` | 2 | JSON | TF-IDF matrix, feature names, domain labels, tokenized docs |
| `topics.json` | 2 | JSON | NMF topics (top-10 words + weights per topic) |
| `citation_network.json` | 2 | JSON | Network metrics: nodes, edges, density, PageRank top-5, HITS top-5 |
| `citation_graph.gml` | 2 | GML | Full NetworkX directed graph |
| `nanopublications.jsonl` | 3 | JSON Lines | LLM-extracted assertions with provenance |
| `hypothesis_scores.json` | 3 | JSON | Citation-weighted scores per hypothesis `[-1, 1]` |
| `hypothesis_trends.json` | 3 | JSON | Year-by-year cumulative hypothesis scores |
| `assertion_summary.json` | 3 | JSON | Total assertions, type counts, per-hypothesis breakdown |
| `nanopublications.trig` | 3 | RDF/TriG | Nanopub.net-compliant RDF export (four named graphs per nanopub) |
| `figures/*.png` | 4 | PNG | 16 publication-quality visualizations (300 DPI, ≥16pt fonts) |
| `docs/manuscript/*.md` | 5 | Markdown | Rendered sections with `{{VAR}}` placeholders replaced |

---

## Manuscript Navigation

| Section file | Key figures generated | Key `{{VAR}}` injected | Source script |
| --- | --- | --- | --- |
| `00_abstract.md` | — | `CORPUS_SIZE`, `CAGR_PCT`, `YEAR_START`, `YEAR_END`, `CITATION_EDGES`, `CITATION_RESOLUTION_PCT` | Stage 5 |
| `03a_results_field_overview.md` | `field_summary.png`, `subfield_distribution.png`, `growth_curve.png`, `subfield_timeline.png` | `A1_COUNT`…`C5_PCT`, `PEAK_YEAR`, `CAGR_PCT` | Stage 2 + 5 |
| `03_results_hypothesis.md` | `hypothesis_dashboard.png`, `evidence_timeline.png`, `assertion_breakdown.png`, `assertion_summary.png` | `H1_SCORE`…`H8_SCORE`, `TOTAL_ASSERTIONS` | Stage 3 + 5 |
| `03c_results_text_analytics.md` | `word_cloud.png`, `pca_embeddings.png`, `term_heatmap.png`, `dendrogram.png`, `topic_term_bars.png`, `cooccurrence_matrix.png` | `NUM_TOPICS`, `NUM_VOCAB_FEATURES` | Stage 2 + 5 |
| `03d_results_citation_network.md` | `citation_network.png`, `degree_distribution.png` | `CITATION_NODES`, `CITATION_EDGES`, `CITATION_DENSITY_PCT` | Stage 2 + 5 |

Variable hydration is handled by `src/manuscript/variables.py`, invoked by the canonical `scripts/z_generate_manuscript_variables.py` entrypoint. See `docs/manuscript/README.md` for the full variable-to-source mapping.

---

## Incremental Resume

| Feature | CLI Flag | Config Key | Effect |
| --- | --- | --- | --- |
| Corpus resume | `--resume` (default on) | `search.resume` | Loads existing corpus, fetches only new papers |
| Clear corpus | `--clear-corpus` | `search.clear_corpus` | Rebuilds corpus from scratch |
| LLM resume | *(automatic)* | *(always on)* | Reads `nanopublications.jsonl`, skips processed papers |
| Clear assertions | `--clear-assertions` | `knowledge_graph.clear_assertions` | Deletes nanopubs, re-extracts all |
| Max papers limit | `--max-papers N` | `knowledge_graph.max_papers` | Process at most N papers via LLM |

---

## Documentation Index

| Document | Scope |
| --- | --- |
| [architecture.md](reference/architecture.md) | Pipeline design, module dependency graph, data flow |
| [documentation-index.md](documentation-index.md) | Flat index of every long-lived document |
| [AGENTS.md](AGENTS.md) | Conventions for this hub and its generated receipt |
| [scripts.md](reference/scripts.md) | Per-script CLI reference with all flags, YAML keys, and examples |
| [api_reference.md](reference/api_reference.md) | Module-level API documentation (all 5 packages, 25 module sections) |
| [data_formats.md](reference/data_formats.md) | Output file schemas and field documentation |
| [citation_metadata.md](reference/citation_metadata.md) | CITATION.cff/DOI, per-paper citation fields, canonical-ID priority, and citation-network artifacts |
| [hypotheses.md](reference/hypotheses.md) | Hypothesis definitions, scoring formula, and LLM prompt |
| [visualization_guide.md](reference/visualization_guide.md) | All 16 figure types with source data and rendering details |
| [ai_meta_analysis_playbook.md](reference/ai_meta_analysis_playbook.md) | Stage-by-stage reproducible operating procedure and recovery rules |
| [tooling_inventory.yaml](reference/tooling_inventory.yaml) | Source registry for the publication-facing tooling table |
| [testing.md](reference/testing.md) | Test architecture, slow-marker split, and coverage configuration |
| [_generated/gate_arms.md](_generated/gate_arms.md) | Measured wall time per gate arm (generated by `./run.sh bench`) |
| [CODE_QUALITY_AUDIT.md](reference/CODE_QUALITY_AUDIT.md) | Thermo-nuclear maintainability audit (2026-05-24) |

## What happened to a paper between search and extraction?

Choose a record from the [retrieval method](manuscript/02a_methods_retrieval.md) and
follow its identifier into the
[extraction method](manuscript/02b_methods_extraction.md). Resolve duplicate records
before counting included studies. Keep exclusions, missing fields and unreviewed
records separate when tracing the denominator of a result.
