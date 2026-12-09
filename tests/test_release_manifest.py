"""The release-asset manifest stays a valid, complete index of the archived output trees."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
MANIFEST = PROJECT / "output" / "release-manifest.tsv"
ASSET_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
ARCHIVED_PREFIXES = ("output/snapshots/", "output/release/")


def _rows() -> list[list[str]]:
    lines = MANIFEST.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "asset\tbytes\tsha256\tpath"
    return [line.split("\t") for line in lines[1:]]


def test_manifest_rows_are_well_formed_and_unique() -> None:
    rows = _rows()
    assert rows, "manifest lists no assets"
    assets = [row[0] for row in rows]
    paths = [row[3] for row in rows]
    assert len(set(assets)) == len(assets)
    assert len(set(paths)) == len(paths)
    for asset, size, digest, path in rows:
        assert ASSET_NAME.match(asset), asset
        assert int(size) >= 0
        assert SHA256.match(digest), asset
        assert path.startswith(ARCHIVED_PREFIXES), path
        assert ".." not in Path(path).parts, path


def test_archived_paths_are_ignored_not_tracked() -> None:
    try:
        tracked = subprocess.run(
            ["git", "ls-files", "--", *ARCHIVED_PREFIXES],
            cwd=PROJECT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        ignored = subprocess.run(
            ["git", "check-ignore", "--no-index", "--", *(row[3] for row in _rows())],
            cwd=PROJECT,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    assert tracked == []
    assert len(ignored) == len(_rows())


def test_fetch_script_reads_this_manifest() -> None:
    script = (PROJECT / "scripts" / "fetch_release_assets.sh").read_text(encoding="utf-8")
    assert "output/release-manifest.tsv" in script
    assert "sha256sum -c" in script
    # GitHub rejects empty release assets: zero-byte rows are created locally.
    assert '"$bytes" = 0' in script
