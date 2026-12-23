#!/bin/sh
# Single entry point for every local gate arm.
#
#   ./run.sh              # default quick arm: fast tests
#   ./run.sh lint         # ruff, the same command the CI workflow runs
#   ./run.sh types        # mypy over src/
#   ./run.sh test-fast    # pytest without the slow figure tests, no coverage gate
#   ./run.sh test-full    # pytest with the 90% coverage gate
#   ./run.sh docs         # relative-link and documentation-index check
#   ./run.sh gnn          # pinned GNN conformance parse/type check
#   ./run.sh render       # manuscript PDF/HTML render into .render-check/
#   ./run.sh all          # lint, types, test-full, docs, gnn, render
#   ./run.sh bench        # time every arm and refresh doc/_generated/gate_arms.md
#   ./run.sh --list
#
# The arm commands live in scripts/gate.py so the workflow, the docs and this
# script cannot drift apart.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# The gate is qualified on one uv release. `required-version` in pyproject.toml
# (or uv.toml) is the wider install compatibility floor; this is the version the
# gate actually tests. Keep it in sync with the CI setup-uv pin.
UV_GATE_VERSION="0.13.6"

check_uv_version() {
    local have
    have="$(command -v uv >/dev/null 2>&1 && uv --version 2>/dev/null | awk '{print $2}')"
    if [ -z "$have" ]; then
        echo "gate requires uv ${UV_GATE_VERSION}, found none on PATH" >&2
        echo "install it from https://docs.astral.sh/uv/ and retry" >&2
        exit 127
    fi
    if [ "$have" != "$UV_GATE_VERSION" ]; then
        echo "gate requires uv ${UV_GATE_VERSION}, found ${have} — run \`uv self update --version ${UV_GATE_VERSION}\` or use the pinned toolchain (e.g. \`uv tool run --from uv==${UV_GATE_VERSION} uv run ...\`)" >&2
        echo "the compatibility floor is declared by required-version; this gate tests ${UV_GATE_VERSION}" >&2
        exit 2
    fi
}
check_uv_version
exec uv run --project "$ROOT" python "$ROOT/scripts/gate.py" "$@"
