#!/usr/bin/env bash
# fetch_release_assets.sh — restore the archived output trees (output/snapshots/<UTC>/ and the staged
# output/release/nanopublications-<date>/ packages, about 71 MB, 468 files) from the
# `output-archive-v2.0.6` GitHub release into their original paths, checking each SHA-256 against
# output/release-manifest.tsv. Files already present with the right digest are skipped; zero-byte
# rows (GitHub rejects empty assets) are created locally.
#   scripts/fetch_release_assets.sh            all files
#   scripts/fetch_release_assets.sh <pattern>  only paths matching a grep -E pattern, e.g. nanopublications-2026-07-26
set -euo pipefail
cd "$(dirname "$0")/.."
base=https://github.com/ActiveInferenceInstitute/act_inf_metaanalysis/releases/download/output-archive-v2.0.6
tail -n +2 output/release-manifest.tsv | grep -E -- "${1:-.}" | while IFS=$'\t' read -r asset bytes sha path; do
  if [ -f "$path" ] && echo "$sha  $path" | sha256sum -c --status; then continue; fi
  mkdir -p "$(dirname "$path")"
  # GitHub rejects empty release assets, so zero-byte files are created locally, not downloaded.
  if [ "$bytes" = 0 ]; then : > "$path"; echo "created empty $path"; continue; fi
  curl -fsSL --retry 3 -o "$path.part" "$base/$asset"
  echo "$sha  $path.part" | sha256sum -c --status || { echo "checksum mismatch: $asset" >&2; rm -f "$path.part"; exit 1; }
  mv "$path.part" "$path"; echo "fetched $path"
done
