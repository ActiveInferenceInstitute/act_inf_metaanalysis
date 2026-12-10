"""The bench receipt states why an arm produced no receipt (scripts/gate.py ``_evidence``)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "gate.py"


def _load_gate():
    spec = importlib.util.spec_from_file_location("gate_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_refused_render_records_its_reason() -> None:
    gate = _load_gate()
    log = "Using CPython\nrender: missing required tool 'xelatex' on PATH\n"
    assert (
        gate._evidence("render", log)
        == "no render receipt (missing required tool 'xelatex' on PATH)"
    )


def test_render_without_receipt_or_reason_is_unchanged() -> None:
    gate = _load_gate()
    assert gate._evidence("render", "Traceback (most recent call last):\n") == "no render receipt"


def test_render_reason_cannot_break_the_markdown_table() -> None:
    gate = _load_gate()
    assert gate._evidence("render", "render: a | b\n") == "no render receipt (a / b)"
