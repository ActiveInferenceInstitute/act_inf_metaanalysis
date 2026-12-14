# Active Inference Skills for act_inf_metaanalysis

Use this portable bundle to choose a procedure and record what its result supports.

| Skill | Observable output | Role |
| --- | --- | --- |
| [Audit a nanopublication and its evidence score](aii-audit-nanopublications/SKILL.md) | Assertion identifier with source and extraction attribution | Task skill |
| [Trace a research claim to its evidence](aii-trace-research-claim/SKILL.md) | Versioned source-to-claim evidence trail | Task skill |

## Choose a workflow

- [metaanalysis-nanopublication](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis/blob/65088ea45924297694ff65d5e838540fdd381d27/README.md) uses `local`. Catalogue status `pass`. Recorded run IDs `nanopublication`.
- [repo-1204226043](https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis/blob/65088ea45924297694ff65d5e838540fdd381d27/src/knowledge_graph/README.md) uses `unspecified runtime`. Catalogue status `reference`. Documentary route.

The source links identify reviewed procedures. Check the runtime, input and revision listed by the route before using a retained check as evidence. Record a new observation separately.

## Install or refresh

Use the [pinned Active Inference Skills source](https://github.com/ActiveInferenceInstitute/aii-active-inference-skills/tree/5e8317002b02f17a1f5b97f458027e85953b4a7d) with Python 3.14 or 3.15. Set the source and destination to your checkouts. Review the dry run before installing in a project.

```sh
skills_source=/path/to/aii-active-inference-skills
project=/path/to/agent-project
test "$(git -C "$skills_source" rev-parse HEAD)" = "5e8317002b02f17a1f5b97f458027e85953b4a7d" && \
PYTHONPATH="$skills_source/src" python3.14 -m aii_skills export \
  --target codex --out "$project" --repository ActiveInferenceInstitute/act_inf_metaanalysis --dry-run
```

For Claude Code use `--target claude`. For Markdown that can be read without agent discovery use `--target portable`. An existing managed installation can be upgraded after inspecting conflicts. A fresh export to an empty staging directory gives an independent copy for comparison.

The [selection receipt](repository-selection.json) records the host baseline, source revision, closure and route evidence. The [install manifest](.aii-skills-install.json) maps files to SHA-256 hashes. Each skill directory carries its own license and notices.
