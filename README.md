# Active Inference Meta-Analysis

> **Repository status:** This standalone repository is the canonical home of the project. A copy is
> also mirrored under `projects_archive/act_inf_metaanalysis/` in the template monorepo, where it is
> kept for inspection and is not run by that monorepo's `./run.sh` (see [Archive layout](#archive-layout)).

**Repository:** [github.com/ActiveInferenceInstitute/act_inf_metaanalysis](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis)

**Current snapshot (2026-07-26):** PDF/HTML rendering and local artifact/package
validation pass; the publication gate remains fail-closed because the latest
resume-safe Semantic Scholar bulk probe returned HTTP 500 after bounded retries.
The existing 1,106-paper snapshot was preserved, so the package is reproducible
and reviewable but not source-complete for a new live publication.

**Current publication PDF:** [act_inf_metaanalysis_v2.0.6_2026-07-26.pdf](act_inf_metaanalysis_v2.0.6_2026-07-26.pdf). This date-stamped root artifact is the public release copy; `output/pdf/act_inf_metaanalysis_combined.pdf` remains the reproducible render output used by the pipeline.

[![Build Status](https://img.shields.io/badge/build-passing-brightgreen)](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis/actions)
[![Coverage gate](https://img.shields.io/badge/coverage-gate%2090%25-brightgreen)](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis)
[![Tests](https://img.shields.io/badge/tests-pytest-blue)](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis)
[![Python 3.12](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC%20BY%204.0-yellow.svg)](https://creativecommons.org/licenses/by/4.0/)

> A computational meta-analysis of the **Active Inference** and **Free Energy Principle (FEP)** literature. Multi-source retrieval, LLM-based assertion extraction (nanopublications), citation-weighted hypothesis triage, and a rule-based reference-annotator agreement check map the field's evidence landscape—scores indicate evidence mapping, not scientific confirmation.

---

## Table of contents

- [What this project does](#-what-this-project-does)
- [System architecture](#%EF%B8%8F-system-architecture)
- [Quick start](#-quick-start)
- [Required local PR check](#required-local-pr-check)
- [Archive layout](#archive-layout)
- [Directory structure](#%EF%B8%8F-directory-structure)
- [Core methodologies](#-core-methodologies)
- [Further reading](#-further-reading)
- [Changelog](#-changelog)
- [InstituteOS sidecar](#instituteos-sidecar)

---

## 🎯 What This Project Does

This repository houses the entire data pipeline, source code, and manuscript generation logic to empirically analyze the growth and structure of Active Inference research.

- ✅ **Automated Literature Mining:** Interrogates arXiv, Semantic Scholar, and OpenAlex.
- ✅ **Knowledge Graph Construction:** Serializes LLM-extracted assertions into RDF-compatible semantic triads.
- ✅ **Hypothesis Triage:** Citation-weighted evidence mapping for 8 core structural claims (not confirmation).
- ✅ **Advanced Visualization:** Generates publication-ready growth curves, PCA embeddings, term heatmaps, and citation networks using a colorblind-safe palette.

---

## 🗺️ System Architecture

The pipeline follows a highly modular, decoupled architecture routing raw literature data through an extraction and analysis pipeline into visualization and manuscript generation.

```mermaid
graph TD
    subgraph Data Sources
        OALEX[OpenAlex API]
        S2[Semantic Scholar API]
        ARXIV[arXiv API]
    end

    subgraph Literature Pipeline
        CORPUS[Corpus Deduplication\n\Canonical ID Priority]
        CLASSIFY[Subfield Classification\n\8-Domain Taxonomy]
    end

    subgraph Knowledge Graph Pipeline
        LLM[LLM Assertion Extraction\n\Abstract Analysis]
        NANO[Nanopublications\n\RDF Assertion Triads]
        SCORE[Citation-Weighted Scoring\n\Logarithmic Evidence]
    end

    subgraph Analysis & Output
        VIZ[Publication Visualizations\n\16 Figure Types]
        MD[Manuscript Generation\n\Markdown -> PDF]
    end

    OALEX --> CORPUS
    S2 --> CORPUS
    ARXIV --> CORPUS
    
    CORPUS --> CLASSIFY
    CLASSIFY --> LLM
    LLM --> NANO
    NANO --> SCORE
    
    SCORE --> VIZ
    VIZ --> MD

    classDef source fill:#e1f5fe,stroke:#01579b,stroke-width:2px;
    classDef lit fill:#fff3e0,stroke:#e65100,stroke-width:2px;
    classDef kg fill:#f3e5f5,stroke:#4a148c,stroke-width:2px;
    classDef out fill:#e8f5e8,stroke:#1b5e20,stroke-width:2px;

    class OALEX,S2,ARXIV source;
    class CORPUS,CLASSIFY lit;
    class LLM,NANO,SCORE kg;
    class VIZ,MD out;
```

---

## 🚀 Quick Start

Use `uv` for dependencies. Run every command from the root of this repository.

### Running the gates

Use `uv` for dependency management and run everything through the single gate
entry point, from the **repository root** (a standalone clone's root is the
project root; in the template monorepo it is
`projects_archive/act_inf_metaanalysis/`):

```bash
uv sync --extra dev  # First time only: install dependencies
./run.sh             # default arm: fast tests (slow figure tests excluded)
./run.sh test-full   # full suite with the 90% coverage gate
./run.sh all         # lint, types, test-full, docs, gnn, render
```

Each arm runs the command defined in `scripts/gate.py`; `.github/workflows/ci.yml`
invokes the same arms. The [required local PR check](#required-local-pr-check)
selects the five arms needed for merging.

**Important:** The full test suite requires `rdflib`, `wordcloud`, and `scikit-learn` to be installed.
If any of these are missing, pytest will abort with a clear error listing the missing packages.

Example single module:

```bash
uv run pytest tests/knowledge_graph/test_hypothesis.py -v
```

### Required local PR check

The `main` ruleset currently requires no status check (it only blocks deletion and
force-push of `main`, as of 2026-12-06), and hosted GitHub Actions is currently
unavailable for the organization. The local gate is the evidence: run
`./run.sh lint && ./run.sh types && ./run.sh docs && ./run.sh gnn && ./run.sh test-full` on the pull request head before merging. Maintainers who publish the
`gate (local, lint, types, docs, gnn, tests)` commit status from the Institute's
internal GitVault tooling use the optional procedure below.

Set `PR_NUMBER` to the pull request number. From a standalone clone with
`origin` pointing to this repository, set `PR_CHECKOUT` to an absolute path
for a new worktree and fetch the exact head. In GitVault, use a separate worktree under
`Local/worktrees/` and acquire the repository lease for the fetch and
worktree creation.

```bash
set -euo pipefail
repo=ActiveInferenceInstitute/act_inf_metaanalysis
context='gate (local, lint, types, docs, gnn, tests)'
live_pr_head() {
  gh pr view "$PR_NUMBER" --repo "$repo" --json state,baseRefName,headRefOid |
    jq -er 'select(.state == "OPEN" and .baseRefName == "main") |
      .headRefOid | select(test("^[0-9a-f]{40}$"))'
}
tested_head=$(live_pr_head)
git fetch --no-tags origin "refs/pull/$PR_NUMBER/head" </dev/null
test "$(git rev-parse FETCH_HEAD </dev/null)" = "$tested_head"
git worktree add --detach "$PR_CHECKOUT" "$tested_head" </dev/null
cd "$PR_CHECKOUT"
test "$(git rev-parse HEAD </dev/null)" = "$tested_head"
test -z "$(git status --porcelain </dev/null)"
```

Prepare the locked development environment with Python 3.12. The pinned GNN
parser environment must also be prepared for an offline launch. A first
`./run.sh gnn` provisions it from the revision in
[`.github/gnn-pin.json`](.github/gnn-pin.json).

```bash
export UV_PYTHON=3.12 UV_LOCKED=1
uv sync --locked --extra dev
./run.sh gnn
```

Run all required arms with that environment from the clean checkout. In
GitVault, run the block as one bounded `execute --classification test`
launch following GitVault's `docs/EXECUTE.md`. Bind this repository and the
exact `tested_head` in the intent. Prepare the environment before admission
and keep the gate output with the successful `exit.json` receipt.

Save these arms in a shell file outside the checkout and set `GATE_SCRIPT`
to its absolute path.

```bash
set -e
export UV_PYTHON=3.12 UV_LOCKED=1 UV_OFFLINE=1 MPLBACKEND=Agg
./run.sh lint
./run.sh types
./run.sh docs
./run.sh gnn
./run.sh test-full
```

Set `VAULT` to the GitVault launcher and `GATE_INTENT` to the reviewed
intent file's absolute path, then launch the check.

```bash
"$VAULT" execute --classification test --intent "$GATE_INTENT" \
  --repository "$repo" --cwd "$PR_CHECKOUT" -- /bin/bash "$GATE_SCRIPT"
```

### Publish the local PR result

An authorized maintainer uses the mapped Institute identity and enables
status publication through GitVault’s `state` write class. Set
`GATE_EXIT_RECEIPT` to the launch's `exit.json`. Review the gate output
to confirm that every required arm passed. Continue in the same shell
and verify the receipt and live PR head before planning the status.

```bash
set -euo pipefail
receipt_head=$(jq -er --arg repo "$repo" '
  .payload | select(.classification == "test" and .outcome == "SUCCEEDED"
    and .returncode == 0 and .source_unchanged == true and .binding.source == $repo
    and .descendants.sample_errors == 0 and .descendants.remaining == [])
  | .binding.revision | select(test("^[0-9a-f]{40}$"))
' "$GATE_EXIT_RECEIPT")
test "$receipt_head" = "$tested_head"
test "$(live_pr_head)" = "$tested_head"
digest=$(shasum -a 256 "$GATE_EXIT_RECEIPT")
status_parameters=$(jq -cn --arg repo "$repo" --arg head "$tested_head" \
  --arg context "$context" --arg digest "${digest%% *}" '{
    repository:$repo, expected_commit:$head, context:$context, state:"success",
    description:("Local gate passed. Receipt SHA-256 " + $digest[:16])
  }')
plan=$("$VAULT" plan github-status --parameters "$status_parameters")
plan_id=$(jq -er .github <<< "$plan")
phrase=$(jq -er .confirmation <<< "$plan")
"$VAULT" github-apply --plan "$plan_id"
```

After reviewing the plan's repository, SHA and context, recheck the
PR head and apply its confirmation phrase. If the head moved, rerun
the full gate on the new head and make a fresh plan.

```bash
test "$(live_pr_head)" = "$tested_head"
"$VAULT" github-apply --plan "$plan_id" --apply --confirm "$phrase"
gh api "repos/$repo/commits/$tested_head/status" |
  jq -e --arg head "$tested_head" --arg context "$context" '
    .sha == $head and any(.statuses[]; .context == $context and .state == "success")
  '
test "$(live_pr_head)" = "$tested_head"
gh pr checks "$PR_NUMBER" --repo "$repo" --required --json name,state,bucket |
  jq -e --arg context "$context" '
    any(.[]; .name == $context and .state == "SUCCESS" and .bucket == "pass")
  '
```

### Running the orchestration scripts

Thin orchestrators live under `scripts/` (13 numbered pipeline scripts, the render stage `15_render_publication.py`, plus the canonical `z_` hydrator; run from the **repository root** — in the template monorepo `cd projects_archive/act_inf_metaanalysis` first):

```bash
# 1. Literature search (multi-source; default merges into existing corpus — use --no-resume to ignore it)
uv run python scripts/01_literature_search.py --log-level INFO

# 2. Meta-analysis processing
uv run python scripts/02_meta_analysis_pipeline.py --log-level DEBUG

# 3. Build & evaluate the knowledge graph
uv run python scripts/03_build_knowledge_graph.py

# 4. Render all manuscript figures
uv run python scripts/04_generate_figures.py --dpi 300

# 5. Hydrate manuscript variables through the template-recognized entrypoint
uv run python scripts/z_generate_manuscript_variables.py --project .

# 6. Render the hydrated manuscript to PDF and HTML
uv run python scripts/15_render_publication.py

# 7. Audit full-text availability across the corpus
uv run python scripts/06_fulltext_assessment.py

# 8. (Validation / QA — optional) Rule-based reference-annotator agreement study.
#    Deterministic reproducibility floor, NOT a human validation. Not part of the
#    core content-generation chain; run after 03 has produced nanopublications.
uv run python scripts/07_run_validation_study.py --sample-fraction 0.10 --min-size 200

# 9–10. Validate cross-artifact consistency and write the pipeline manifest
uv run python scripts/08_validate_artifacts.py
uv run python scripts/09_write_pipeline_manifest.py
uv run python scripts/11_prepare_evidence_pilots.py
uv run python scripts/12_snapshot_output.py
uv run python scripts/13_verify_tooling_inventory.py
uv run python scripts/10_release_preflight.py
uv run python scripts/14_verify_release_package.py
```

If extraction is interrupted, rerun Stage 3 with the same config and without
`--clear-assertions`. Checkpointed paper IDs are skipped and the original
extraction `run_id` is preserved; `output/data/extraction_state.json` records
whether the run is resumable or complete.

Steps 1–5 produce the manuscript content and figures; `15_render_publication.py`
renders the hydrated manuscript to PDF and HTML from the declared variables file.
Scripts 06–09 provide full-text QA, deterministic validation, cross-artifact
validation, and the initial manifest. Steps 11–13 prepare review queues,
snapshots, and tooling-source evidence before Stage 10 runs the release preflight
and refreshes the final manifest. Stage 14 verifies the staged release package.
See the [script reference](docs/reference/scripts.md) for each script's full flag list.

---

## Archive layout

In the template monorepo, this tree is symlinked at `projects_archive/act_inf_metaanalysis/` (typically pointing at a local template workspace). It is **not** discovered by `./run.sh` unless promoted to `projects/`. The standalone publication repository versions the complete generated `output/` tree so the current data, figures, hydrated manuscript, reports, validation records, release package, snapshots, PDF, and HTML are available alongside the source.

A nested `.git/` directory may be present from standalone repository history; the template monorepo uses the symlink as the working copy. Local environments, caches, coverage databases, and bytecode remain ignored; generated publication outputs are intentionally versioned.

---

## 🏗️ Directory Structure

```text
act_inf_metaanalysis/
├── act_inf_metaanalysis_v2.0.6_2026-07-26.pdf  # date-stamped publication artifact
├── src/                        # Core library (literature, analysis, knowledge_graph, visualization)
├── tests/                      # Pytest suite; 90% coverage gate in pyproject.toml
├── scripts/                    # Numbered orchestrators (01–04, 06–14) plus canonical hydration
├── docs/                       # Documentation hub
│   ├── manuscript/             # Markdown sections, config.yaml, references.bib
│   └── reference/              # Architecture, API, data formats, scripts
└── gnn/                        # Illustrative GNN structural sketches for H1, H4, H8 (docs only)
```

---

## 🔬 Core Methodologies

### 1. Literature & Subfield Classification (`src/literature/`, `src/analysis/`)

Downloads are merged leveraging a cascading priority canonical ID check (DOI > arXiv > Semantic Scholar > OpenAlex > Title Hash). Extracted papers are passed through a deterministic, token-boundary-aware classification system routing them into heavily customized taxonomy containing *Domain A* (Core Theory), *Domain B* (Tools), and *Domain C* (Applications: Neuroscience, Robotics, Language, Psychiatry, Biology).

### 2. RDF-Enriched Nanopublications (`src/knowledge_graph/`)

At the core of the extraction pipeline is an automated system assigning each abstract one or more rigorous structured metadata attributes. Each valid *Assertion* asserts evidence either `<supports>`, `<contradicts>`, or remains `<neutral>` against 8 established empirical FEP Hypotheses, persisting to JSONL via a graceful `networkx` fallback `rdflib` semantic model.

### 3. Hypothesis Scoring

To weigh the literature equitably, raw assertions are normalized and transformed with a citation-weighting mechanism. A logarithmic dampener ensures that highly cited foundational papers mathematically inform consensus, without permitting hyper-cited singular papers (e.g. Friston 2010) to eclipse the emerging consensus from newly published subdomains.

### 4. Cohesive Aesthetics (`src/visualization/`)

Visualization outputs utilize a central, heavily customized `style.py` module implementing a strict colorblind-safe categorical scheme, centralized font standardization (ensuring PDF LaTeX compilation consistency), spacing ratios, and custom 3-degree polynomial smoothed distributions for clean, publisher-ready asset generation.

---

## 📚 Further Reading

Looking to dive deeper? Check out the comprehensive documentation hubs:

- **[Architecture Guide](docs/reference/architecture.md)** — In-depth overview of the data pipeline and module definitions.
- **[Data Formats](docs/reference/data_formats.md)** — Schema definitions for Corpus mapping, RDF serializations, and outputs.
- **[Citation Metadata](docs/reference/citation_metadata.md)** — `CITATION.cff`/DOI, per-paper citation fields, canonical-ID priority, and the citation-network artifacts.
- **[Project Agents](AGENTS.md)** — Operational metadata and configuration requirements for this distinct subproject.
- **[Documentation Hub](docs/README.md)** — Project-level quick start and advanced pipeline flags.
- **[Documentation Index](docs/documentation-index.md)** — Flat index of every long-lived document.
- **[Gate Arms](docs/_generated/gate_arms.md)** — Measured wall time per gate arm, refreshed by `./run.sh bench`.
- **[GNN conformance](.github/GNN.md)** — The `.github/gnn-pin.json` parser pin and what the conformance job parses.
- **[GNN sketches](gnn/README.md)** — Illustrative GNN models of the structure behind hypotheses H1, H4, and H8 (documentation, not evidence); repositories that consume the notation follow the [GNN downstream adoption guide](https://github.com/ActiveInferenceInstitute/Generalized_Notation_Notation/blob/main/docs/gnn/integration/downstream_adoption.md).
- **[Project TODO](TODO.md)** — Authoritative forward backlog for minor and medium work, with acceptance gates.
- **[AI Meta-Analysis Playbook](docs/reference/ai_meta_analysis_playbook.md)** — Reproducible stage-by-stage operating procedure.
- **[Contributing](CONTRIBUTING.md)** — Conventions and gates for new contributors.
- **[Citing this work](CITATION.cff)** — Zenodo DOI `10.5281/zenodo.19461934`, CC-BY-4.0.
- **[Security](SECURITY.md)** — How to report vulnerabilities.

*Note: The project applies an automated documentation parity standard constraint. Every underlying module inside `src/` and `tests/` features dedicated component-level `README.md` and `AGENTS.md` files mapping code functionality tightly to logic constraints.*

*This project was developed within the Docxology research infrastructure.*

## 📋 Changelog

The canonical, continuously updated changelog lives in **[CHANGELOG.md](CHANGELOG.md)** — treat it as the single source of truth. (An earlier copy was duplicated here and drifted several releases behind; this section is intentionally kept to a short pointer to avoid that recurring.)

**Current release: v2.0.6 (2026-07-26 closure)** — adds configuration-driven live-refresh provenance, partial-year-safe temporal statistics, topic stability diagnostics, cross-artifact validation, canonical manuscript hydration, external tooling verification, and PDF/HTML-only render closure while preserving the honest rule-based validation boundary. The current working tree adds Semantic Scholar retrieval hardening and canonical public-repository metadata. The latest measured gate is recorded in [docs/_generated/gate_arms.md](docs/_generated/gate_arms.md) (generated by `./run.sh bench`), not copied here.

See **[CHANGELOG.md](CHANGELOG.md)** for the full per-release history (v2.0.0 → v2.0.6).

---

## InstituteOS sidecar

This repository carries a committed [`.aii/`](.aii/README.md) sidecar with curated
InstituteOS metadata (`aii-sidecar/v1`): category, maturity, ecosystem relations,
key artifacts, provenance, and portable tasks. InstituteOS reads this metadata.

## Active Inference Skills

See the [repository skill bundle](skills/README.md) for portable procedures, their source revisions, and installation instructions.
